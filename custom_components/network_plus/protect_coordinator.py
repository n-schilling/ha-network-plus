"""Keeps the devices of UniFi Protect current: a poll, and Protect's own updates in between.

Protect is an application of its own on the console. It has its own
coordinator, so its frequent updates do not touch the uplinks, and neither
application's restart holds up the other.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .actions import AUTOMATIC, CHANGE_SENSOR, CLEAR_GLASS_BREAK, TEST_GATEWAY, ActionLog, Cause
from .air import SENSOR_TYPE
from .api import (
    NetworkAuthError,
    NetworkCertificateError,
    NetworkClient,
    NetworkError,
    NetworkPermissionError,
    refused,
)
from .arm_origin import ArmOrigin, ArmOrigins, follow_exit_delays
from .arming import (
    ARM_EVENTS,
    ArmChange,
    ArmProfile,
    disarmed_since,
    join_arm_changes,
    parse_arm_changes,
    parse_arm_profiles,
)
from .const import (
    ARM_CHANGES_KEPT,
    ARM_LOOK_BACK,
    ARM_ORIGINS_KEPT,
    ARM_OVERLAP,
    CLEAR_CHECK_DELAYS,
    CLEAR_GLASS_BREAK_PREFIX,
    CONF_ARM_ORIGINS,
    CONF_GATEWAY_TESTS,
    CONF_GLASS_BREAK_MINUTES,
    CONF_GLASS_BREAKS,
    CONF_PROTECT_API_KEY,
    DOMAIN,
    GLASS_BREAKS_LOOK_BACK,
    PROTECT_MAX_AGE,
    PROTECT_RECONNECT_MAX,
    PROTECT_RETRY_INTERVAL,
    PROTECT_WRITE_GAP,
    RECONNECT_MAX,
    RECONNECT_MIN,
    REFUSED_PAUSE,
    UPDATE_INTERVAL,
    setting,
)
from .protect import (
    POWER_BATTERY,
    GatewayTest,
    GlassBreakSensor,
    ProtectState,
    join_breaks,
    logged_breaks,
    notice_breaks,
    parse_gateway_test,
    parse_protect,
    reports_glass_break,
)
from .protect_updates import MODEL_EVENT, decode_update, merge

if TYPE_CHECKING:
    from .coordinator import NetworkConfigEntry

_LOGGER = logging.getLogger(__name__)


class ProtectCoordinator(DataUpdateCoordinator[ProtectState | None]):
    """The state of UniFi Protect's devices; None without Protect, or while it is not readable.

    A failed read is no failed update: a console without Protect, a user who
    may not read it or a Protect that restarts is no fault of the
    integration, and a login Protect rejects is no wrong password.
    """

    config_entry: NetworkConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: NetworkConfigEntry,
        client: NetworkClient,
        origins: ArmOrigins,
        actions: ActionLog,
        admin_client: NetworkClient | None,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} protect",
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self.actions = actions
        self._admin_client = admin_client
        # Whether Protect was reached; None: not known yet. A rejected login or
        # certificate says nothing about that and leaves it as it is
        self.connected: bool | None = None
        # Successful reads so far, to tell a sensor that is gone from a single gap
        self.reads = 0
        self._linkstations: list[dict[str, Any]] = []
        self._sensors: list[dict[str, Any]] = []
        self._read_at: datetime | None = None
        # Every glass-break sensor as last seen, to tell a new glass break
        self._glass_break_known: dict[str, GlassBreakSensor] = {}
        # The last glass breaks of each sensor by MAC, oldest first
        self.glass_breaks: dict[str, list[datetime]] = {
            mac: [at for text in texts if (at := dt_util.parse_datetime(str(text)))]
            for mac, texts in (entry.data.get(CONF_GLASS_BREAKS) or {}).items()
        }
        # Whether Protect's event log was asked for earlier ones
        self._log_read = False
        # Who armed and disarmed the alarm, newest first, and when that was last read
        self._arm_changes: list[ArmChange] = []
        self._arm_read_at: datetime | None = None
        self._arm_readable = False
        # Who in Home Assistant made them, by the ID of the change
        self.origins = origins
        self.arm_origins: dict[str, ArmOrigin] = {
            ident: origin
            for ident, data in (entry.data.get(CONF_ARM_ORIGINS) or {}).items()
            if (origin := ArmOrigin.from_dict(data))
        }
        # Updates that came in while a read was on its way: its answer may be older
        self._reading = False
        self._meanwhile: list[tuple[str, dict[str, Any]]] = []
        self._has_sensors = asyncio.Event()
        # The newest write per control, and when the next write may go out (loop time)
        self._write_lock = asyncio.Lock()
        self._next_write = 0.0
        self._newest: dict[tuple[str, str], object] = {}
        # The last test of each gateway by MAC, and the gateways tested right now
        kept = entry.data.get(CONF_GATEWAY_TESTS) or {}
        self.gateway_tests: dict[str, GatewayTest] = {
            mac: test for mac, data in kept.items() if (test := GatewayTest.from_dict(data))
        }
        self.testing: set[str] = set()
        # The alarm's profiles; None while they are not known
        self.arm_profiles: list[ArmProfile] | None = None
        # Whether they were not readable, to warn once about it
        self._profiles_failing = False
        # The same for acknowledging glass breaks, and until when it is left after a refusal
        self._clear_failing = False
        self._clear_after: datetime | None = None

    async def _async_update_data(self) -> ProtectState | None:
        """Read the devices; a failed read keeps the last ones for ``PROTECT_MAX_AGE``.

        After that they are unknown, since an alarm must not look fine on old
        values. A console that never handed anything out is asked less often.
        """
        self._reading = True
        self._meanwhile.clear()
        try:
            linkstations, sensors = await asyncio.gather(
                self.client.get_linkstations(), self.client.get_protect_sensors()
            )
        except NetworkError as err:
            _LOGGER.debug("UniFi Protect not readable: %s", err)
            self.arm_profiles = None
            return self._not_readable(err)
        finally:
            self._reading = False
        if self.connected is not True and self._read_at is not None:
            _LOGGER.info("UniFi Protect is readable again")
        self.connected = True
        self.reads += 1
        self.update_interval = UPDATE_INTERVAL
        self._read_at = dt_util.utcnow()
        self._linkstations, self._sensors = linkstations, sensors
        for ident, changes in self._meanwhile:
            self._merge(ident, changes)
        if sensors:
            self._has_sensors.set()
        if not self._log_read:
            await self._read_log()
        # What is open before the alarm's state is read, so that state is the newer one
        seen = parse_protect([], self._sensors).glass_break
        await asyncio.gather(self._read_arming(), self._read_profiles())
        state = self._build()
        # Only now: the glass break is kept, Protect drops its time
        return self._build() if await self._clear_breaks(seen) else state

    async def _clear_breaks(self, seen: dict[str, GlassBreakSensor]) -> bool:
        """Acknowledge glass breaks in Protect where that is switched on; return whether it tried.

        Only if every alarm profile has been disarmed since before the glass
        break: one that set the alarm off stays for somebody to look at. While
        the alarm's state is not known nothing is acknowledged. A write may
        take a while, so each further one waits for a fresh look at both.
        """
        now = dt_util.utcnow()
        if self._admin_client is None or (self._clear_after and now < self._clear_after):
            return False
        since = disarmed_since(self.arm_profiles or [])
        if since is None:
            return False
        options = self.config_entry.options
        tried = False
        for mac, sensor in seen.items():
            at = sensor.last_break
            if not options.get(f"{CLEAR_GLASS_BREAK_PREFIX}{mac}") or at is None or at < since:
                continue
            if tried and ((since := await self._look_again()) is None or at < since):
                break
            # A newer one came in meanwhile, or somebody was faster: the next read decides
            present = parse_protect([], self._sensors).glass_break.get(mac)
            if present is None or present.last_break != at or sensor.ident is None:
                continue
            tried = True
            try:
                async with (
                    self.actions.write(CLEAR_GLASS_BREAK, AUTOMATIC, sensor.name),
                    self._admin_write("console_write_failed") as client,
                ):
                    await self._clear_break(client, sensor.ident)
            except HomeAssistantError as err:
                if not self._clear_failing:
                    self._clear_failing = True
                    _LOGGER.warning(
                        "The glass break of %s could not be acknowledged: %s", sensor.name, err
                    )
                if refused(err):
                    self._clear_after = now + REFUSED_PAUSE
                    break
                continue
            self._clear_failing = False
            _LOGGER.info("Acknowledged the glass break of %s", sensor.name)
            # Not a newer one that came in during the write
            present = parse_protect([], self._sensors).glass_break.get(mac)
            if present is not None and present.last_break == at:
                self._merge(sensor.ident, {"glassBreakTriggeredAt": None})
        return tried

    async def _look_again(self) -> datetime | None:
        """Read the sensors and then the alarm once more; return since when it is disarmed.

        None: it is not, or one of the two is not readable.
        """
        self._reading = True
        self._meanwhile.clear()
        try:
            self._sensors = await self.client.get_protect_sensors()
        except NetworkError as err:
            _LOGGER.debug("UniFi Protect not readable: %s", err)
            return None
        finally:
            self._reading = False
        for ident, changes in self._meanwhile:
            self._merge(ident, changes)
        await self._read_profiles()
        return disarmed_since(self.arm_profiles or [])

    async def _clear_break(self, client: NetworkClient, ident: str) -> None:
        """Acknowledge a glass break; without a clear answer, look whether Protect took it.

        Protect may acknowledge it and still leave the request unanswered.
        """
        try:
            await client.clear_glass_break(ident)
        except NetworkAuthError, NetworkPermissionError, NetworkCertificateError:
            # Refused before Protect looked at it
            raise
        except NetworkError as err:
            if not await self._is_cleared(ident):
                raise
            _LOGGER.debug("Protect acknowledged the glass break without an answer: %s", err)

    async def _is_cleared(self, ident: str) -> bool:
        """Return whether Protect dropped the time of a sensor's glass break."""
        for delay in CLEAR_CHECK_DELAYS:
            await asyncio.sleep(delay)
            try:
                sensors = await self.client.get_protect_sensors()
            except NetworkError as err:
                _LOGGER.debug("The acknowledgement could not be checked: %s", err)
                continue
            found = parse_protect([], sensors).glass_break.values()
            if any(s.ident == ident and s.last_break is None for s in found):
                return True
        return False

    async def _read_profiles(self) -> None:
        """Read the state of the alarm from Protect's official API, if its key was given.

        The one source for everything that depends on the state. A failed read
        makes it unknown: an old state must not pass for the present one.
        """
        api_key = self.config_entry.data.get(CONF_PROTECT_API_KEY)
        if not api_key:
            return
        try:
            self.arm_profiles = parse_arm_profiles(await self.client.get_arm_profiles(api_key))
        except NetworkError as err:
            self.arm_profiles = None
            if not self._profiles_failing:
                self._profiles_failing = True
                _LOGGER.warning("The state of UniFi Protect's alarm is not readable: %s", err)
            return
        self._profiles_failing = False

    @property
    def glass_break_hold(self) -> timedelta:
        """Return how long a glass break shows, as set on the page."""
        return timedelta(minutes=setting(self.config_entry.options, CONF_GLASS_BREAK_MINUTES))

    @property
    def arm_changes(self) -> list[ArmChange] | None:
        """Return who armed and disarmed the alarm, newest first; None: the log is not readable."""
        return self._arm_changes if self._arm_readable else None

    async def _read_arming(self) -> None:
        """Read from Protect's event log who armed and disarmed the alarm.

        After a failed read the next one asks from the last successful one on.
        """
        now = dt_util.utcnow()
        start = self._arm_read_at - ARM_OVERLAP if self._arm_read_at else now - ARM_LOOK_BACK
        try:
            events = await self.client.get_arm_events(start, now + ARM_OVERLAP)
        except NetworkError as err:
            _LOGGER.debug("The alarm in UniFi Protect's event log is not readable: %s", err)
            self._arm_readable = False
            return
        self._arm_readable = True
        self._arm_read_at = now
        self._arm_changes = join_arm_changes(
            self._arm_changes, parse_arm_changes(events), ARM_CHANGES_KEPT
        )
        await self._find_origins()

    async def _find_origins(self) -> None:
        """Add who in Home Assistant made the newest changes and keep it."""
        newest = self._arm_changes[:ARM_ORIGINS_KEPT]
        origins = {
            c.ident: self.arm_origins[c.ident] for c in newest if c.ident in self.arm_origins
        }
        for change in newest:
            if change.ident not in origins and (origin := await self.origins.async_find(change)):
                origins[change.ident] = origin
        origins = follow_exit_delays(newest, origins)
        if origins == self.arm_origins:
            return
        self.arm_origins = origins
        self._keep(CONF_ARM_ORIGINS, {ident: origin.as_dict() for ident, origin in origins.items()})

    async def _read_log(self) -> None:
        """Take over the glass breaks Protect logged before, or while nobody was reading it.

        Only a history: without it the ones that come in here still count.
        """
        self._log_read = True
        if not any(reports_glass_break(raw) for raw in self._sensors):
            return
        now = dt_util.utcnow()
        try:
            events = await self.client.get_sensor_alarms(now - GLASS_BREAKS_LOOK_BACK, now)
        except NetworkError as err:
            _LOGGER.debug("UniFi Protect's event log is not readable: %s", err)
            return
        self._add_breaks(logged_breaks(events, self._sensors))

    def _add_breaks(self, new: dict[str, list[datetime]]) -> None:
        """Add glass breaks to the last ones of their sensors and keep them."""
        joined = {
            mac: join_breaks(self.glass_breaks.get(mac, ()), breaks) for mac, breaks in new.items()
        }
        if joined.items() <= self.glass_breaks.items():
            return
        self.glass_breaks |= joined
        self._keep(
            CONF_GLASS_BREAKS,
            {mac: [at.isoformat() for at in breaks] for mac, breaks in self.glass_breaks.items()},
        )

    def _not_readable(self, err: NetworkError) -> ProtectState | None:
        if not isinstance(err, NetworkAuthError | NetworkCertificateError):
            if self.connected:
                _LOGGER.info("UniFi Protect is not readable: %s", err)
            self.connected = False
        if self._read_at is None:
            self.update_interval = PROTECT_RETRY_INTERVAL
            return None
        if dt_util.utcnow() - self._read_at >= PROTECT_MAX_AGE:
            return None
        return self.data

    def _build(self) -> ProtectState:
        state = notice_breaks(
            parse_protect(self._linkstations, self._sensors),
            self._glass_break_known,
            {mac: breaks[-1] for mac, breaks in self.glass_breaks.items() if breaks},
            dt_util.utcnow(),
            self.glass_break_hold,
        )
        self._glass_break_known.update(state.glass_break)
        self._add_breaks(
            {mac: [s.last_break] for mac, s in state.glass_break.items() if s.last_break}
        )
        return state

    def _keep(self, key: str, value: dict[str, Any]) -> None:
        """Keep something Protect does not in the config entry, across restarts."""
        self.hass.config_entries.async_update_entry(
            self.config_entry, data={**self.config_entry.data, key: value}
        )

    def _merge(self, ident: str, changes: dict[str, Any]) -> bool:
        """Merge changed fields into a sensor; return whether it is known."""
        for index, raw in enumerate(self._sensors):
            if raw.get("id") == ident:
                self._sensors[index] = merge(raw, changes)
                return True
        return False

    @callback
    def _apply(self, ident: str, changes: dict[str, Any]) -> None:
        """Take changed fields of a sensor over and tell the entities."""
        if self._reading:
            self._meanwhile.append((ident, changes))
        # The poll decides whether Protect is readable; an update only refines that
        if not self._merge(ident, changes) or self.data is None:
            return
        # Not async_set_updated_data: it would put the poll off with every update
        self.data = self._build()
        self.async_update_listeners()

    @callback
    def handle_packet(self, packet: bytes) -> None:
        """Take over an update Protect pushed."""
        try:
            decoded = decode_update(packet)
        except ValueError as err:
            _LOGGER.debug("Unreadable update of UniFi Protect: %s", err)
            return
        if decoded is None:
            return
        action, changes = decoded
        if action["modelKey"] == MODEL_EVENT:
            if changes.get("type") in ARM_EVENTS:
                self.refresh_soon()
            return
        ident = str(action.get("id"))
        kind = action.get("action")
        if kind == "update" and changes:
            self._apply(ident, changes)
        elif (kind == "add" and changes.get("type") in (None, SENSOR_TYPE)) or (
            kind == "remove" and any(raw.get("id") == ident for raw in self._sensors)
        ):
            self.refresh_soon()

    @callback
    def refresh_soon(self) -> None:
        """Read everything again; the coordinator allows that every 10 s at most."""
        self.config_entry.async_create_task(
            self.hass, self.async_request_refresh(), "network_plus protect refresh"
        )

    async def async_listen(self) -> None:
        """Follow Protect's updates for as long as the entry is loaded.

        Only once Protect reported a sensor. The poll goes on beside it, so
        a missing websocket only makes the values up to a minute older.
        """
        delay = RECONNECT_MIN
        while True:
            await self._has_sensors.wait()
            worked = False

            @callback
            def _on_packet(packet: bytes) -> None:
                nonlocal worked
                worked = True
                self.handle_packet(packet)

            try:
                # A read after the connection stands leaves no gap before the first update
                await self.client.listen_protect(_on_packet, self.refresh_soon)
            except NetworkAuthError as err:
                # Not again and again with a login that is refused
                _LOGGER.debug("Updates of UniFi Protect rejected: %s", err)
                await asyncio.sleep(RECONNECT_MAX)
                continue
            except NetworkError as err:
                _LOGGER.debug("Updates of UniFi Protect ended: %s", err)
            except Exception:
                # An update the integration cannot handle must not end the listener
                _LOGGER.exception("Unexpected error while handling an update of UniFi Protect")
            if worked:
                delay = RECONNECT_MIN
            await asyncio.sleep(delay)
            if not worked:
                delay = min(delay * 2, PROTECT_RECONNECT_MAX)

    async def async_change_sensor(
        self,
        ident: str,
        control: str,
        changes: dict[str, Any],
        by: Cause = None,
        name: str | None = None,
    ) -> None:
        """Write changed settings of a sensor with the admin credentials.

        ``name`` is what the control is called, for the log.

        One write at a time with a pause between them, so a slider or an
        automation cannot flood the console. Of several waiting values for
        one control only the newest is written.
        """
        token = object()
        self._newest[ident, control] = token
        async with self._write_lock:
            await asyncio.sleep(max(0.0, self._next_write - self.hass.loop.time()))
            if self._newest[ident, control] is not token:
                return
            try:
                async with (
                    self.actions.write(CHANGE_SENSOR, by, self._sensor_name(ident)) as action,
                    self._admin_write("console_write_failed") as client,
                ):
                    action.setting, action.value = name or control, _written(changes)
                    await client.change_protect_sensor(ident, changes)
            finally:
                self._next_write = self.hass.loop.time() + PROTECT_WRITE_GAP
            self._apply(ident, changes)

    def _sensor_name(self, ident: str) -> str | None:
        listed = self.data.listed.values() if self.data else ()
        return next((sensor.name for sensor in listed if sensor.ident == ident), None)

    def _require_admin(self) -> NetworkClient:
        if self._admin_client is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_admin")
        return self._admin_client

    @asynccontextmanager
    async def _admin_write(self, failed_key: str) -> AsyncIterator[NetworkClient]:
        """Give the admin client to a write and turn its errors into readable ones.

        ``failed_key`` names the message for an error that is neither a
        rejected login nor missing rights.
        """
        client = self._require_admin()
        try:
            yield client
        except NetworkPermissionError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="protect_not_allowed"
            ) from err
        except NetworkAuthError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="admin_login_rejected"
            ) from err
        except NetworkError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=failed_key,
                translation_placeholders={"error": str(err)},
            ) from err

    async def async_test_gateway(self, ident: str | None, by: Cause = None) -> None:
        """Test a gateway's battery and modem with the admin credentials; wait for the result.

        A test that gives no result is an error and leaves the last one as it
        is. Protect offers none on battery power, so it is refused then.
        """
        gateways = self.data.gateways if self.data else {}
        gateway = next((g for g in gateways.values() if g.ident == ident), None)
        if ident is None or gateway is None or not gateway.online:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="gateway_not_reached"
            )
        if gateway.power_source == POWER_BATTERY:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="gateway_on_battery"
            )
        if gateway.mac in self.testing:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="gateway_test_running"
            )
        self._require_admin()
        self.testing.add(gateway.mac)
        try:
            async with (
                self.actions.write(TEST_GATEWAY, by, gateway.name) as action,
                self._admin_write("gateway_test_no_result") as client,
            ):
                answer = await client.test_linkstation(ident)
                test = parse_gateway_test(answer, dt_util.utcnow())
                action.value = "passed" if test.passed else "failed"
        finally:
            self.testing.discard(gateway.mac)
        # A gateway Protect no longer has leaves with the next test
        self.gateway_tests = {
            **{mac: kept for mac, kept in self.gateway_tests.items() if mac in gateways},
            gateway.mac: test,
        }
        self._keep(
            CONF_GATEWAY_TESTS, {mac: kept.as_dict() for mac, kept in self.gateway_tests.items()}
        )
        self.async_update_listeners()


def _written(changes: Any) -> Any:
    """Return the value of a change, which sits below the names of its fields."""
    while isinstance(changes, dict):
        changes = next(iter(changes.values()))
    return changes
