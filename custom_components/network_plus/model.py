"""What the integration knows about the gateway, its uplinks and the LTE backup.

Read from the devices' runtime objects (``stat/device`` or the websocket's
``device:sync``, both carry the same fields), the uplink configuration and
the console's list of active clients. Only named fields are taken over: the
raw objects hold secrets such as the SIM PIN and the APN credentials of an
LTE device, and they never leave this module.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
import hashlib
import ipaddress
import logging
import math
import re
from typing import Any

_LOGGER = logging.getLogger(__name__)

# Values of ``last_wan_status``. Only "online" was seen on a live console; an
# unknown value means "unknown", never "offline" (an uplink is reported as down
# only when the gateway says so).
ONLINE = frozenset({"online"})
OFFLINE = frozenset({"offline", "down", "disconnected", "failed"})

# Client types of the console's active-client list that are on the LAN; every
# other type (TELEPORT, VPN) is a remote client.
LOCAL_CLIENT_TYPES = frozenset({"WIRED", "WIRELESS"})

# Network group of an uplink -> port object of the gateway (WAN -> wan1)
_WAN_GROUP = re.compile(r"^WAN(\d*)$")

# Values of ``speedtest-status.status_summary`` of the gateway's runtime object
SPEEDTEST_RUNNING = 1
SPEEDTEST_FINISHED = 2

# A transition timestamp this close to a seen switch of the active uplink
# belongs to that switch, and a fresh timestamp waits this long for a switch
# to follow before it counts as a brief failover: the console's clock and
# Home Assistant's may differ by a few seconds, and the timestamp may arrive
# a push before or after the switch itself.
SWITCH_TOLERANCE = timedelta(seconds=30)

# Event types of the "Internet" event entity
EVENT_FAILOVER = "failover"
EVENT_RESTORED = "restored"
EVENT_BRIEF_FAILOVER = "brief_failover"
EVENT_UPLINK_DOWN = "uplink_down"
EVENT_UPLINK_UP = "uplink_up"
EVENT_PUBLIC_IP_CHANGED = "public_ip_changed"
EVENT_DRILL_COMPLETED = "drill_completed"
EVENT_STATUS_STALE = "status_stale"
EVENT_UPLINK_UNSTABLE = "uplink_unstable"
EVENT_UPLINK_STABLE = "uplink_stable"
EVENT_INTERNET_LOST = "internet_lost"
EVENT_INTERNET_RESTORED = "internet_restored"
EVENT_TYPES = [
    EVENT_FAILOVER,
    EVENT_RESTORED,
    EVENT_BRIEF_FAILOVER,
    EVENT_UPLINK_DOWN,
    EVENT_UPLINK_UP,
    EVENT_PUBLIC_IP_CHANGED,
    EVENT_DRILL_COMPLETED,
    EVENT_STATUS_STALE,
    EVENT_UPLINK_UNSTABLE,
    EVENT_UPLINK_STABLE,
    EVENT_INTERNET_LOST,
    EVENT_INTERNET_RESTORED,
]

# Why a cellular backup the gateway reports offline works all the same: the
# gateway routes over it, or its device is registered, ready and within its
# data limit
STALE_CARRIED = "carried"
STALE_DEVICE = "device"


def normalize_mac(value: Any) -> str:
    """Return the MAC as the console sends it, lower case; "" if there is none."""
    return str(value or "").lower()


@dataclass(frozen=True, slots=True)
class Gateway:
    """The gateway as a device."""

    mac: str
    name: str
    model: str
    version: str | None


@dataclass(frozen=True, slots=True)
class Uplink:
    """One internet uplink the gateway monitors."""

    key: str  # network group, for example WAN, WAN2, WAN_LTE_FAILOVER
    name: str  # name set in UniFi Network
    priority: int  # failover priority; 1 first, 0 or less (LTE backup) last
    online: bool | None
    latency: int | None = None  # ms, average of the gateway's monitors
    availability: float | None = None  # %, over the gateway's monitoring period
    ipv4: str | None = None  # public address of the uplink's port
    ipv6: str | None = None
    config_id: str | None = None  # the uplink network in the console's configuration
    wan_type: str | None = None  # dhcp, static, pppoe or disabled
    port: str | None = None  # the gateway's port object (wan1, wan2); the LTE backup has none
    link_speed: int | None = None  # Mbit/s the port negotiated; None while the link is down
    full_duplex: bool | None = None


@dataclass(frozen=True, slots=True)
class Speedtest:
    """The gateway's last speed test."""

    download: float | None  # Mbit/s
    upload: float | None  # Mbit/s
    ping: int | None  # ms
    last_run: datetime | None
    status: str | None
    uplink: str | None = None  # key of the uplink the test ran over; None if not reported
    running: bool | None = None  # a test is in progress; None if the console does not say


# Where the billing period's LTE usage comes from
SOURCE_EXTERNAL = "external"
SOURCE_UNIFI = "unifi"

# Why the other entity's usage is not taken
EXTERNAL_NOT_FOUND = "not_found"
EXTERNAL_UNAVAILABLE = "unavailable"
EXTERNAL_NOT_A_NUMBER = "not_a_number"
EXTERNAL_UNIT = "unit"
EXTERNAL_STALE = "stale"
EXTERNAL_OLD_PERIOD = "old_period"
EXTERNAL_SEVERAL_DEVICES = "several_devices"
EXTERNAL_NO_TOTAL = "no_total"  # beside the remaining data the plan's size is not usable


@dataclass(frozen=True, slots=True)
class ExternalUsage:
    """The data plan's usage as another entity reports it, for example read from the provider."""

    entity_id: str  # the entity with the usage, or with the data remaining
    used: int | None  # bytes this billing period; None while not usable
    total: int | None = None  # bytes; the plan's size, if an entity for it reports one
    reported_at: datetime | None = None  # when the entity last reported its value
    problem: str | None = None  # why ``used`` is not usable, one of EXTERNAL_*


@dataclass(frozen=True, slots=True)
class Forecast:
    """Whether the data plan lasts until the period's end, as a binary sensor says (on: it does not)."""

    entity_id: str
    short: bool | None  # True: it will not last; None while not usable
    reported_at: datetime | None = None
    problem: str | None = None  # why ``short`` is not usable, one of EXTERNAL_*


