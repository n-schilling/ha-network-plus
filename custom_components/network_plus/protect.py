"""What the integration reads from UniFi Protect: the alarm's devices and the air quality sensors.

Home Assistant's UniFi Protect integration knows of a SuperLink gateway only
whether it is connected, and of a glass-break sensor neither the glass break
nor when it was. The console's own interface reads both from Protect's
``linkstations`` and ``sensors``. Only named fields are taken over: a
gateway's object holds the IMEI and the SIM card numbers of its modem, and
they never leave this module.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.helpers.device_registry import format_mac
from homeassistant.util import dt as dt_util

from .air import AirSensor, _bool, _text, is_air_sensor, parse_air_sensors
from .api import NetworkError
from .const import GLASS_BREAKS_KEPT
from .model import _dict, _int, _timestamp_ms
from .protect_device import ProtectDevice, device_fields

# The entry of ``featureFlags.alarmTypes`` that makes a sensor a glass-break sensor
ALARM_GLASS_BREAK = "glassBreak"

# How a door or window sensor is mounted, by the value of ``mountType``
CONTACT_MOUNTS = frozenset({"door", "window", "garage"})
MOUNT_LEAK = "leak"

# Two times this close are one glass break: the sensor's and the event log's may differ
SAME_BREAK = timedelta(seconds=5)

# The power source of a gateway without mains power; Protect does not test it then
POWER_BATTERY = "battery"


@dataclass(frozen=True, slots=True)
class AlarmGateway(ProtectDevice):
    """A gateway of the alarm's sensors with its own battery and cellular modem."""

    ident: str | None  # Protect's own ID, for the test
    has_battery: bool
    has_lte: bool
    battery: int | None  # percent
    charging: bool | None  # False once it is full
    power_source: str | None  # as Protect names it, for example "poe" or "battery"
    signal: int | None  # percent
    rsrp: int | None  # dBm


@dataclass(frozen=True, slots=True)
class GatewayTest:
    """The result of a gateway's test of its battery and modem, started from Home Assistant.

    The reasons are Protect's own words; it documents none of them.
    """

    at: datetime
    passed: bool
    battery_reason: str | None
    lte_reason: str | None
    lte_state: str | None

    def as_dict(self) -> dict[str, Any]:
        """Return the test for the config entry and the page."""
        return {**asdict(self), "at": self.at.isoformat()}

    @classmethod
    def from_dict(cls, data: Any) -> GatewayTest | None:
        """Return the test kept in the config entry; None if it is none."""
        kept = _dict(data)
        at = dt_util.parse_datetime(str(kept.get("at")))
        passed = kept.get("passed")
        if at is None or not isinstance(passed, bool):
            return None
        return cls(
            at=at,
            passed=passed,
            battery_reason=_text(kept.get("battery_reason")),
            lte_reason=_text(kept.get("lte_reason")),
            lte_state=_text(kept.get("lte_state")),
        )


@dataclass(frozen=True, slots=True)
class GlassBreakSensor(ProtectDevice):
    """A glass-break sensor of the alarm."""

    ident: str | None  # Protect's own ID, to acknowledge a glass break
    enabled: bool  # the detection is switched on in Protect
    last_break: datetime | None  # by the console's clock
    # When Home Assistant learned of ``last_break``, by its own clock; None: before its time
    noticed_at: datetime | None = None

    def detected(self, now: datetime, hold: timedelta) -> bool | None:
        """Return whether a glass break came in less than ``hold`` ago; None while the detection is off."""
        if not self.enabled:
            return None
        return self.noticed_at is not None and now - self.noticed_at < hold


@dataclass(frozen=True, slots=True)
class ListedSensor(ProtectDevice):
    """Any sensor of Protect, as the page lists it.

    Most of them have their entities in Home Assistant's own integration, so
    they get no device here. A field the sensor does not report is None.
    """

    ident: str
    kind: str  # "glass_break", "air", "contact", "leak" or "other"
    mount: str | None  # as Protect names it, for example "door"
    battery: int | None  # percent
    battery_low: bool | None
    opened: bool | None
    opened_at: datetime | None  # when it was last opened or closed
    motion: bool | None
    motion_at: datetime | None
    leak_at: datetime | None  # None once it is dry
    tampered_at: datetime | None  # until it is cleared in Protect
    alarm_at: datetime | None


