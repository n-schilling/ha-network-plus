"""Gateway state from the websocket, checked by polling."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, time, timedelta, tzinfo
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .actions import (
    AUTOMATIC,
    CLEAR_OUTAGE_NOTICE,
    ENFORCE_BACKUP,
    RELEASE_BACKUP,
    START_SPEEDTEST,
    ActionLog,
    Cause,
)
from .api import (
    NOTICES_PAGE,
    NetworkAuthError,
    NetworkCertificateError,
    NetworkClient,
    NetworkError,
    NetworkNotFoundError,
    NetworkPermissionError,
    NetworkServerError,
    NetworkWriteUnknownError,
    find_gateway,
    find_lte_devices,
    format_fingerprint,
    is_lte_device,
    refused,
)
from .const import (
    AUTH_FAILURES_FOR_REAUTH,
    CLIENT_HISTORY_INTERVAL,
    CONF_AUTO_OFF_MINUTES,
    CONF_CLEAR_OUTAGE_NOTICE,
    CONF_DRILL,
    CONF_ENFORCED_AT,
    CONF_ENFORCED_WAN_TYPE,
    CONF_LTE_BILLING_DAY,
    CONF_LTE_EXTERNAL_MAX_HOURS,
    CONF_LTE_FORECAST_ENTITY,
    CONF_LTE_LIMIT_PERCENT,
    CONF_LTE_MIN_REMAINING_MB,
    CONF_LTE_REMAINING_ENTITY,
    CONF_LTE_TOTAL_ENTITY,
    CONF_LTE_USAGE_ENTITY,
    CONF_SPEEDTEST_UPLINK,
    CONF_STALE_STATUS_MINUTES,
    CONF_UNREACHABLE_MINUTES,
    DEFAULT_LTE_BILLING_DAY,
    DOMAIN,
    DRILL_RETURN_GRACE,
    ENTITY_SETTINGS,
    EVENT_DRILL,
    EVENT_SPEEDTEST,
    FAILOVER_TIMEOUT,
    ISSUE_ADMIN,
    ISSUE_LTE_LIMIT,
    ISSUE_STATUS_STALE,
    ISSUE_UNREACHABLE,
    LTE_REPORTS_MAX_AGE,
    OUTAGE_NOTICE_EVENT,
    RECONNECT_MAX,
    RECONNECT_MIN,
    REFUSED_PAUSE,
    RESULT_TIMEOUT,
    SERVER_ERROR_DELAY,
    SERVER_ERROR_RETRIES,
    STALE_CARRIED_DELAY,
    UPDATE_INTERVAL,
    WAN_TYPE_DISABLED,
    setting,
)
from .external import read_external, read_forecast, read_remaining
from .model import (
    BACKUP_TEST_CANCELLED,
    BACKUP_TEST_ERROR,
    BACKUP_TEST_NO_FAILOVER,
    BACKUP_TEST_NO_RESULT,
    BACKUP_TEST_NO_RETURN,
    EVENT_BRIEF_FAILOVER,
    EVENT_DRILL_COMPLETED,
    EVENT_STATUS_STALE,
    STALE_CARRIED,
    SWITCH_TOLERANCE,
    BackupTest,
    Drill,
    ExternalUsage,
    Forecast,
    HeldCounters,
    LteReports,
    NetworkState,
    Speedtest,
    Uplink,
    UplinkEvent,
    apply_billing,
    apply_external,
    apply_forecast,
    billing_period_start,
    brief_failover_candidate,
    detect_active_events,
    detect_address_events,
    detect_online_events,
    drill_progress,
    essentials,
    hold_lte_counters,
    lte_usage,
    month_start,
    normalize_mac,
    parse_lte_reports,
    parse_state,
    stale_uplinks,
)

if TYPE_CHECKING:
    from .history import History
    from .protect_coordinator import ProtectCoordinator
    from .stability import Stability

_LOGGER = logging.getLogger(__name__)

# How far back unread notices are looked for
NOTICES_SPAN = timedelta(days=365)
# And how far ahead: a console whose clock is fast must not hide a new one
NOTICES_AHEAD = timedelta(days=1)

# Websocket messages with device runtime objects: a sync carries the whole
# object, an update only the fields that changed
MESSAGE_SYNC = "device:sync"
MESSAGE_UPDATE = "device:update"


@dataclass(slots=True)
class RuntimeData:
    """Objects shared by the platforms of one entry."""

    client: NetworkClient
    coordinator: NetworkCoordinator
    gateway_device_id: str
    history: History
    stability: Stability
    protect: ProtectCoordinator
    admin_client: NetworkClient | None = None  # only with the admin opt-in
    # Called with the MAC of a removed device, so its entities are added
    # anew when the console reports it again (add_dynamic_entities)
    forget_device: list[Callable[[str], None]] = field(default_factory=list)


type NetworkConfigEntry = ConfigEntry[RuntimeData]


class _BackupTestError(HomeAssistantError):
    """A step of the speed test over the backup uplink did not happen in time."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class WriteUnknownError(HomeAssistantError):
    """A write to the console went out; whether the console took it is not known."""