@dataclass(frozen=True, slots=True)
class LteBackup:
    """The LTE backup device and its data plan."""

    mac: str
    name: str
    model: str
    version: str | None
    connected: bool | None  # registered in the mobile network
    in_use: bool | None  # the gateway currently routes over LTE
    usage_bytes: int | None  # this calendar month, as the console counts it
    soft_limit: int | None  # bytes; the console warns here
    hard_limit: int | None  # bytes; the data plan set in UniFi Network
    limit_enabled: bool
    rssi: int | None  # dBm
    rsrp: int | None  # dBm
    state: str | None = None  # lte_state as the console reports it, for example "ready"
    sim_pin_required: bool | None = None
    sim_pin_verified: bool | None = None
    sim_pin_tries_left: int | None = None
    # The day the data plan starts a new period; on another day than the 1st
    # the period's bytes come from the console's daily reports
    billing_day: int = 1
    period_bytes: int | None = None  # since the start of the billing period
    period_start: datetime | None = None

    # The data plan's usage as another entity reports it; None without one
    external: ExternalUsage | None = None
    # Whether the plan lasts, as another entity forecasts it; None without one
    forecast: Forecast | None = None

    @property
    def console_plan_bytes(self) -> int | None:
        """Return the bytes the console counts in this billing period."""
        return self.usage_bytes if self.billing_day == 1 else self.period_bytes

    @property
    def external_bytes(self) -> int | None:
        """Return the bytes the other entity reports, while they are usable."""
        return self.external.used if self.external is not None else None

    @property
    def source(self) -> str:
        """Return where the billing period's usage comes from: the other entity or the console."""
        return SOURCE_EXTERNAL if self.external_bytes is not None else SOURCE_UNIFI

    @property
    def plan_bytes(self) -> int | None:
        """Return the bytes the data plan counts: this billing period.

        The other entity's value while it is usable (the provider sees every
        device on the plan), else the console's.
        """
        external = self.external_bytes
        return external if external is not None else self.console_plan_bytes

    @property
    def external_total(self) -> int | None:
        """Return the plan's size the other entities report, while the usage is taken from them."""
        if self.external is None or self.external.used is None:
            return None
        return self.external.total or None

    @property
    def plan_limit(self) -> int | None:
        """Return the plan's size the usage counts against.

        The size the other entity reports while its usage is taken, else the
        data limit set in UniFi Network (while it is turned on).
        """
        total = self.external_total
        if total is not None:
            return total
        return self.hard_limit if self.limit_enabled else None

    @property
    def plan_warning(self) -> int | None:
        """Return the warning limit against the plan's size.

        Against a size the other entity reports it is the console's warning
        share of that size, so it warns at the same share.
        """
        if not self.limit_enabled or self.soft_limit is None:
            return None
        total = self.external_total
        if total is None:
            return self.soft_limit
        if not self.hard_limit:
            return None
        return round(self.soft_limit / self.hard_limit * total)

    @property
    def usage_percent(self) -> float | None:
        """Return how much of the data plan is used this billing period, in percent."""
        used, limit = self.plan_bytes, self.plan_limit
        if used is None or not limit:
            return None
        return used / limit * 100

    @property
    def month_percent(self) -> float | None:
        """Return how much of the data plan the console counts as used this calendar month.

        The console's own warning and data limits go by this share; they reset
        on the 1st, whatever the billing day.
        """
        return self._percent(self.usage_bytes)

    @property
    def highest_percent(self) -> float | None:
        """Return the higher of the billing period's share and the console's monthly share."""
        values = [v for v in (self.usage_percent, self.month_percent) if v is not None]
        return max(values) if values else None

    @property
    def guard_percent(self) -> float | None:
        """Return the highest share for the guard of "Enforce backup uplink".

        The other entity's usage against its plan size (or the console's data
        limit), and the console's billing period and calendar month against
        its data limit: the console counts at once, a provider only later,
        and the console's own data limit goes by its month. Unlike the shares
        above, it counts also while the console's data limit is turned off,
        as long as the console still reports the plan's size.
        """
        values = [] if (console := self.console_guard_percent) is None else [console]
        external, size = self.external_bytes, self.external_total or self.hard_limit
        if external is not None and size:
            values.append(external / size * 100)
        return max(values) if values else None

    @property
    def console_guard_percent(self) -> float | None:
        """Return the console's highest share of its own data limit: billing period or calendar month.

        The console cuts the backup off at that limit, whatever the plan
        says, and then keeps it offline until it restarts.
        """
        values = [
            used / self.hard_limit * 100
            for used in (self.console_plan_bytes, self.usage_bytes)
            if used is not None and self.hard_limit
        ]
        return max(values) if values else None

    @property
    def plan_remaining(self) -> int | None:
        """Return the bytes left of the plan this period; None without a size."""
        used, limit = self.plan_bytes, self.plan_limit
        if used is None or not limit:
            return None
        return max(limit - used, 0)

    def _percent(self, used: int | None) -> float | None:
        if used is None or not self.hard_limit or not self.limit_enabled:
            return None
        return used / self.hard_limit * 100

    @property
    def sim_problem(self) -> bool | None:
        """Return whether the SIM keeps the device from connecting.

        That is a PIN the device could not verify, or no PIN tries left (the
        SIM wants its PUK). None while the console does not report the flags.
        """
        if self.sim_pin_tries_left == 0:
            return True
        if self.sim_pin_required is None:
            return None
        if not self.sim_pin_required:
            return False
        if self.sim_pin_verified is None:
            return None
        return not self.sim_pin_verified


# Why a speed test over the backup uplink failed, for the page to name it
BACKUP_TEST_NO_FAILOVER = "no_failover"
BACKUP_TEST_NO_RESULT = "no_result"
BACKUP_TEST_NO_RETURN = "no_return"
BACKUP_TEST_CANCELLED = "cancelled"
BACKUP_TEST_ERROR = "error"


def iso_text(value: datetime | None) -> str | None:
    """Return ``value`` as ISO text; None stays None."""
    return value.isoformat() if value is not None else None