@dataclass(frozen=True, slots=True)
class ProtectState:
    """Protect's devices at one moment, each by MAC."""

    gateways: dict[str, AlarmGateway]
    glass_break: dict[str, GlassBreakSensor]
    air: dict[str, AirSensor]
    listed: dict[str, ListedSensor]  # every sensor, those above included

    @property
    def devices(self) -> dict[str, ProtectDevice]:
        """Return the devices that have entities here."""
        return {**self.gateways, **self.glass_break, **self.air}


def parse_protect(
    linkstations: list[dict[str, Any]], sensors: list[dict[str, Any]]
) -> ProtectState:
    """Build the state from Protect's gateways and sensors.

    Only gateways with a battery or a modem, sensors that report glass breaks
    and UP-AirQuality sensors get entities; everything else is in Home
    Assistant's own integration and only listed on the page.
    """
    gateways = [_gateway(raw) for raw in linkstations if raw.get("mac")]
    glass_break = [
        _glass_break(raw) for raw in sensors if raw.get("mac") and reports_glass_break(raw)
    ]
    air = parse_air_sensors(sensors)
    listed = [_listed(raw) for raw in sensors if raw.get("mac") and raw.get("id")]
    return ProtectState(
        gateways={g.mac: g for g in gateways if g.has_battery or g.has_lte},
        glass_break={s.mac: s for s in glass_break},
        air=air,
        # An air quality sensor by the name its device has here
        listed={s.mac: replace(s, name=air[s.mac].name) if s.mac in air else s for s in listed},
    )


def parse_gateway_test(answer: Any, at: datetime) -> GatewayTest:
    """Return the result of a gateway's test; an answer that names none is an error."""
    body = _dict(answer)
    passed = body.get("passed")
    if not isinstance(passed, bool):
        raise NetworkError("backup-test: unexpected answer")
    lte = _dict(body.get("lte"))
    return GatewayTest(
        at=at,
        passed=passed,
        battery_reason=_text(_dict(body.get("battery")).get("reason")),
        lte_reason=_text(lte.get("reason")),
        lte_state=_text(lte.get("networkState")),
    )


def logged_breaks(
    events: list[dict[str, Any]], sensors: list[dict[str, Any]]
) -> dict[str, list[datetime]]:
    """Return the glass breaks in Protect's event log by the MAC of their sensor."""
    macs = {
        raw["id"]: format_mac(raw["mac"]) for raw in sensors if raw.get("id") and raw.get("mac")
    }
    breaks: dict[str, list[datetime]] = {}
    for event in events:
        metadata = _dict(event.get("metadata"))
        mac = macs.get(_dict(metadata.get("sensorId")).get("text"))
        kind = _dict(metadata.get("alarmType")).get("text")
        at = _timestamp_ms(event.get("start"))
        if mac and at and kind == ALARM_GLASS_BREAK:
            breaks.setdefault(mac, []).append(at)
    return breaks


def join_breaks(kept: Iterable[datetime], more: Iterable[datetime]) -> list[datetime]:
    """Return both lists as one, oldest first; the same glass break may differ by a moment."""
    joined: list[datetime] = []
    for at in sorted([*kept, *more]):
        if not joined or at - joined[-1] > SAME_BREAK:
            joined.append(at)
    return joined[-GLASS_BREAKS_KEPT:]


def notice_breaks(
    state: ProtectState,
    known: Mapping[str, GlassBreakSensor],
    kept: Mapping[str, datetime],
    now: datetime,
    hold: timedelta,
) -> ProtectState:
    """Return ``state`` with the time each glass break was first seen, given the sensors before.

    Protect drops the time of a glass break that is acknowledged there;
    ``kept`` has the last one of each sensor, which then stays.

    A time that changed is a new glass break, however old it is: it may have
    come while Protect could not be read, and the console's clock may differ.
    Only for a sensor not seen before does its age by the clock decide, so a
    glass break from right before a restart still counts and an old one does not.
    """
    return replace(
        state,
        glass_break={
            mac: replace(sensor, noticed_at=_noticed_at(sensor, known.get(mac), now, hold))
            for mac, reported in state.glass_break.items()
            for sensor in [replace(reported, last_break=reported.last_break or kept.get(mac))]
        },
    )