class NetworkCoordinator(DataUpdateCoordinator[NetworkState]):
    """Keep the gateway's state; tell listeners what happened in between.

    The websocket pushes the runtime objects of the gateway and the LTE
    devices about once a second. A push updates the state only when something
    essential changed (an uplink, the active uplink, an address, the LTE
    state, a speed test that started or finished), so a failover or a speed
    test result shows at once. Everything else — latency, data usage, remote
    clients, uplink names — is sampled by polling every minute.
    """

    config_entry: NetworkConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: NetworkConfigEntry,
        client: NetworkClient,
        mac: str,
        actions: ActionLog,
        admin_client: NetworkClient | None = None,
    ) -> None:
        """Initialize the coordinator for the gateway with ``mac``."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self.actions = actions
        self.admin_client = admin_client
        self.mac = mac
        self.websocket_connected = False
        self._configs: list[dict[str, Any]] = []
        self._gateway_raw: dict[str, Any] = {}
        self._lte_raws: dict[str, dict[str, Any]] = {}
        # The highest LTE counters seen this month and billing period: the
        # console now and then sends an object a little behind the one before
        self._lte_held: dict[str, HeldCounters] = {}
        self._clients: list[dict[str, Any]] | None = None
        # The local networks and the traffic routes, as last read; None: not yet
        self._networks: list[dict[str, Any]] | None = None
        self._routes: list[dict[str, Any]] | None = None
        # The console's client history, for the known remote clients, and when it was read
        self._client_history: list[dict[str, Any]] | None = None
        self._client_history_at: datetime | None = None
        # Devices pushed since the poll started; the poll keeps their objects,
        # which are newer than its own snapshot
        self._pushed_macs: set[str] = set()
        self._event_listeners: list[Callable[[UplinkEvent], None]] = []
        # Last known status and address per uplink and the last known active
        # uplink, for changes across a gap or an unknown state in between
        self._known_online: dict[str, bool] = {}
        self._known_addresses: dict[tuple[str, str], str] = {}
        self._known_active: dict[str, str] = {}
        # When the active uplink was last seen changing, and a transition
        # timestamp that may turn out to be a brief failover
        self._switch_seen_at: datetime | None = None
        self._pending_brief: datetime | None = None
        # Uplinks the gateway reports offline although they look working, and
        # since when; those it is sure about have a repair issue
        self._stale_since: dict[str, datetime] = {}
        self.stale: set[str] = set()
        # Whether the current websocket connection delivered a message
        self._received = False
        # The running or last backup drill, as the entry stored it
        self.drill = Drill.from_dict(entry.data.get(CONF_DRILL))
        # The uplink the last speed test ran over, by run time, as the entry stored it
        self._speedtest_uplink = _speedtest_uplink_from(entry.data.get(CONF_SPEEDTEST_UPLINK))
        # The timer that switches the preferred uplink on again by itself
        self._unsub_auto_off: CALLBACK_TYPE | None = None
        # The running speed test over the backup uplink, and its steps (the last
        # one stays for the page until the next starts; not kept across restarts)
        self.backup_speedtest: asyncio.Task[None] | None = None
        self.backup_test: BackupTest | None = None
        # Writes of the preferred uplink's type in progress: until they are
        # done, a poll does not take the console's state as the outcome
        self._wan_writes = 0
        # Consecutive failed polls, for the repair issue "console unreachable"
        self._failed_polls = 0
        # Consecutive polls with a rejected login, before the password is asked for
        self._auth_failures = 0
        # Consecutive polls that kept the last state after a server error
        self._server_errors = 0
        # LTE devices whose data limit is turned off (repair issue per device)
        self._lte_limit_issues: set[str] = set()
        # With a billing day other than the 1st: the console's daily and
        # monthly LTE reports, and the time zone their days are in
        self._lte_reports: LteReports | None = None
        self._console_zone: tzinfo | None = None
        self._lte_reports_failing = False
        # Marking the outage notice: whether it failed, to warn once about it, the
        # task that does it, and until when it is left after a refusal
        self._notices_failing = False
        self._notices_task: asyncio.Task[None] | None = None
        self._notices_after: datetime | None = None

    async def _async_update_data(self) -> NetworkState:
        self.update_interval = UPDATE_INTERVAL
        try:
            try:
                state = await self._async_fetch()
            except NetworkServerError as err:
                if (
                    self.data is not None
                    and self.last_update_success
                    and self._server_errors < SERVER_ERROR_RETRIES
                ):
                    return self._hold_after_server_error(err)
                raise self._poll_error(err) from err
        except UpdateFailed:
            self._failed_polls += 1
            if self._failed_polls == self.unreachable_polls:
                self._create_issue(
                    ISSUE_UNREACHABLE,
                    {
                        "minutes": str(
                            int(self.unreachable_polls * UPDATE_INTERVAL.total_seconds() // 60)
                        )
                    },
                )
            raise
        if self._failed_polls:
            self._failed_polls = 0
            self._delete_issue(ISSUE_UNREACHABLE)
        self._auth_failures = 0
        self._server_errors = 0
        self._check_lte_limits(state)
        self._forget_enforced_if_on(state)
        return state

    def _hold_after_server_error(self, err: NetworkServerError) -> NetworkState:
        """Keep the last state and poll again later, one minute later each time.

        A console whose application restarts answers with a server error for a
        minute or two; the entities stay available meanwhile. Pushes still
        refine the kept state. After the last repeat the poll fails.
        """
        self._server_errors += 1
        self.update_interval = SERVER_ERROR_DELAY * self._server_errors
        _LOGGER.warning(
            "The console answered with a server error (%s); the last state is kept,"
            " repeat %d of %d in %d min",
            err,
            self._server_errors,
            SERVER_ERROR_RETRIES,
            self.update_interval.total_seconds() // 60,
        )
        return self.data

    async def _async_fetch(self) -> NetworkState:
        self._pushed_macs.clear()
        # The requests are independent; exceptions come back as values
        results: tuple[Any, Any, Any, Any, Any] = await asyncio.gather(
            self.client.get_devices(),
            self.client.get_wan_configs(),
            self.client.get_active_clients(),
            self.client.get_networks(),
            self.client.get_traffic_routes(),
            return_exceptions=True,
        )
        for result in results[:2]:
            if isinstance(result, NetworkServerError):
                raise result
            if isinstance(result, BaseException):
                raise self._poll_error(result)
        devices: list[dict[str, Any]] = results[0]
        configs: list[dict[str, Any]] = results[1]
        clients = results[2]
        if isinstance(clients, NetworkAuthError):
            raise self._poll_error(clients)
        if isinstance(clients, NetworkError):
            # A console without this endpoint still reports its uplinks;
            # the remote clients are unknown then.
            _LOGGER.debug("Active clients not readable: %s", clients)
            self._clients = None
        elif isinstance(clients, BaseException):
            raise clients
        else:
            self._clients = clients
        self._networks = self._optional(results[3], self._networks, "Networks")
        routes = results[4]
        if isinstance(routes, NetworkNotFoundError):
            # A console without traffic routes has none
            routes = []
        self._routes = self._optional(routes, self._routes, "Traffic routes")

        gateway = find_gateway(devices, self.mac)
        if gateway is None:
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="gateway_missing")
        self._configs = configs
        # A device pushed while the poll ran keeps its pushed object: it is
        # newer than the poll's snapshot, which must not turn a seen failover
        # back. The poll decides which LTE devices exist.
        pushed = self._pushed_macs
        if self.mac not in pushed:
            self._gateway_raw = gateway
        self._lte_raws = {
            mac: self._lte_raws[mac] if mac in pushed and mac in self._lte_raws else raw
            for raw in find_lte_devices(devices)
            if (mac := normalize_mac(raw.get("mac")))
        }
        await self._async_read_lte_reports()
        await self._async_read_client_history()
        self.clear_outage_notice()
        state = self._build()
        previous: NetworkState | None = self.data
        if previous is not None and _renamed(previous, state, self._configs):
            # Entity names carry the uplink names; a reload renews them
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)
        self._notify(state)
        return state

    def _optional(
        self, result: Any, last: list[dict[str, Any]] | None, what: str
    ) -> list[dict[str, Any]] | None:
        """Return a configuration read alongside the poll, or the last one if it failed.

        The uplinks do not depend on it: a failed read keeps what was read
        before (the configuration rarely changes), only a rejected login
        fails the poll.
        """
        if isinstance(result, NetworkAuthError):
            raise self._poll_error(result)
        if isinstance(result, NetworkError):
            _LOGGER.debug("%s not readable: %s", what, result)
            return last
        if isinstance(result, BaseException):
            raise result
        return result  # type: ignore[no-any-return]

    @callback
    def clear_outage_notice(self) -> None:
        """Mark the notice about repeated outages as read, if that is switched on.

        Beside the poll, which must not wait for it.
        """
        if (
            self.admin_client is None
            or not self.config_entry.options.get(CONF_CLEAR_OUTAGE_NOTICE)
            or (self._notices_task and not self._notices_task.done())
            or (self._notices_after and dt_util.utcnow() < self._notices_after)
        ):
            return
        self._notices_task = self.config_entry.async_create_background_task(
            self.hass, self._async_clear_outage_notice(), f"{DOMAIN} outage notice"
        )

    async def _async_clear_outage_notice(self) -> None:
        """Mark the notice as read if no other critical one is unread.

        The console only marks all critical notices at once, so nothing is
        written while any other one is unread, or while there may be more than
        were read.
        """
        now = dt_util.utcnow()
        try:
            async with self._admin_write("console_write_failed") as client:
                notices = await client.get_critical_notices(now - NOTICES_SPAN, now + NOTICES_AHEAD)
                only_outages = 0 < len(notices) < NOTICES_PAGE and all(
                    notice.get("event") == OUTAGE_NOTICE_EVENT for notice in notices
                )
                if only_outages:
                    async with self.actions.write(CLEAR_OUTAGE_NOTICE, AUTOMATIC):
                        await client.mark_critical_notices_read()
                    _LOGGER.info("Marked the notice about repeated outages as read")
        except HomeAssistantError as err:
            if not self._notices_failing:
                self._notices_failing = True
                _LOGGER.warning(
                    "The notice about repeated outages could not be marked as read: %s", err
                )
            if refused(err):
                self._notices_after = now + REFUSED_PAUSE
            return
        self._notices_failing = False

    async def _async_read_client_history(self) -> None:
        """Read the console's client history every quarter of an hour.

        A failed read keeps the last one and is tried again with the next
        poll; a console without this endpoint has no known remote clients.
        """
        now = dt_util.utcnow()
        if (
            self._client_history_at is not None
            and now - self._client_history_at < CLIENT_HISTORY_INTERVAL
        ):
            return
        try:
            self._client_history = await self.client.get_client_history()
        except NetworkAuthError as err:
            raise self._poll_error(err) from err
        except NetworkNotFoundError:
            self._client_history = None
        except NetworkError as err:
            _LOGGER.debug("Client history not readable: %s", err)
            return
        self._client_history_at = now

    @property
    def unreachable_polls(self) -> int:
        """Return the failed polls in a row after which the console counts as unreachable."""
        minutes = setting(self.config_entry.options, CONF_UNREACHABLE_MINUTES)
        return max(1, int(minutes * 60 // UPDATE_INTERVAL.total_seconds()))

    @property
    def stale_status_delay(self) -> timedelta:
        """Return how long a backup must look working by its device to count as stuck."""
        return timedelta(minutes=setting(self.config_entry.options, CONF_STALE_STATUS_MINUTES))

    @property
    def lte_billing_day(self) -> int:
        """Return the day of the month on which the LTE data plan starts a new period."""
        return setting(self.config_entry.options, CONF_LTE_BILLING_DAY)

    @property
    def lte_period_start(self) -> datetime:
        """Return when the LTE data plan's current period started, in the console's zone."""
        return self._period_start(self._console_now())

    def _period_start(self, now: datetime) -> datetime:
        start = billing_period_start(now.date(), self.lte_billing_day)
        return datetime.combine(start, time(), now.tzinfo)

    @property
    def lte_external(self) -> bool:
        """Return whether another entity is set to report the LTE data plan's usage."""
        options = self.config_entry.options
        return bool(options.get(CONF_LTE_USAGE_ENTITY) or options.get(CONF_LTE_REMAINING_ENTITY))

    def _external_usage(self, now: datetime) -> ExternalUsage | None:
        """Return the usage the other entity reports; None without one."""
        options = self.config_entry.options
        total = options.get(CONF_LTE_TOTAL_ENTITY) or None
        max_age = timedelta(hours=setting(options, CONF_LTE_EXTERNAL_MAX_HOURS))
        start, utcnow = self._period_start(now), dt_util.utcnow()
        if entity := options.get(CONF_LTE_USAGE_ENTITY):
            return read_external(self.hass, str(entity), total, max_age, start, utcnow)
        if (entity := options.get(CONF_LTE_REMAINING_ENTITY)) and total:
            return read_remaining(self.hass, str(entity), str(total), max_age, start, utcnow)
        return None

    def _forecast(self) -> Forecast | None:
        """Return whether the plan lasts as the forecast entity says; None without one."""
        options = self.config_entry.options
        if not (entity := options.get(CONF_LTE_FORECAST_ENTITY)):
            return None
        max_age = timedelta(hours=setting(options, CONF_LTE_EXTERNAL_MAX_HOURS))
        return read_forecast(self.hass, str(entity), max_age, dt_util.utcnow())

    @callback
    def track_external(self) -> CALLBACK_TYPE:
        """Rebuild the state whenever the other entities change; return the unsubscribe.

        A value written again unchanged fires no change; the next poll then
        tells whether it got too old.
        """
        options = self.config_entry.options
        entities = [str(entity) for key in ENTITY_SETTINGS if (entity := options.get(key))]
        return async_track_state_change_event(self.hass, entities, self._on_external)

    @callback
    def _on_external(self, _event: Event[EventStateChangedData]) -> None:
        self.rebuild()

    @callback
    def rebuild(self) -> None:
        """Build the state anew from what was read last, for a changed setting or entity.

        Only a healthy state: a failing poll is not hidden behind it.
        """
        if not self.last_update_success:
            return
        self.data = self._build()
        self.async_update_listeners()

    def _console_now(self) -> datetime:
        """Return the time in the console's time zone, which its reports' days are in."""
        return dt_util.now(self._console_zone or dt_util.get_default_time_zone())

    async def _async_read_lte_reports(self) -> None:
        """Read the LTE reports a billing period needs, once per hour and on a new day.

        A failure leaves the period's usage unknown once the reports are of an
        earlier day; the rest of the poll is not affected.
        """
        if self.lte_billing_day == DEFAULT_LTE_BILLING_DAY or not self._lte_raws:
            return
        try:
            zone = self._console_zone
            if zone is None:
                name = await self.client.get_timezone()
                zone = (dt_util.get_time_zone(name) if name else None) or (
                    dt_util.get_default_time_zone()
                )
                self._console_zone = zone
            now = dt_util.now(zone)
            reports = self._lte_reports
            if (
                reports is not None
                and reports.day == now.date()
                and now - reports.read_at < LTE_REPORTS_MAX_AGE
            ):
                return
            first = month_start(now.date())
            start = datetime.combine(month_start(first - timedelta(days=1)), time(), zone)
            macs = list(self._lte_raws)
            daily, monthly = await asyncio.gather(
                self.client.get_lte_report("daily", macs, start, now),
                self.client.get_lte_report("monthly", macs, start, now),
            )
        except NetworkError as err:
            if not self._lte_reports_failing:
                _LOGGER.warning("LTE reports for the billing period not readable: %s", err)
                self._lte_reports_failing = True
            return
        self._lte_reports_failing = False
        self._lte_reports = parse_lte_reports(daily, monthly, zone, now)

    async def async_set_wan_type(self, key: str, wan_type: str, by: Cause = None) -> None:
        """Set the WAN type of the uplink ``key`` with the admin credentials, then refresh.

        Raises ``WriteUnknownError`` when the write went out but its outcome
        is not known, any other ``HomeAssistantError`` when the console did not
        take it.
        """
        self._wan_writes += 1
        try:
            await self._async_write_wan_type(key, wan_type, by)
        finally:
            self._wan_writes -= 1

    async def _async_write_wan_type(self, key: str, wan_type: str, by: Cause) -> None:
        self._require_admin()
        uplink = self.data.uplinks.get(key)
        if uplink is None or uplink.config_id is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_wan_config")
        action = ENFORCE_BACKUP if wan_type == WAN_TYPE_DISABLED else RELEASE_BACKUP
        async with self.actions.write(action, by, uplink.name):
            async with self._admin_write("console_write_failed") as client:
                kept = await client.set_wan_type(uplink.config_id, wan_type)
            if kept != wan_type:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="console_write_failed",
                    translation_placeholders={"error": f"console kept {kept or 'nothing'}"},
                )
        # Not async_request_refresh: that one is debounced for 10 s, and the
        # switch must show the new state right after the write
        await self.async_refresh()

    async def async_start_speedtest(self, by: Cause = None) -> None:
        """Start a speed test on the gateway with the admin credentials.

        It runs over the uplink that carries the traffic; the result arrives
        with the gateway's runtime object. Refused while one is running.
        """
        self._require_admin()
        self._check_no_speedtest_running()
        async with (
            self.actions.write(START_SPEEDTEST, by),
            self._admin_write("speedtest_not_started") as client,
        ):
            await client.start_speedtest(self.mac)

    # The switch "Enforce backup uplink": the preferred uplink switched off in
    # the console. The type to restore and the start live in the entry's data,
    # so a restart neither forgets what to restore nor when.

    @property
    def primary_uplink(self) -> Uplink | None:
        """Return the uplink the gateway prefers; None while it is not reported."""
        data = self.data
        return data.uplinks.get(data.primary) if data.primary else None

    @property
    def backup_enforced(self) -> bool | None:
        """Return whether the preferred uplink is switched off; None if its type is unknown."""
        primary = self.primary_uplink
        if primary is None or primary.wan_type is None:
            return None
        return primary.wan_type == WAN_TYPE_DISABLED

    @property
    def auto_off(self) -> timedelta:
        """Return after how long the preferred uplink is switched on again by itself."""
        return timedelta(minutes=setting(self.config_entry.options, CONF_AUTO_OFF_MINUTES))

    @property
    def restore_type(self) -> str:
        """Return the remembered WAN type to restore; "" if none is remembered."""
        return str(self.config_entry.data.get(CONF_ENFORCED_WAN_TYPE) or "")

    @property
    def enforced_at(self) -> datetime | None:
        """Return when the enforcing started; None while it is not enforced."""
        return dt_util.parse_datetime(str(self.config_entry.data.get(CONF_ENFORCED_AT) or ""))

    async def async_enforce_backup(self, by: Cause = None) -> None:
        """Switch the preferred uplink off, unless that would be unwise; the drill begins.

        Everything that brings the uplink back is in place before the write:
        the type to restore, the start and the timer. If the console did not
        take the write, they go again; if that is not known (a timeout, a
        server error), they stay and the timer finds out.
        """
        primary = self._check_enforceable()
        previous = primary.wan_type if primary.wan_type != WAN_TYPE_DISABLED else None
        restore = previous or self.restore_type
        if not restore:
            # Off already, switched off in the console: its type is not known here
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="switched_off_in_console"
            )
        drill_before = self.drill
        self._remember_enforced(restore, dt_util.utcnow())
        # The drill protocol: the failover and the return are timed from here;
        # a failover seen during the write already counts
        self.start_drill()
        self.arm_auto_off(self.auto_off)
        try:
            await self.async_set_wan_type(primary.key, WAN_TYPE_DISABLED, by)
        except WriteUnknownError:
            raise
        except HomeAssistantError:
            # The console kept the uplink on, or the write never went out
            self._forget_enforced()
            self._restore_drill(drill_before)
            raise

    async def async_release_backup(self, by: Cause = None) -> None:
        """Switch the preferred uplink on again.

        With a remembered start the remembered type is written, whatever the
        last known state says: after a write of unknown outcome that state may
        be old. Without one nothing is written: the uplink is on already, or
        it was switched off in the console and only the console knows its type.
        """
        primary = self.primary_uplink
        if primary is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_wan_config")
        if self.enforced_at is None:
            enforced = self.backup_enforced
            if enforced is False:
                self.cancel_auto_off()
                self.async_update_listeners()
                return
            if enforced is None:
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_wan_config")
            # Switched off in the console, not here: its type is not known, and
            # a guessed one (for example DHCP on a PPPoE line) would cut the line
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="switched_off_in_console"
            )
        restore = self.restore_type
        if not restore:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="switched_off_in_console"
            )
        # The return is timed from the switch-back, so note it before the write
        self.end_drill()
        try:
            await self.async_set_wan_type(primary.key, restore, by)
        except HomeAssistantError:
            # The timer stays armed: it tries again later
            self.reopen_drill()
            raise
        self._forget_enforced()
        self.async_update_listeners()

    @callback
    def _forget_enforced(self) -> None:
        """Stop the timer and drop the type to restore and the start."""
        self.cancel_auto_off()
        if CONF_ENFORCED_AT in self.config_entry.data or (
            CONF_ENFORCED_WAN_TYPE in self.config_entry.data
        ):
            self._remember_enforced(None, None)

    @callback
    def _forget_enforced_if_on(self, state: NetworkState) -> None:
        """Drop a remembered start once the console shows the preferred uplink on.

        So a start of an attempt the console did not take, or of an enforcing
        someone ended in the console, cannot switch the uplink on after a
        later restart, against what was set in the console meanwhile.
        """
        primary = state.uplinks.get(state.primary) if state.primary else None
        if (
            self._wan_writes == 0
            and self.backup_speedtest is None
            and primary is not None
            and primary.wan_type is not None
            and primary.wan_type != WAN_TYPE_DISABLED
            and self.enforced_at is not None
        ):
            _LOGGER.debug("The preferred uplink is on in the console; the enforcing is over")
            self.end_drill()
            self._forget_enforced()

    def _check_enforceable(self) -> Uplink:
        """Return the preferred uplink if switching it off is wise now; raise otherwise."""
        data = self.data
        primary = self.primary_uplink
        if primary is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_wan_config")
        if data.backup_active:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="backup_already_active"
            )
        options = self.config_entry.options
        limit = setting(options, CONF_LTE_LIMIT_PERCENT)
        forecast = self._forecast()
        for lte in (data.lte or {}).values():
            if forecast is None or forecast.short is None:
                # The billing period, the other entity's usage and the
                # console's calendar month all count: the console's own data
                # limit goes by the month
                self._refuse_share(lte.guard_percent, limit)
                continue
            # A usable forecast judges the plan; the console's own limit still
            # counts by share, since the console cuts the backup off at it
            self._refuse_share(lte.console_guard_percent, limit)
            if forecast.short:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="lte_forecast_short"
                )
            minimum = setting(options, CONF_LTE_MIN_REMAINING_MB) * 1_000_000
            remaining = lte.plan_remaining
            if remaining is not None and remaining < minimum:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="lte_remaining_low",
                    translation_placeholders={
                        "remaining": str(remaining // 1_000_000),
                        "minimum": str(minimum // 1_000_000),
                    },
                )
        return primary

    @staticmethod
    def _refuse_share(used: float | None, limit: int) -> None:
        """Refuse when ``used`` percent of the data plan reach the limit."""
        if used is not None and used >= limit:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="lte_data_plan_used",
                translation_placeholders={"percent": f"{used:.0f}", "limit": str(limit)},
            )

    def _check_no_speedtest_running(self) -> None:
        if self.data.speedtest is not None and self.data.speedtest.running:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="speedtest_running"
            )

    @callback
    def _remember_enforced(self, wan_type: str | None, started: datetime | None) -> None:
        """Keep the WAN type to restore and the start in the entry, across restarts."""
        data = {
            k: v
            for k, v in self.config_entry.data.items()
            if k not in (CONF_ENFORCED_WAN_TYPE, CONF_ENFORCED_AT)
        }
        if wan_type is not None and started is not None:
            data[CONF_ENFORCED_WAN_TYPE] = wan_type
            data[CONF_ENFORCED_AT] = started.isoformat()
        self.hass.config_entries.async_update_entry(self.config_entry, data=data)

    @callback
    def arm_auto_off(self, delay: timedelta) -> None:
        """Switch the preferred uplink on again after ``delay``."""
        self.cancel_auto_off()
        self._unsub_auto_off = async_call_later(self.hass, delay, self._async_auto_off)

    @callback
    def arm_auto_off_after_restart(self) -> None:
        """Arm the automatic switch-off again after a restart, or catch up on it."""
        if self.backup_enforced and (started := self.enforced_at) is not None:
            remaining = started + self.auto_off - dt_util.utcnow()
            self.arm_auto_off(max(remaining, timedelta(0)))

    @callback
    def cancel_auto_off(self) -> None:
        """Stop the timer; the console keeps its state."""
        if self._unsub_auto_off is not None:
            self._unsub_auto_off()
            self._unsub_auto_off = None

    async def _async_auto_off(self, _now: datetime) -> None:
        """Switch back after the configured time; if that fails, try again in a minute.

        With a remembered start the uplink is switched on also while its state
        is unknown; without one there is nothing of this integration to undo.
        """
        self._unsub_auto_off = None
        if self.enforced_at is None:
            return
        try:
            await self.async_release_backup(AUTOMATIC)
        except HomeAssistantError as err:
            _LOGGER.warning("Could not switch the preferred uplink on again: %s", err)
            self.arm_auto_off(timedelta(minutes=1))

    # The button "Run speed test over backup uplink": switch the preferred
    # uplink off, wait for the failover, run the test, wait for the result,
    # switch the uplink on again, whatever happened in between.

    async def async_start_backup_speedtest(self, by: Cause = None) -> None:
        """Start the measurement of the backup uplink in the background, unless unwise."""
        if self.admin_client is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_admin")
        if self.backup_speedtest is not None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="backup_speedtest_running"
            )
        self._check_no_speedtest_running()
        self._check_enforceable()
        task = self.config_entry.async_create_background_task(
            self.hass, self._async_backup_speedtest(by), "network_plus backup speed test"
        )
        # The task starts eagerly: a refusal before the first request ends it here already
        self.backup_speedtest = None if task.done() else task
        self.async_update_listeners()

    async def async_stop_backup_speedtest(self) -> None:
        """End a running speed test over the backup uplink; it switches the uplink on again."""
        task = self.backup_speedtest
        if task is None:
            return
        task.cancel()
        await asyncio.wait([task])

    async def _async_backup_speedtest(self, by: Cause) -> None:
        """Switch to the backup, measure it, switch back and wait for the preferred uplink.

        The drill the test runs as keeps the times of the steps and the result;
        ``backup_test`` says when it ended and why it failed.
        """
        test = self.backup_test = BackupTest(started_at=dt_util.utcnow())
        try:
            try:
                # Inside: whatever the write did, the switch-back below runs
                await self.async_enforce_backup(by)
                self._note_test(speedtest=True)
                if not await self._async_wait(lambda s: s.backup_active is True, FAILOVER_TIMEOUT):
                    raise _BackupTestError(
                        BACKUP_TEST_NO_FAILOVER, "the gateway did not switch to the backup in time"
                    )
                before = self.data.speedtest.last_run if self.data.speedtest else None
                await self.async_start_speedtest(by)
                if not await self._async_wait(
                    lambda s: (
                        s.speedtest is not None
                        and not s.speedtest.running
                        and s.speedtest.last_run != before
                    ),
                    RESULT_TIMEOUT,
                ):
                    raise _BackupTestError(
                        BACKUP_TEST_NO_RESULT, "the gateway reported no result in time"
                    )
                result = self.data.speedtest
                self._note_test(
                    result_at=dt_util.utcnow(),
                    download=result.download if result else None,
                    upload=result.upload if result else None,
                    ping=result.ping if result else None,
                )
            finally:
                # Only if something is to switch back: an attempt the console
                # did not take has nothing to restore
                if self.enforced_at is not None:
                    await self.async_release_backup(by)
            # Done once the gateway routes over the preferred uplink again
            if not await self._async_wait(
                lambda s: s.backup_active is False, DRILL_RETURN_GRACE.total_seconds()
            ):
                raise _BackupTestError(
                    BACKUP_TEST_NO_RETURN,
                    "the gateway did not return to the preferred uplink in time",
                )
        except asyncio.CancelledError:
            test.error, test.message = BACKUP_TEST_CANCELLED, "stopped"
            raise
        except HomeAssistantError as err:
            _LOGGER.warning("Speed test over the backup uplink: %s", err)
            test.error = err.code if isinstance(err, _BackupTestError) else BACKUP_TEST_ERROR
            test.message = str(err)
        finally:
            test.ended_at = dt_util.utcnow()
            if test.error:
                self._note_test(error=test.error)
            self.backup_speedtest = None
            self.async_update_listeners()

    @callback
    def _note_test(self, **changes: Any) -> None:
        """Keep a step of the speed test in the drill it runs as, until the drill completes."""
        drill, test = self.drill, self.backup_test
        if (
            drill is not None
            and test is not None
            and drill.started_at >= test.started_at
            and not drill.completed
        ):
            self._save_drill(replace(drill, **changes))

    async def _async_wait(self, predicate: Callable[[NetworkState], bool], seconds: float) -> bool:
        """Return whether ``predicate`` holds for a state within ``seconds``."""
        if predicate(self.data):
            return True
        done = self.hass.loop.create_future()

        @callback
        def _check() -> None:
            if not done.done() and predicate(self.data):
                done.set_result(True)

        unsub = self.async_add_listener(_check)
        try:
            async with asyncio.timeout(seconds):
                await done
        except TimeoutError:
            return False
        finally:
            unsub()
        return True

    def _require_admin(self) -> NetworkClient:
        if self.admin_client is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_admin")
        return self.admin_client

    @asynccontextmanager
    async def _admin_write(self, failed_key: str) -> AsyncIterator[NetworkClient]:
        """Give the admin client to a write and turn its errors into readable ones.

        ``failed_key`` names the message for an error of the console that is
        neither a rejected login nor missing rights.
        """
        client = self._require_admin()
        try:
            yield client
        except NetworkWriteUnknownError as err:
            raise WriteUnknownError(
                translation_domain=DOMAIN,
                translation_key="console_write_unknown",
                translation_placeholders={"error": str(err)},
            ) from err
        except NetworkAuthError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="admin_login_rejected"
            ) from err
        except NetworkPermissionError as err:
            self.note_admin_permission(False, "the console refused the write")
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="admin_not_allowed"
            ) from err
        except NetworkError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=failed_key,
                translation_placeholders={"error": str(err)},
            ) from err

    def _build(self) -> NetworkState:
        state = parse_state(
            self._gateway_raw,
            self._configs,
            list(self._lte_raws.values()),
            self._clients,
            self._networks,
            self._routes,
            self._client_history,
        )
        now = self._console_now()
        state = apply_billing(state, self._lte_reports, now, self.lte_billing_day)
        state, self._lte_held = hold_lte_counters(state, self._lte_held, now)
        # After holding: the other entity's value may step back on purpose
        state = apply_external(state, self._external_usage(now))
        state = apply_forecast(state, self._forecast())
        return self._place_speedtest(state)

    @callback
    def _place_speedtest(self, state: NetworkState) -> NetworkState:
        """Fill in the uplink the last speed test ran over, and remember it.

        The gateway names the test's interface only for a while after the
        test (seen live: right after it finished, empty a minute later). So
        the uplink is remembered when a run time is first seen: from the
        interface if the gateway names it, else the uplink that carries the
        traffic at that moment. Kept in the entry, so a restart does not
        reassign a result to whatever uplink is active then.
        """
        speedtest = state.speedtest
        if speedtest is None or (last_run := speedtest.last_run) is None:
            return state
        uplink = speedtest.uplink
        remembered = self._speedtest_uplink
        if uplink is None:
            if remembered is not None and remembered[0] == last_run:
                uplink = remembered[1]
            else:
                uplink = state.active
        if uplink is None:
            return state
        speedtest = replace(speedtest, uplink=uplink)
        if (last_run, uplink) != remembered:
            if remembered is not None and remembered[0] != last_run:
                # A result that arrived while the integration watched, not the
                # one found at the first setup: tell the logbook
                self._announce_speedtest(speedtest, last_run, uplink, state)
            self._speedtest_uplink = (last_run, uplink)
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={
                    **self.config_entry.data,
                    CONF_SPEEDTEST_UPLINK: {"last_run": last_run.isoformat(), "uplink": uplink},
                },
            )
        return replace(state, speedtest=speedtest)

    @callback
    def _announce_speedtest(
        self, speedtest: Speedtest, last_run: datetime, uplink: str, state: NetworkState
    ) -> None:
        """Fire the event for a finished speed test: the logbook and the page take it from there."""
        named = state.uplinks.get(uplink)
        self.hass.bus.async_fire(
            EVENT_SPEEDTEST,
            {
                "entry_id": self.config_entry.entry_id,
                "gateway": self.config_entry.title,
                "download": speedtest.download,
                "upload": speedtest.upload,
                "ping": speedtest.ping,
                "last_run": last_run.isoformat(),
                "uplink": uplink.lower(),
                "uplink_name": named.name if named else uplink,
            },
        )

    @callback
    def _announce_drill(self, drill: Drill) -> None:
        """Fire the event for a completed drill; the logbook and the page take it from there."""
        self.hass.bus.async_fire(
            EVENT_DRILL,
            {
                "entry_id": self.config_entry.entry_id,
                "gateway": self.config_entry.title,
                **drill.event_attributes(),
            },
        )

    @callback
    def note_admin_permission(self, allowed: bool, reason: str = "") -> None:
        """Keep or drop the repair issue that says the admin user cannot write."""
        if allowed:
            self._delete_issue(ISSUE_ADMIN)
        else:
            self._create_issue(ISSUE_ADMIN, {"reason": reason})

    @property
    def drill_running(self) -> bool:
        """Return whether the preferred uplink is off on purpose, or on its way back.

        From the switch turning it off until the gateway routes over it again.
        A drill whose return was never seen ends after ``DRILL_RETURN_GRACE``,
        and one that was switched back before the gateway ever left the
        preferred uplink has nothing to return from: a failover after either
        is not taken for a drill.
        """
        drill = self.drill
        if drill is None or drill.completed:
            return False
        if drill.ended_at is None:
            return True
        # A failover noted after the switch-back did not come from the switch
        if drill.failover_at is None or drill.failover_at >= drill.ended_at:
            return False
        return dt_util.utcnow() - drill.ended_at < DRILL_RETURN_GRACE

    @callback
    def start_drill(self) -> None:
        """Note that the switch turned the preferred uplink off; the drill begins now."""
        self._save_drill(Drill(started_at=dt_util.utcnow(), usage_start=lte_usage(self.data)))

    @callback
    def end_drill(self) -> None:
        """Note that the switch turns the preferred uplink on again."""
        if self.drill is not None and not self.drill.completed and self.drill.ended_at is None:
            self._save_drill(replace(self.drill, ended_at=dt_util.utcnow()))

    @callback
    def reopen_drill(self) -> None:
        """Forget the end of the drill: the console did not take the switch-back."""
        if self.drill is not None and not self.drill.completed and self.drill.ended_at is not None:
            self._save_drill(replace(self.drill, ended_at=None))

    @callback
    def _restore_drill(self, drill: Drill | None) -> None:
        """Put back the drill from before an attempt the console did not take."""
        self.drill = drill
        data = {k: v for k, v in self.config_entry.data.items() if k != CONF_DRILL}
        if drill is not None:
            data[CONF_DRILL] = drill.as_dict()
        self.hass.config_entries.async_update_entry(self.config_entry, data=data)
        self.async_update_listeners()

    @callback
    def _save_drill(self, drill: Drill) -> None:
        """Take ``drill`` as the current one and keep it in the entry, across restarts."""
        self.drill = drill
        self.hass.config_entries.async_update_entry(
            self.config_entry, data={**self.config_entry.data, CONF_DRILL: drill.as_dict()}
        )
        self.async_update_listeners()

    @callback
    def forget_lte(self, mac: str) -> None:
        """Drop what is kept for an LTE device that was removed: its repair issue, its counters."""
        if mac in self._lte_limit_issues:
            self._lte_limit_issues.discard(mac)
            self._delete_issue(f"{ISSUE_LTE_LIMIT}_{mac}")
        self._lte_held.pop(mac, None)

    @callback
    def _check_lte_limits(self, state: NetworkState) -> None:
        """Raise a repair issue for every LTE device whose data limit is turned off."""
        for mac, lte in (state.lte or {}).items():
            if lte.limit_enabled:
                if mac in self._lte_limit_issues:
                    self._lte_limit_issues.discard(mac)
                    self._delete_issue(f"{ISSUE_LTE_LIMIT}_{mac}")
            elif mac not in self._lte_limit_issues:
                self._lte_limit_issues.add(mac)
                self._create_issue(f"{ISSUE_LTE_LIMIT}_{mac}", {"name": lte.name}, ISSUE_LTE_LIMIT)

    @callback
    def _check_stale(self, state: NetworkState, now: datetime) -> list[UplinkEvent]:
        """Follow the uplinks whose status the gateway got stuck on; return the new ones.

        Evidence that lasts counts: the gateway routing over the backup for
        STALE_CARRIED_DELAY, the backup's device alone for the setting
        "Status stuck after",
        both counted from the first evidence. The repair issue goes once the
        gateway reports the uplink online again or the evidence is gone.
        """
        evidence = stale_uplinks(state)
        for key in [k for k in self._stale_since if k not in evidence]:
            del self._stale_since[key]
            if key in self.stale:
                self.stale.discard(key)
                self._delete_issue(f"{ISSUE_STATUS_STALE}_{key.lower()}")
        events = []
        for key, reason in evidence.items():
            since = self._stale_since.setdefault(key, now)
            delay = STALE_CARRIED_DELAY if reason == STALE_CARRIED else self.stale_status_delay
            if key in self.stale or now - since < delay:
                continue
            self.stale.add(key)
            name = state.uplinks[key].name
            self._create_issue(
                f"{ISSUE_STATUS_STALE}_{key.lower()}",
                {"name": name},
                ISSUE_STATUS_STALE,
            )
            events.append(
                UplinkEvent(
                    EVENT_STATUS_STALE, {"uplink": key, "uplink_name": name, "evidence": reason}
                )
            )
        return events

    @callback
    def _create_issue(
        self, issue_id: str, placeholders: dict[str, str], translation_key: str | None = None
    ) -> None:
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{issue_id}_{self.config_entry.entry_id}",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=translation_key or issue_id,
            translation_placeholders={"title": self.config_entry.title, **placeholders},
        )

    @callback
    def _delete_issue(self, issue_id: str) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, f"{issue_id}_{self.config_entry.entry_id}")

    @callback
    def async_add_event_listener(self, listener: Callable[[UplinkEvent], None]) -> CALLBACK_TYPE:
        """Call ``listener`` for every event; return the function that stops it."""
        self._event_listeners.append(listener)

        @callback
        def _remove() -> None:
            self._event_listeners.remove(listener)

        return _remove

    @callback
    def _notify(self, state: NetworkState) -> None:
        """Pass the events between the last known state and ``state`` on.

        The first state only seeds what is known; it produces no events.
        """
        now = dt_util.utcnow()
        events = detect_online_events(self._known_online, state)
        switches = detect_active_events(self._known_active, state)
        if switches:
            self._switch_seen_at = now
            # A timestamp that preceded this switch was its herald, no brief failover
            self._pending_brief = None
        events += switches
        if switches and self.drill is not None and not self.drill.completed:
            drill = drill_progress(self.drill, switches, now, lte_usage(state))
            if drill != self.drill:
                self._save_drill(drill)
                if drill.completed:
                    events.append(UplinkEvent(EVENT_DRILL_COMPLETED, drill.event_attributes()))
                    self._announce_drill(drill)
        # None before the first refresh, although the type says otherwise
        previous: NetworkState | None = self.data
        if previous is not None:
            candidate = brief_failover_candidate(previous, state, self._switch_seen_at)
            if candidate is not None:
                self._pending_brief = candidate
            if (
                self._pending_brief is not None
                and not switches
                and state.active == state.primary
                and now - self._pending_brief >= SWITCH_TOLERANCE
            ):
                events.append(
                    UplinkEvent(EVENT_BRIEF_FAILOVER, {"at": self._pending_brief.isoformat()})
                )
                self._pending_brief = None
        events += detect_address_events(self._known_addresses, state)
        events += self._check_stale(state, now)
        self.emit(events)

    @callback
    def emit(self, events: list[UplinkEvent]) -> None:
        """Pass ``events`` on to every listener, in order."""
        for event in events:
            for listener in list(self._event_listeners):
                listener(event)

    @callback
    def handle_message(self, message: dict[str, Any]) -> None:
        """Take the runtime objects of the gateway and the LTE devices from a websocket message."""
        meta = message.get("meta")
        kind = meta.get("message") if isinstance(meta, dict) else None
        if kind not in (MESSAGE_SYNC, MESSAGE_UPDATE):
            return
        partial = kind == MESSAGE_UPDATE
        data = message.get("data")
        changed = False
        for raw in data if isinstance(data, list) else []:
            if not isinstance(raw, dict) or not (mac := normalize_mac(raw.get("mac"))):
                continue
            if mac == self.mac:
                if partial:
                    raw = {**self._gateway_raw, **raw}
                if "last_wan_status" in raw:
                    self._gateway_raw = raw
                    self._pushed_macs.add(mac)
                    changed = True
            elif mac in self._lte_raws or is_lte_device(raw):
                if partial:
                    raw = {**self._lte_raws.get(mac, {}), **raw}
                if is_lte_device(raw):
                    self._lte_raws[mac] = raw
                    self._pushed_macs.add(mac)
                    changed = True
        if not changed or not self._gateway_raw:
            return
        # The poll decides whether the console is healthy; a push only refines
        # a healthy state, so a failing poll is not hidden behind push data
        if not self.last_update_success:
            return
        state = self._build()
        previous: NetworkState | None = self.data
        if previous is None or essentials(state) != essentials(previous):
            self._notify(state)
            # Not async_set_updated_data: that would reschedule the poll, and a
            # flapping uplink could postpone it for good
            self.data = state
            self.async_update_listeners()

    async def async_listen(self) -> None:
        """Keep the websocket connected for as long as the entry is loaded."""
        delay = RECONNECT_MIN
        while True:
            self._received = False
            try:
                await self.client.listen(self._on_message, self._on_connect)
            except NetworkAuthError as err:
                # Wrong credentials: the poll starts the reauth flow and the
                # entry is reloaded after it. A console that is starting up
                # answers the same way, so try again, but rarely.
                _LOGGER.debug("Websocket login rejected: %s", err)
                self.websocket_connected = False
                await asyncio.sleep(RECONNECT_MAX)
                continue
            except NetworkError as err:
                _LOGGER.debug("Websocket ended: %s", err)
            except Exception:
                # A push the integration cannot handle must not end the listener
                _LOGGER.exception("Unexpected error while handling a websocket message")
            else:
                _LOGGER.debug("Websocket closed")
            # A connection that delivered messages is retried soon, however it
            # ended; attempts that failed or were closed at once wait longer
            # each time
            worked = self._received
            self.websocket_connected = False
            if worked:
                delay = RECONNECT_MIN
            await asyncio.sleep(delay)
            if not worked:
                delay = min(delay * 2, RECONNECT_MAX)

    @callback
    def _on_connect(self) -> None:
        self.websocket_connected = True

    @callback
    def _on_message(self, message: dict[str, Any]) -> None:
        self._received = True
        self.handle_message(message)

    def _poll_error(self, err: BaseException) -> BaseException:
        """Return what a failed request means for the coordinator.

        A rejected login asks for the password only when it repeats: the
        console rejects a login once in a while (maintenance, a session
        edge case), and the reauthentication flow needs a person.
        """
        if isinstance(err, NetworkCertificateError) and err.fingerprint:
            # Not the pinned certificate: never taken silently, an administrator
            # confirms the new one
            _LOGGER.warning(
                "The console's certificate is not trusted (%s%s); confirm it with the repair"
                " in Settings",
                err,
                f", SHA-256 {format_fingerprint(err.fingerprint)}" if err.fingerprint else "",
            )
            return ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="certificate_not_trusted",
                translation_placeholders={"error": str(err)},
            )
        if isinstance(err, NetworkAuthError):
            self._auth_failures += 1
            if self._auth_failures >= AUTH_FAILURES_FOR_REAUTH:
                return ConfigEntryAuthFailed(
                    translation_domain=DOMAIN,
                    translation_key="invalid_auth",
                    translation_placeholders={"error": str(err)},
                )
            _LOGGER.warning(
                "The console rejected the login (%s); the password is asked for after %d"
                " rejections in a row",
                err,
                AUTH_FAILURES_FOR_REAUTH,
            )
            return UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="login_rejected",
                translation_placeholders={"error": str(err)},
            )
        if isinstance(err, NetworkError):
            return UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
            )
        return err


def _speedtest_uplink_from(data: Any) -> tuple[datetime, str] | None:
    """Return the stored (run time, uplink key) of the last speed test; None if unreadable."""
    if not isinstance(data, dict) or not isinstance(data.get("uplink"), str):
        return None
    try:
        last_run = datetime.fromisoformat(str(data.get("last_run")))
    except ValueError:
        return None
    return (last_run, data["uplink"])


def _renamed(previous: NetworkState, state: NetworkState, configs: list[dict[str, Any]]) -> bool:
    """Return whether an uplink or a local network carries another name than before.

    Only names from the uplink configuration count: an uplink missing from an
    incomplete answer falls back to its key, and that is no rename.
    """
    networks = previous.networks or {}
    if any(
        (known := networks.get(ident)) is not None and known.name != network.name
        for ident, network in (state.networks or {}).items()
    ):
        return True
    configured = {c.get("wan_networkgroup") for c in configs}
    return any(
        key in configured
        and (before := previous.uplinks.get(key)) is not None
        and before.name != before.key
        and before.name != uplink.name
        for key, uplink in state.uplinks.items()
    )