@dataclass(slots=True)
class BackupTest:
    """The speed test over the backup uplink that runs, or ran last, for the page.

    The times of its steps and its result are kept in the drill it runs as;
    only when it ended and why it failed are its own.
    """

    started_at: datetime
    ended_at: datetime | None = None
    error: str | None = None  # one of BACKUP_TEST_*
    message: str | None = None  # what went wrong, as Home Assistant said it

    def as_dict(self, drill: Drill | None) -> dict[str, Any]:
        """Return the test with the steps of its drill, as the page shows it."""
        own = drill if drill is not None and drill.started_at >= self.started_at else None
        return {
            **(own.event_attributes() if own else {"speedtest": True}),
            "started_at": self.started_at.isoformat(),
            "ended_at": iso_text(self.ended_at),
            "error": self.error,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class Drill:
    """A backup drill: the preferred uplink switched off on purpose, and what followed.

    Times are Home Assistant's clock, so the durations compare across drills.
    A drill that ran for a speed test over the backup keeps its result.
    """

    started_at: datetime  # the switch turned on
    usage_start: int | None = None  # LTE bytes used at the start
    failover_at: datetime | None = None  # the gateway routed over the backup
    ended_at: datetime | None = None  # the switch turned off
    restored_at: datetime | None = None  # the gateway routed over the preferred uplink again
    usage_end: int | None = None
    speedtest: bool = False  # ran for a speed test over the backup
    result_at: datetime | None = None  # the speed test's result arrived
    download: float | None = None  # Mbit/s
    upload: float | None = None  # Mbit/s
    ping: int | None = None  # ms
    error: str | None = None  # why the speed test did not finish, one of BACKUP_TEST_*

    @property
    def completed(self) -> bool:
        """Return whether the gateway is back on the preferred uplink."""
        return self.restored_at is not None

    @property
    def failover_seconds(self) -> float | None:
        """Return how long the gateway took to switch to the backup."""
        if self.failover_at is None:
            return None
        return max((self.failover_at - self.started_at).total_seconds(), 0.0)

    @property
    def restore_seconds(self) -> float | None:
        """Return how long the gateway took to come back; None if it came back on its own."""
        if self.restored_at is None or self.ended_at is None or self.restored_at < self.ended_at:
            return None
        return (self.restored_at - self.ended_at).total_seconds()

    @property
    def data_used(self) -> int | None:
        """Return the LTE bytes the drill cost; None across a reset of the monthly counter."""
        if self.usage_start is None or self.usage_end is None or self.usage_end < self.usage_start:
            return None
        return self.usage_end - self.usage_start

    def as_dict(self) -> dict[str, Any]:
        """Return the drill as the entry stores it."""
        return {
            "started_at": self.started_at.isoformat(),
            "usage_start": self.usage_start,
            "failover_at": iso_text(self.failover_at),
            "ended_at": iso_text(self.ended_at),
            "restored_at": iso_text(self.restored_at),
            "usage_end": self.usage_end,
            "speedtest": self.speedtest,
            "result_at": iso_text(self.result_at),
            "download": self.download,
            "upload": self.upload,
            "ping": self.ping,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: Any) -> Drill | None:
        """Return the drill the entry stored; None if there is none or it is unreadable."""
        if not isinstance(data, dict):
            return None
        started = _iso(data.get("started_at"))
        if started is None:
            return None
        error = data.get("error")
        return cls(
            started_at=started,
            usage_start=_int(data.get("usage_start")),
            failover_at=_iso(data.get("failover_at")),
            ended_at=_iso(data.get("ended_at")),
            restored_at=_iso(data.get("restored_at")),
            usage_end=_int(data.get("usage_end")),
            speedtest=data.get("speedtest") is True,
            result_at=_iso(data.get("result_at")),
            download=_float(data.get("download")),
            upload=_float(data.get("upload")),
            ping=_int(data.get("ping")),
            error=error if isinstance(error, str) else None,
        )

    def event_attributes(self) -> dict[str, Any]:
        """Return what the event "drill_completed" carries: the steps with their times and,
        for a speed test over the backup, its result."""
        return {
            "started_at": self.started_at.isoformat(),
            "failover_seconds": self.failover_seconds,
            "restore_seconds": self.restore_seconds,
            "data_used_bytes": self.data_used,
            "on_backup_at": iso_text(self.failover_at),
            "switched_back_at": iso_text(self.ended_at),
            "back_at": iso_text(self.restored_at),
            "speedtest": self.speedtest,
            "result_at": iso_text(self.result_at),
            "download": self.download,
            "upload": self.upload,
            "ping": self.ping,
            "error": self.error,
        }


def drill_progress(
    drill: Drill, switches: list[UplinkEvent], now: datetime, usage: int | None
) -> Drill:
    """Return the drill advanced by the switches of the active uplink seen at ``now``.

    The first failover marks when the gateway switched to the backup; a
    return marks the end, with the LTE usage of that moment.
    """
    for event in switches:
        if event.type == EVENT_FAILOVER and drill.failover_at is None:
            drill = replace(drill, failover_at=now)
        elif event.type == EVENT_RESTORED and drill.restored_at is None:
            drill = replace(drill, restored_at=now, usage_end=usage)
    return drill


def lte_usage(state: NetworkState) -> int | None:
    """Return the LTE bytes used this month over all LTE devices; None if none reports."""
    values = [lte.usage_bytes for lte in (state.lte or {}).values() if lte.usage_bytes is not None]
    return sum(values) if values else None


@dataclass(frozen=True, slots=True)
class LteReports:
    """The console's daily and monthly LTE reports, read on one day of the console.

    Bytes per device (by MAC): per day since the 1st of the previous month,
    and the previous calendar month as a whole.
    """

    day: date  # the console's date when the reports were read
    read_at: datetime
    daily: dict[str, dict[date, float]]
    previous_month: dict[str, float]


def parse_lte_reports(
    daily: list[dict[str, Any]],
    monthly: list[dict[str, Any]],
    zone: tzinfo,
    now: datetime,
) -> LteReports:
    """Build the reports from the console's rows; ``now`` is in the console's time zone."""
    first = month_start(now.date())
    previous = month_start(first - timedelta(days=1))
    days: dict[str, dict[date, float]] = {}
    for mac, day, used in _report_rows(daily, zone):
        per_day = days.setdefault(mac, {})
        per_day[day] = per_day.get(day, 0.0) + used
    months: dict[str, float] = {}
    for mac, day, used in _report_rows(monthly, zone):
        if day == previous:
            months[mac] = months.get(mac, 0.0) + used
    return LteReports(day=now.date(), read_at=now, daily=days, previous_month=months)


def _report_rows(rows: list[dict[str, Any]], zone: tzinfo) -> list[tuple[str, date, float]]:
    """Return MAC, date and LTE bytes of every report row that carries them."""
    found = []
    for row in rows:
        mac = normalize_mac(row.get("ap"))
        start = _timestamp_ms(row.get("time"))
        rx, tx = _float(row.get("lte_rxbytes")), _float(row.get("lte_txbytes"))
        if mac and start is not None and rx is not None and tx is not None:
            found.append((mac, start.astimezone(zone).date(), rx + tx))
    return found


def month_start(day: date) -> date:
    """Return the 1st of the month of ``day``."""
    return day.replace(day=1)


def billing_period_start(today: date, billing_day: int) -> date:
    """Return the first day of the billing period ``today`` belongs to."""
    if today.day >= billing_day:
        return today.replace(day=billing_day)
    previous = month_start(today) - timedelta(days=1)
    return previous.replace(day=billing_day)


def period_usage(
    month_bytes: int | None,
    now: datetime,
    billing_day: int,
    daily: dict[date, float],
    previous_month: float | None,
) -> int | None:
    """Return the LTE bytes used since the billing period started.

    ``month_bytes`` is the console's counter for the calendar month, exact and
    current. Only closed days come from the reports: in the month of the
    period's start, the days before it are subtracted from that month's total.
    A day missing from the reports is then counted as used, never left out: a
    warning comes early rather than late.
    """
    if month_bytes is None:
        return None
    today = now.date()
    start = billing_period_start(today, billing_day)
    first = month_start(today)
    if start >= first:
        before = sum(used for day, used in daily.items() if first <= day < start)
        return max(round(month_bytes - before), 0)
    previous = month_start(start)
    if previous_month is None:
        # No total of the previous month: its days since the start are what is known
        tail = sum(used for day, used in daily.items() if start <= day < first)
    else:
        before = sum(used for day, used in daily.items() if previous <= day < start)
        tail = max(previous_month - before, 0.0)
        if today == first and now.time() < time(1) and month_bytes >= previous_month:
            # Just after midnight the console may not have reset its counter
            # yet: it still holds the previous month, which the tail covers
            month_bytes = 0
    return round(month_bytes + tail)


def apply_billing(
    state: NetworkState, reports: LteReports | None, now: datetime, billing_day: int
) -> NetworkState:
    """Return the state with the billing period of every LTE device; ``now`` in the console's zone."""
    if billing_day == 1 or not state.lte:
        return state
    start = billing_period_start(now.date(), billing_day)
    period_start = datetime.combine(start, time(), now.tzinfo)
    # Reports of an earlier day lack the days closed since; unknown until new ones are read
    current = reports if reports is not None and reports.day == now.date() else None
    lte = {
        mac: replace(
            device,
            billing_day=billing_day,
            period_start=period_start,
            period_bytes=period_usage(
                device.usage_bytes,
                now,
                billing_day,
                current.daily.get(mac, {}),
                current.previous_month.get(mac),
            )
            if current is not None
            else None,
        )
        for mac, device in state.lte.items()
    }
    return replace(state, lte=lte)


def apply_forecast(state: NetworkState, forecast: Forecast | None) -> NetworkState:
    """Return the state with the forecast at every LTE device (the plan is one per console)."""
    if forecast is None or not state.lte:
        return state
    lte = {mac: replace(device, forecast=forecast) for mac, device in state.lte.items()}
    return replace(state, lte=lte)


def apply_external(state: NetworkState, external: ExternalUsage | None) -> NetworkState:
    """Return the state with the other entity's usage at the LTE device.

    One value for the plan cannot be split over several LTE devices: with more
    than one, none takes it, and each says why.
    """
    if external is None or not state.lte:
        return state
    if len(state.lte) > 1:
        external = replace(external, used=None, total=None, problem=EXTERNAL_SEVERAL_DEVICES)
    lte = {mac: replace(device, external=external) for mac, device in state.lte.items()}
    return replace(state, lte=lte)


# A step back of an LTE counter up to this share of its value, or up to
# COUNTER_SLACK_BYTES, is a stale reading and held; a larger one is a reset
COUNTER_SLACK_SHARE = 0.01
COUNTER_SLACK_BYTES = 1 << 20


@dataclass(frozen=True, slots=True)
class HeldCounters:
    """The highest LTE counters seen in the current month and billing period."""

    month: date
    usage_bytes: int | None = None
    period_start: datetime | None = None
    period_bytes: int | None = None


def _held(value: int | None, kept: int | None) -> int | None:
    """Return ``value``, or ``kept`` when ``value`` is only a small step back from it."""
    if value is None or kept is None or value >= kept:
        return value
    if kept - value <= max(kept * COUNTER_SLACK_SHARE, COUNTER_SLACK_BYTES):
        return kept
    return value


def hold_lte_counters(
    state: NetworkState, held: dict[str, HeldCounters], now: datetime
) -> tuple[NetworkState, dict[str, HeldCounters]]:
    """Return the state with LTE counters that do not step back, and what to hold next.

    The console sends an LTE device's object several times within a second,
    now and then one with counters a few kilobytes behind the one before
    (seen on a failover). A counter that drops a little within the same
    calendar month or billing period keeps its last value; a large drop is
    the console's reset and is taken. ``now`` is in the console's zone.
    """
    if not state.lte:
        return state, held
    month = month_start(now.date())
    lte: dict[str, LteBackup] = {}
    kept: dict[str, HeldCounters] = {}
    for mac, device in state.lte.items():
        last = held.get(mac)
        last_usage = last.usage_bytes if last and last.month == month else None
        last_period = (
            last.period_bytes
            if last and device.period_start and last.period_start == device.period_start
            else None
        )
        usage = _held(device.usage_bytes, last_usage)
        period = _held(device.period_bytes, last_period)
        lte[mac] = replace(device, usage_bytes=usage, period_bytes=period)
        # An unknown value forgets nothing: the next known one is held against the last
        kept[mac] = HeldCounters(
            month=month,
            usage_bytes=last_usage if usage is None else usage,
            period_start=device.period_start,
            period_bytes=last_period if period is None else period,
        )
    return replace(state, lte=lte), kept


@dataclass(frozen=True, slots=True)
class VpnClient:
    """A remote client: Teleport or VPN."""

    name: str
    type: str
    since: datetime | None
    # Tells two clients of the same name apart: a hash of the console's ID of
    # the client, never shown and never the ID itself
    key: str = ""
    # Bytes since the client connected, as the client sees them: down is what
    # the console sent it (its tx_bytes), up what it received from it (rx_bytes)
    down_bytes: int | None = None
    up_bytes: int | None = None
    network_id: str | None = None  # the local network the client lands in


@dataclass(frozen=True, slots=True)
class KnownRemote:
    """A remote client the console knows, connected now or before."""

    name: str
    type: str
    last_seen: datetime | None
    connected: bool
    key: str = ""
    network_id: str | None = None


@dataclass(frozen=True, slots=True)
class LanNetwork:
    """A local network the gateway routes to the internet (LAN, VLAN, guest network)."""

    id: str  # the network in the console's configuration
    name: str
    # False: the network never reaches the internet ("Internet access" off)
    internet_access: bool
    # Whether the network may use a cellular backup (LTE, 5G); None if the console does not say
    cellular_backup: bool | None
    clients: int | None = None  # local clients in it now; None if the console does not tell


@dataclass(frozen=True, slots=True)
class PinnedRoute:
    """A traffic route with kill switch: all internet traffic of its networks goes to one target.

    If the target is down the traffic is dropped instead of taking another
    uplink.
    """

    target: str  # the target network in the console's configuration: an uplink or a VPN client
    networks: frozenset[str] | None  # the networks it binds; None: all clients


@dataclass(frozen=True, slots=True)
class NetworkState:
    """The gateway and its uplinks at one moment."""

    gateway: Gateway
    uplinks: dict[str, Uplink]  # by key, in failover order
    active: str | None  # key of the uplink that carries the traffic
    last_transition: datetime | None  # last failover to or from the LTE backup
    latency: int | None = None  # ms, on the active uplink
    speedtest: Speedtest | None = None
    lte: dict[str, LteBackup] | None = None  # by MAC; None: not looked for yet
    vpn_clients: tuple[VpnClient, ...] | None = None  # None: the console did not tell
    known_remote: tuple[KnownRemote, ...] | None = None  # None: not read
    networks: dict[str, LanNetwork] | None = None  # by ID; None: not read yet
    routes: tuple[PinnedRoute, ...] | None = None  # None: not known

    @property
    def primary(self) -> str | None:
        """Return the key of the uplink the gateway prefers."""
        return next(iter(self.uplinks), None)

    @property
    def backup_active(self) -> bool | None:
        """Return whether the traffic runs over another uplink than the preferred one."""
        if self.active is None or self.primary is None:
            return None
        return self.active != self.primary

    def uplink_serves(self, network: LanNetwork, uplink: Uplink) -> bool | None:
        """Return whether the network reaches the internet when ``uplink`` carries its traffic.

        A wired uplink carries every network: UniFi Network assigns networks
        only to a cellular backup (``lte_lan_enabled``). A traffic route with
        kill switch binds a network to its target, whatever uplink is active.
        """
        if not network.internet_access:
            return False
        if self.routes is None:
            return None
        if (targets := self._pinned_targets(network)) is not None:
            return uplink.config_id in targets
        if uplink.port is None:
            # No port of the gateway: the cellular backup
            return network.cellular_backup
        return True

    def network_internet(self, network: LanNetwork) -> bool | None:
        """Return whether the network reaches the internet now; None if that is not known."""
        if not network.internet_access:
            return False
        if self.routes is None:
            return None
        if (targets := self._pinned_targets(network)) is not None:
            by_config = {u.config_id: u for u in self.uplinks.values() if u.config_id}
            online = [by_config[t].online if t in by_config else None for t in targets]
            if any(value is True for value in online):
                return True
            return False if all(value is False for value in online) else None
        if self.active is None:
            # Every uplink down is a known answer; an unknown one is not
            down = bool(self.uplinks) and all(u.online is False for u in self.uplinks.values())
            return False if down else None
        return self.uplink_serves(network, self.uplinks[self.active])

    def _pinned_targets(self, network: LanNetwork) -> list[str] | None:
        """Return the targets of the kill-switch routes that bind the network; None if none does."""
        targets = [
            route.target
            for route in self.routes or ()
            if route.networks is None or network.id in route.networks
        ]
        return targets or None


def stale_uplinks(state: NetworkState) -> dict[str, str]:
    """Return the cellular backups the gateway reports offline although they work, with the evidence.

    The console keeps a cellular backup offline after its data limit was
    reached, also once the limit was raised; only a restart of the console
    clears that. Evidence is the gateway routing over the backup, or else its
    device: registered in the mobile network, ready, no SIM problem, and below
    the data limit, which the console counts by calendar month. A device at
    its limit is offline for good reason. Both hold for a moment also when an
    uplink really fails, so the caller wants them to last.

    A wired uplink is left out: its status and the active uplink change a few
    seconds apart in every outage, and its port tells whether it is down.
    """
    found: dict[str, str] = {}
    for key, uplink in state.uplinks.items():
        if uplink.online is not False or uplink.port is not None:
            continue
        if key == state.active:
            found[key] = STALE_CARRIED
        elif any(_device_works(lte) for lte in (state.lte or {}).values()):
            found[key] = STALE_DEVICE
    return found


def _device_works(lte: LteBackup) -> bool:
    """Return whether the LTE device can carry traffic, as far as it tells."""
    if lte.connected is not True or str(lte.state or "").lower() != "ready":
        return False
    if lte.sim_problem is True:
        return False
    if not lte.limit_enabled or not lte.hard_limit:
        return True
    return lte.usage_bytes is not None and lte.usage_bytes < lte.hard_limit


@dataclass(frozen=True, slots=True)
class UplinkEvent:
    """Something that happened between two states."""

    type: str
    attributes: dict[str, Any]


def essentials(state: NetworkState) -> tuple[Any, ...]:
    """Return what a websocket push must change to be worth a state update.

    The websocket sends the gateway about once a second, with latency values
    that differ nearly every time. Those are sampled by polling; a push counts
    only when an uplink (online, address, link speed, duplex), the active
    uplink, the LTE state or a speed test (started or finished) changes.
    """
    speedtest = state.speedtest
    return (
        tuple(
            (u.key, u.online, u.ipv4, u.ipv6, u.link_speed, u.full_duplex)
            for u in state.uplinks.values()
        ),
        state.active,
        state.last_transition,
        tuple(
            (mac, lte.connected, lte.in_use, lte.sim_problem)
            for mac, lte in (state.lte or {}).items()
        ),
        # A speed test that starts or finishes is a change, not jitter
        (speedtest.last_run, speedtest.running) if speedtest else None,
    )


def parse_state(
    raw: dict[str, Any],
    configs: list[dict[str, Any]],
    lte_raws: list[dict[str, Any]] | None = None,
    clients: list[Any] | None = None,
    networks: list[Any] | None = None,
    routes: list[Any] | None = None,
    client_history: list[Any] | None = None,
) -> NetworkState:
    """Build the state from the runtime objects, the configuration and the clients."""
    names: dict[str, str] = {}
    priorities: dict[str, int] = {}
    config_ids: dict[str, str] = {}
    wan_types: dict[str, str] = {}
    for config in configs:
        key = config.get("wan_networkgroup")
        if not isinstance(key, str):
            continue
        names[key] = str(config.get("name") or key)
        priorities[key] = _int(config.get("wan_failover_priority")) or 0
        if config.get("_id"):
            config_ids[key] = str(config["_id"])
        if config.get("wan_type"):
            wan_types[key] = str(config["wan_type"])

    status = _dict(raw.get("last_wan_status"))
    stats = _dict(raw.get("uptime_stats"))
    interfaces = _dict(raw.get("last_wan_interfaces"))

    uplinks = [
        Uplink(
            key=key,
            name=names.get(key, key),
            priority=priorities.get(key, 0),
            online=_online(key, value),
            latency=_int(_dict(stats.get(key)).get("latency_average")),
            availability=_availability(_dict(stats.get(key))),
            ipv4=_ipv4(_dict(interfaces.get(key)).get("ip")),
            ipv6=_public_ipv6(_dict(raw.get(_port_key(key))).get("ipv6")),
            config_id=config_ids.get(key),
            wan_type=wan_types.get(key),
            port=_port_key(key) or None,
            **_link(_dict(raw.get(_port_key(key)))),
        )
        for key, value in status.items()
        if isinstance(key, str)
    ]
    uplinks.sort(key=_failover_order)
    by_key = {u.key: u for u in uplinks}
    active = _active(raw, by_key)
    uplink = _dict(raw.get("uplink"))
    # The monitors' value of the active uplink; the gateway's own latency field
    # measures something else while the traffic runs over LTE
    latency = by_key[active].latency if active else None
    if latency is None:
        latency = _int(uplink.get("latency"))

    return NetworkState(
        gateway=Gateway(
            mac=normalize_mac(raw.get("mac")),
            name=str(raw.get("name") or raw.get("model") or "Gateway"),
            model=str(raw.get("model") or "") or "Gateway",
            version=str(raw["version"]) if raw.get("version") else None,
        ),
        uplinks=by_key,
        active=active,
        last_transition=_timestamp_ms(raw.get("last_lte_failover_transition_timestamp")),
        latency=latency,
        speedtest=_speedtest(uplink, raw, by_key),
        lte={lte.mac: lte for lte in map(parse_lte, lte_raws)} if lte_raws is not None else None,
        vpn_clients=parse_clients(clients) if clients is not None else None,
        networks=parse_networks(networks, clients) if networks is not None else None,
        routes=parse_routes(routes) if routes is not None else None,
        known_remote=parse_known_remote(client_history, clients)
        if client_history is not None
        else None,
    )


# Purposes of the networks the gateway routes to the internet; a VLAN-only
# network has no gateway interface, uplinks and VPNs are no local networks
ROUTED_PURPOSES = frozenset({"corporate", "guest"})

# The traffic route that covers all internet traffic of its targets
ROUTE_ALL_INTERNET = "INTERNET"


def parse_networks(raws: list[Any], clients: list[Any] | None) -> dict[str, LanNetwork]:
    """Return the enabled local networks, with the number of local clients in each.

    The configuration of other networks holds secrets (PPPoE passwords, VPN
    keys); only named fields of the local ones are taken over.
    """
    counts: dict[str, int] | None = None
    if clients is not None:
        local = [
            c
            for c in clients
            if isinstance(c, dict) and str(c.get("type") or "").upper() in LOCAL_CLIENT_TYPES
        ]
        # A console whose clients name no network cannot be counted
        if not local or any(c.get("network_id") for c in local):
            counts = {}
            for client in local:
                if ident := client.get("network_id"):
                    counts[str(ident)] = counts.get(str(ident), 0) + 1
    found: dict[str, LanNetwork] = {}
    for raw in raws:
        if not isinstance(raw, dict) or raw.get("purpose") not in ROUTED_PURPOSES:
            continue
        if raw.get("enabled") is False or not raw.get("_id"):
            continue
        ident = str(raw["_id"])
        backup = raw.get("lte_lan_enabled")
        found[ident] = LanNetwork(
            id=ident,
            name=str(raw.get("name") or ident),
            internet_access=raw.get("internet_access_enabled") is not False,
            cellular_backup=backup if isinstance(backup, bool) else None,
            clients=counts.get(ident, 0) if counts is not None else None,
        )
    return dict(sorted(found.items(), key=lambda item: item[1].name.lower()))


def parse_routes(raws: list[Any]) -> tuple[PinnedRoute, ...]:
    """Return the enabled traffic routes with kill switch that take all internet traffic.

    Routes for single clients, domains, addresses or regions leave the rest of
    a network's traffic alone and do not decide whether it reaches the internet.
    """
    pinned = []
    for raw in raws:
        if not isinstance(raw, dict) or raw.get("enabled") is not True:
            continue
        if raw.get("kill_switch_enabled") is not True:
            continue
        if str(raw.get("matching_target") or "").upper() != ROUTE_ALL_INTERNET:
            continue
        target = raw.get("network_id")
        devices = raw.get("target_devices")
        if not target or not isinstance(devices, list):
            continue
        kinds = [d for d in devices if isinstance(d, dict)]
        if any(str(d.get("type") or "").upper() == "ALL_CLIENTS" for d in kinds):
            networks: frozenset[str] | None = None
        else:
            networks = frozenset(
                str(d["network_id"])
                for d in kinds
                if str(d.get("type") or "").upper() == "NETWORK" and d.get("network_id")
            )
            if not networks:
                continue
        pinned.append(PinnedRoute(target=str(target), networks=networks))
    return tuple(pinned)


def parse_lte(raw: dict[str, Any]) -> LteBackup:
    """Build the LTE backup from its runtime object.

    ``rx_bytes`` and ``tx_bytes`` of an LTE device are its traffic in the
    current calendar month (checked against the console's monthly report).
    """
    rx, tx = _int(raw.get("rx_bytes")), _int(raw.get("tx_bytes"))
    in_use = raw.get("lte_failover")
    return LteBackup(
        mac=normalize_mac(raw.get("mac")),
        name=str(raw.get("name") or raw.get("model") or "LTE backup"),
        model=str(raw.get("model") or "") or "LTE backup",
        version=str(raw["version"]) if raw.get("version") else None,
        connected=_yes_no(raw.get("lte_connected")),
        in_use=in_use if isinstance(in_use, bool) else None,
        usage_bytes=rx + tx if rx is not None and tx is not None else None,
        soft_limit=_int(raw.get("lte_soft_limit")),
        hard_limit=_int(raw.get("lte_hard_limit")),
        limit_enabled=raw.get("lte_data_limit_enabled") is True,
        rssi=_int(raw.get("lte_rssi")),
        rsrp=_int(raw.get("lte_rsrp")),
        state=str(raw["lte_state"]) if raw.get("lte_state") else None,
        sim_pin_required=_yes_no(raw.get("lte_is_sim_pin_required")),
        sim_pin_verified=_yes_no(raw.get("lte_is_sim_pin_verified")),
        sim_pin_tries_left=_int(raw.get("lte_sim_pin_tries_left")),
    )


def parse_clients(clients: list[Any]) -> tuple[VpnClient, ...]:
    """Return the remote clients (Teleport, VPN) among the active clients."""
    remote = []
    for client in clients:
        if not isinstance(client, dict):
            continue
        kind = str(client.get("type") or "").upper()
        if not kind or kind in LOCAL_CLIENT_TYPES:
            continue
        # The console's history lists remote clients with status "offline"
        if str(client.get("status") or "").lower() == "offline":
            continue
        name = str(
            client.get("display_name") or client.get("name") or client.get("hostname") or kind
        )
        ident = client.get("id") or client.get("_id") or client.get("mac")
        network = client.get("network_id")
        remote.append(
            VpnClient(
                name=name,
                type=kind,
                since=_timestamp_s(client.get("assoc_time")),
                key=client_key(kind, str(ident) if ident else None, name),
                down_bytes=_bytes(client.get("tx_bytes")),
                up_bytes=_bytes(client.get("rx_bytes")),
                network_id=str(network) if network else None,
            )
        )
    return tuple(sorted(remote, key=lambda c: (c.type, c.name)))


def parse_known_remote(history: list[Any], clients: list[Any] | None) -> tuple[KnownRemote, ...]:
    """Return the remote clients the console knows, the connected ones from the active clients.

    The console's client history lists every client it saw, a remote one
    with its type, name and when it was last seen; a client connected now is
    taken from the active clients, which are newer. Newest first.
    """
    found: dict[str, KnownRemote] = {}
    for source, connected in ((history, False), (clients or [], True)):
        for client in source:
            if not isinstance(client, dict):
                continue
            kind = str(client.get("type") or "").upper()
            if not kind or kind in LOCAL_CLIENT_TYPES:
                continue
            status = str(client.get("status") or "").lower()
            if connected and status == "offline":
                # The active list repeats remote clients of its history as offline
                continue
            # The active clients decide; without them the history's status does
            online = connected or (clients is None and status == "online")
            name = str(
                client.get("display_name") or client.get("name") or client.get("hostname") or kind
            )
            ident = client.get("id") or client.get("_id") or client.get("mac")
            key = client_key(kind, str(ident) if ident else None, name)
            network = client.get("network_id")
            found[key] = KnownRemote(
                name=name,
                type=kind,
                last_seen=_timestamp_s(client.get("last_seen")),
                connected=online,
                key=key,
                network_id=str(network) if network else None,
            )
    return tuple(
        sorted(
            found.values(),
            key=lambda c: (
                not c.connected,
                -(c.last_seen.timestamp() if c.last_seen else 0),
                c.name,
            ),
        )
    )


def client_key(kind: str, ident: str | None, name: str) -> str:
    """Return the key of a remote client: from its ID if the console gives one, else its name."""
    source = f"id|{ident}" if ident else f"name|{name}"
    return hashlib.sha256(f"{kind}|{source}".encode()).hexdigest()[:16]


# Key of the last known active uplink in the dict ``detect_active_events`` keeps
ACTIVE = "active"


def detect_active_events(known: dict[str, str], state: NetworkState) -> list[UplinkEvent]:
    """Return a failover or return against the last known active uplink, and remember it.

    Comparing against the last known uplink instead of the previous state
    catches a switch that passes through a state with an unknown active uplink.
    """
    active = state.active
    if active is None:
        return []
    previous = known.get(ACTIVE)
    known[ACTIVE] = active
    if previous is None or previous == active:
        return []
    return [
        UplinkEvent(
            EVENT_RESTORED if active == state.primary else EVENT_FAILOVER,
            {
                "from_uplink": previous,
                "from_uplink_name": _name(state, previous),
                "to_uplink": active,
                "to_uplink_name": _name(state, active),
            },
        )
    ]


def brief_failover_candidate(
    previous: NetworkState, state: NetworkState, switch_seen_at: datetime | None
) -> datetime | None:
    """Return a transition timestamp that grew while the active uplink stayed the preferred one.

    That is the trace of a failover and return the integration did not see,
    for example while it was not connected. It is only a candidate: the
    gateway may report the timestamp a push before the switch itself, so the
    caller waits ``SWITCH_TOLERANCE`` for a failover to follow before it
    reports a brief failover. A timestamp within the tolerance after the last
    seen switch belongs to that switch.
    """
    if previous.last_transition is None or state.last_transition is None:
        return None
    if state.last_transition <= previous.last_transition:
        return None
    if not (previous.active == state.active == state.primary):
        return None
    if switch_seen_at is not None and state.last_transition <= switch_seen_at + SWITCH_TOLERANCE:
        return None
    return state.last_transition


def detect_online_events(known: dict[str, bool], state: NetworkState) -> list[UplinkEvent]:
    """Return the uplinks that went down or up against their last known status, and remember it.

    ``known`` maps the uplink key to the last status that was not unknown, so
    a change through an unknown status in between still fires.
    """
    events: list[UplinkEvent] = []
    for key, uplink in state.uplinks.items():
        if uplink.online is None:
            continue
        previous = known.get(key)
        if previous is not None and previous != uplink.online:
            events.append(
                UplinkEvent(
                    EVENT_UPLINK_UP if uplink.online else EVENT_UPLINK_DOWN,
                    {"uplink": key, "uplink_name": uplink.name},
                )
            )
        known[key] = uplink.online
    return events


def detect_address_events(
    known: dict[tuple[str, str], str], state: NetworkState
) -> list[UplinkEvent]:
    """Return the address changes against the last known addresses, and remember the new ones.

    ``known`` maps (uplink key, family) to the last address that was seen.
    Comparing against it instead of the previous state catches a change that
    passes through a state without an address, as after a PPPoE reconnect.
    """
    events: list[UplinkEvent] = []
    for key, uplink in state.uplinks.items():
        for family, current in (("ipv4", uplink.ipv4), ("ipv6", uplink.ipv6)):
            if current is None:
                continue
            previous = known.get((key, family))
            if previous is not None and previous != current:
                events.append(
                    UplinkEvent(
                        EVENT_PUBLIC_IP_CHANGED,
                        {
                            "uplink": key,
                            "uplink_name": uplink.name,
                            "family": family,
                            "address": current,
                            "previous": previous,
                        },
                    )
                )
            known[(key, family)] = current
    return events


def _active(raw: dict[str, Any], uplinks: dict[str, Uplink]) -> str | None:
    """Return the uplink that carries the traffic.

    The gateway names it in ``uplink.comment``. If that is missing or unknown,
    the traffic runs over the first uplink in failover order that is online;
    an uplink with unknown status before it leaves the answer unknown.
    """
    comment = _dict(raw.get("uplink")).get("comment")
    if isinstance(comment, str) and comment in uplinks:
        return comment
    for uplink in uplinks.values():
        if uplink.online is None:
            return None
        if uplink.online:
            return uplink.key
    return None


def _availability(stats: dict[str, Any]) -> float | None:
    """Return the uplink's availability.

    While an uplink is down the gateway drops the summary values and keeps
    only its monitors, each with availability 0; their average is used then.
    """
    if (value := _float(stats.get("availability"))) is not None:
        return value
    entries = stats.get("monitors")
    monitors = [
        v
        for m in (entries if isinstance(entries, list) else [])
        if isinstance(m, dict) and (v := _float(m.get("availability"))) is not None
    ]
    return sum(monitors) / len(monitors) if monitors else None


def _speedtest(
    uplink: dict[str, Any], raw: dict[str, Any], uplinks: dict[str, Uplink]
) -> Speedtest | None:
    """Return the last speed test from the gateway's status block and its uplink object.

    ``speedtest-status`` describes the running test and, once finished, its
    result; the ``uplink`` object follows about half a minute later (seen
    live). A finished status block that is at least as new as the uplink
    object is therefore taken first, so the values and the interface they
    came over belong together.
    """
    if not any(k in uplink for k in ("xput_down", "xput_up", "speedtest_lastrun")):
        return None
    status = uplink.get("speedtest_status")
    progress = _dict(raw.get("speedtest-status"))
    summary = _int(progress.get("status_summary"))
    last_run = _timestamp_s(uplink.get("speedtest_lastrun"))
    reported = _timestamp_s(progress.get("rundate"))
    if (
        summary == SPEEDTEST_FINISHED
        and reported is not None
        and (last_run is None or reported >= last_run)
    ):
        download = _float(progress.get("xput_download"))
        upload = _float(progress.get("xput_upload"))
        ping = _int(progress.get("latency"))
        last_run = reported
    else:
        download = _float(uplink.get("xput_down"))
        upload = _float(uplink.get("xput_up"))
        ping = _int(uplink.get("speedtest_ping"))
    return Speedtest(
        download=download,
        upload=upload,
        ping=ping,
        last_run=last_run,
        status=str(status) if status else None,
        uplink=_speedtest_uplink(progress, raw, uplinks),
        running=summary == SPEEDTEST_RUNNING if summary is not None else None,
    )


def _speedtest_uplink(
    progress: dict[str, Any], raw: dict[str, Any], uplinks: dict[str, Uplink]
) -> str | None:
    """Return the key of the uplink the speed test ran over; None if the gateway does not say.

    The status block names the interface (``interface_name``, or
    ``source_interface`` as ``if!<name>``), but only for a while after the
    test. A WAN port's ``ifname`` maps it to that port's uplink; any other
    interface (the LTE backup routes over a tunnel) is the uplink without a
    port.
    """
    interface = progress.get("interface_name")
    if not interface:
        interface = str(progress.get("source_interface") or "").removeprefix("if!")
    if not interface:
        return None
    for uplink in uplinks.values():
        if uplink.port and _dict(raw.get(uplink.port)).get("ifname") == interface:
            return uplink.key
    return next((u.key for u in uplinks.values() if not u.port), None)


def _link(port: dict[str, Any]) -> dict[str, Any]:
    """Return what the port negotiated: speed in Mbit/s and duplex, nothing while it is down."""
    speed = _int(port.get("speed"))
    if port.get("up") is False or not speed or speed <= 0:
        return {"link_speed": None, "full_duplex": None}
    duplex = port.get("full_duplex")
    return {"link_speed": speed, "full_duplex": duplex if isinstance(duplex, bool) else None}


def _port_key(key: str) -> str:
    """Return the gateway's port object of a network group: WAN -> wan1, WAN2 -> wan2."""
    match = _WAN_GROUP.match(key)
    return f"wan{match.group(1) or 1}" if match else ""


def _failover_order(uplink: Uplink) -> tuple[bool, int, str]:
    # Priorities 1, 2, … first; 0 and less (the LTE backup has -1) last
    return (uplink.priority <= 0, max(uplink.priority, 0), uplink.key)


def _online(key: str, value: Any) -> bool | None:
    text = str(value).lower()
    if text in ONLINE:
        return True
    if text in OFFLINE:
        return False
    _LOGGER.debug("Unknown status %r of uplink %s", value, key)
    return None


def _yes_no(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    text = str(value).lower()
    if text in ("yes", "true"):
        return True
    if text in ("no", "false"):
        return False
    return None


def _ipv4(value: Any) -> str | None:
    """Return the port's IPv4 address.

    Private addresses count: behind another router the uplink's address is
    private, and a change of it is still a change of the uplink.
    """
    try:
        address = ipaddress.ip_address(str(value))
    except ValueError:
        return None
    if address.version != 4 or _is_no_address(address):
        return None
    return str(address)


def _public_ipv6(values: Any) -> str | None:
    """Return the first IPv6 address of the list that is not local to the link."""
    for value in values if isinstance(values, list) else []:
        try:
            address = ipaddress.ip_address(str(value))
        except ValueError:
            continue
        if address.version == 6 and not (address.is_link_local or _is_no_address(address)):
            return str(address)
    return None


def _is_no_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return address.is_unspecified or address.is_loopback or address.is_multicast


def _name(state: NetworkState, key: str) -> str:
    uplink = state.uplinks.get(key)
    return uplink.name if uplink else key


def _timestamp_ms(value: Any) -> datetime | None:
    millis = _int(value)
    return _timestamp(millis / 1000) if millis and millis > 0 else None


def _timestamp_s(value: Any) -> datetime | None:
    seconds = _int(value)
    return _timestamp(seconds) if seconds and seconds > 0 else None


def _iso(value: Any) -> datetime | None:
    """Return the datetime of an ISO string the entry stored; None if it is not one."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _timestamp(seconds: float) -> datetime | None:
    try:
        return datetime.fromtimestamp(seconds, UTC)
    except OverflowError, OSError, ValueError:
        # Far outside what a clock can mean
        return None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _bytes(value: Any) -> int | None:
    """Return a byte counter; a negative one is no count."""
    count = _int(value)
    return count if count is not None and count >= 0 else None


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except TypeError, ValueError, OverflowError:
        # Infinity passes json.loads and overflows int()
        return None


def _float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except TypeError, ValueError, OverflowError:
        return None
    return result if math.isfinite(result) else None