def _noticed_at(
    sensor: GlassBreakSensor, before: GlassBreakSensor | None, now: datetime, hold: timedelta
) -> datetime | None:
    if sensor.last_break is None:
        return None
    if before is None:
        recent = abs(now - sensor.last_break) < hold
        return min(sensor.last_break, now) if recent else None
    if before.last_break is None or abs(sensor.last_break - before.last_break) > SAME_BREAK:
        return now
    return before.noticed_at


def reports_glass_break(raw: dict[str, Any]) -> bool:
    kinds = _dict(raw.get("featureFlags")).get("alarmTypes")
    return isinstance(kinds, list) and ALARM_GLASS_BREAK in kinds


def _gateway(raw: dict[str, Any]) -> AlarmGateway:
    features = _dict(raw.get("featureFlags"))
    power = _dict(raw.get("power"))
    battery = _dict(power.get("battery"))
    source = _dict(power.get("powerSource")).get("activeSource")
    cellular = _dict(raw.get("cellular"))
    charging = battery.get("charging")
    return AlarmGateway(
        **device_fields(raw, "SuperLink gateway"),
        ident=_text(raw.get("id")),
        has_battery=features.get("hasBattery") is True,
        has_lte=features.get("hasLte") is True,
        battery=_percent(battery.get("percentage")),
        # Protect goes on to say "charging" once the battery is full
        charging=charging == "charging" and battery.get("state") != "full"
        if isinstance(charging, str)
        else None,
        power_source=source if isinstance(source, str) else None,
        signal=_percent(cellular.get("signalPercent")),
        rsrp=_dbm(cellular.get("signalRsrp")),
    )


def _glass_break(raw: dict[str, Any]) -> GlassBreakSensor:
    return GlassBreakSensor(
        **device_fields(raw, "Glass-break sensor"),
        ident=_text(raw.get("id")),
        enabled=_dict(raw.get("glassBreakSettings")).get("isEnabled") is not False,
        last_break=_timestamp_ms(raw.get("glassBreakTriggeredAt")),
    )


def _listed(raw: dict[str, Any]) -> ListedSensor:
    mount = _text(raw.get("mountType"))
    if reports_glass_break(raw):
        kind = "glass_break"
    elif is_air_sensor(raw):
        kind = "air"
    elif mount in CONTACT_MOUNTS:
        kind = "contact"
    else:
        kind = "leak" if mount == MOUNT_LEAK else "other"
    fields = device_fields(raw, "Sensor")
    if "isConnected" in raw:
        fields["online"] = bool(raw["isConnected"])
    battery = _dict(raw.get("batteryStatus"))
    return ListedSensor(
        **fields,
        ident=str(raw["id"]),
        kind=kind,
        mount=mount,
        battery=_percent(battery.get("percentage")),
        battery_low=_bool(battery.get("isLow")),
        opened=_bool(raw.get("isOpened")),
        opened_at=_timestamp_ms(raw.get("openStatusChangedAt")),
        motion=_bool(raw.get("isMotionDetected")),
        motion_at=_timestamp_ms(raw.get("motionDetectedAt")),
        leak_at=_timestamp_ms(raw.get("leakDetectedAt")),
        tampered_at=_timestamp_ms(raw.get("tamperingDetectedAt")),
        alarm_at=_timestamp_ms(raw.get("alarmTriggeredAt")),
    )


def _percent(value: Any) -> int | None:
    number = _int(value)
    return number if number is not None and 0 <= number <= 100 else None


def _dbm(value: Any) -> int | None:
    """Return a signal power; it is always negative, 0 stands for no signal."""
    number = _int(value)
    return number if number is not None and number < 0 else None
