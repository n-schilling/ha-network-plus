"""What the integration reads from UniFi Protect: the alarm's devices and the air quality sensors.

Home Assistant's UniFi Protect integration knows of a SuperLink gateway only
whether it is connected, and of a glass-break sensor neither the glass break
nor when it was. The console's own interface reads both from Protect's
``linkstations`` and ``sensors``. Only named fields are taken over: a
gateway's object holds the IMEI and the SIM card numbers of its modem, and
they never leave this module.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from .air import AirSensor, parse_air_sensors
from .model import _dict, _int, _timestamp_ms, _yes_no
from .protect_device import ProtectDevice, device_fields

# The entry of ``featureFlags.alarmTypes`` that makes a sensor a glass-break sensor
ALARM_GLASS_BREAK = "glassBreak"

# Protect keeps only the time of the last glass break, no state that ends
GLASS_BREAK_HOLD = timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class AlarmGateway(ProtectDevice):
    """A gateway of the alarm's sensors with its own battery and cellular modem."""

    has_battery: bool
    has_lte: bool
    battery: int | None  # percent
    charging: bool | None
    power_source: str | None  # as Protect names it, for example "poe" or "battery"
    signal: int | None  # percent
    rsrp: int | None  # dBm
    lte_internet: bool | None  # the internet check over the modem


@dataclass(frozen=True, slots=True)
class GlassBreakSensor(ProtectDevice):
    """A glass-break sensor of the alarm."""

    enabled: bool  # the detection is switched on in Protect
    last_break: datetime | None  # by the console's clock
    # When Home Assistant learned of ``last_break``, by its own clock; None: before its time
    noticed_at: datetime | None = None

    def detected(self, now: datetime) -> bool | None:
        """Return whether a glass break came in a moment ago; None while the detection is off."""
        if not self.enabled:
            return None
        return self.noticed_at is not None and now - self.noticed_at < GLASS_BREAK_HOLD


@dataclass(frozen=True, slots=True)
class ProtectState:
    """Protect's devices at one moment, each by MAC."""

    gateways: dict[str, AlarmGateway]
    glass_break: dict[str, GlassBreakSensor]
    air: dict[str, AirSensor]

    @property
    def devices(self) -> dict[str, ProtectDevice]:
        """Return all devices."""
        return {**self.gateways, **self.glass_break, **self.air}


def parse_protect(
    linkstations: list[dict[str, Any]], sensors: list[dict[str, Any]]
) -> ProtectState:
    """Build the state from Protect's gateways and sensors.

    Only gateways with a battery or a modem, sensors that report glass breaks
    and UP-AirQuality sensors count; everything else is in Home Assistant's
    own integration.
    """
    gateways = [_gateway(raw) for raw in linkstations if raw.get("mac")]
    glass_break = [
        _glass_break(raw) for raw in sensors if raw.get("mac") and _reports_glass_break(raw)
    ]
    return ProtectState(
        gateways={g.mac: g for g in gateways if g.has_battery or g.has_lte},
        glass_break={s.mac: s for s in glass_break},
        air=parse_air_sensors(sensors),
    )


def notice_breaks(
    state: ProtectState, known: Mapping[str, GlassBreakSensor], now: datetime
) -> ProtectState:
    """Return ``state`` with the time each glass break was first seen, given the sensors before.

    A time that changed is a new glass break, however old it is: it may have
    come while Protect could not be read, and the console's clock may differ.
    Only for a sensor not seen before does its age by the clock decide, so a
    glass break from right before a restart still counts and an old one does not.
    """
    return replace(
        state,
        glass_break={
            mac: replace(sensor, noticed_at=_noticed_at(sensor, known.get(mac), now))
            for mac, sensor in state.glass_break.items()
        },
    )


def _noticed_at(
    sensor: GlassBreakSensor, before: GlassBreakSensor | None, now: datetime
) -> datetime | None:
    if sensor.last_break is None:
        return None
    if before is None:
        recent = abs(now - sensor.last_break) < GLASS_BREAK_HOLD
        return min(sensor.last_break, now) if recent else None
    return before.noticed_at if sensor.last_break == before.last_break else now


def _reports_glass_break(raw: dict[str, Any]) -> bool:
    kinds = _dict(raw.get("featureFlags")).get("alarmTypes")
    return isinstance(kinds, list) and ALARM_GLASS_BREAK in kinds


def _gateway(raw: dict[str, Any]) -> AlarmGateway:
    features = _dict(raw.get("featureFlags"))
    power = _dict(raw.get("power"))
    battery = _dict(power.get("battery"))
    source = _dict(power.get("powerSource")).get("activeSource")
    cellular = _dict(raw.get("cellular"))
    checks = _dict(_dict(_dict(raw.get("failover")).get("backup")).get("checks"))
    charging = battery.get("charging")
    return AlarmGateway(
        **device_fields(raw, "SuperLink gateway"),
        has_battery=features.get("hasBattery") is True,
        has_lte=features.get("hasLte") is True,
        battery=_percent(battery.get("percentage")),
        charging=charging == "charging" if isinstance(charging, str) else None,
        power_source=source if isinstance(source, str) else None,
        signal=_percent(cellular.get("signalPercent")),
        rsrp=_dbm(cellular.get("signalRsrp")),
        lte_internet=_yes_no(checks.get("hasInternet")),
    )


def _glass_break(raw: dict[str, Any]) -> GlassBreakSensor:
    return GlassBreakSensor(
        **device_fields(raw, "Glass-break sensor"),
        enabled=_dict(raw.get("glassBreakSettings")).get("isEnabled") is not False,
        last_break=_timestamp_ms(raw.get("glassBreakTriggeredAt")),
    )


def _percent(value: Any) -> int | None:
    number = _int(value)
    return number if number is not None and 0 <= number <= 100 else None


def _dbm(value: Any) -> int | None:
    """Return a signal power; it is always negative, 0 stands for no signal."""
    number = _int(value)
    return number if number is not None and number < 0 else None
