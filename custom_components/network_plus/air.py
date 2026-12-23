"""The UP-AirQuality sensors of UniFi Protect: their readings, safe zones and settings.

Protect keeps the readings under ``airQuality`` and the settings under
``airQualitySettings`` and ``ledSettings``. A reading, a safe zone or a
control exists only when the sensor reports it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
import math
from typing import Any, Final

from .model import _dict
from .protect_device import ProtectDevice, device_fields

SENSOR_TYPE: Final = "UP-AirQuality"

# The readings Protect names under ``airQuality``, with the range the sensor
# measures (Ubiquiti's data sheet), which bounds the threshold controls. The
# data sheet has none for TVOC: it is kept wide, Protect checks what it gets.
RANGES: Final[dict[str, tuple[int, int]]] = {
    "aqi": (0, 500),
    "co2": (0, 40000),
    "pm1p0": (0, 1000),
    "pm2p5": (0, 1000),
    "pm4p0": (0, 1000),
    "pm10p0": (0, 1000),
    "tvoc": (0, 60000),
    "voc": (1, 500),
    "nox": (1, 500),
    "vape": (0, 100),
    "temperature": (0, 40),
    "humidity": (0, 90),
}

# The two ends of a safe zone, by Protect's field
BOUNDS: Final = {"low": "lowThreshold", "high": "highThreshold"}

# What the LED ring shows, by the value of ``ringLedMetric``
LED_METRICS: Final = {"air_quality": 1, "co2": 0}

# Protect rates the vape index "safe" until it detects vaping
VAPE_SAFE: Final = "safe"
STATUS_UNKNOWN: Final = "unknown"


@dataclass(frozen=True, slots=True)
class Reading:
    """One reading; without a value while its events are switched off in Protect."""

    value: float | None
    status: str | None  # Protect's rating, for example "good"


@dataclass(frozen=True, slots=True)
class SafeZone:
    """The limits of a reading; an end that is not set is None."""

    low: float | None
    high: float | None

    @property
    def is_set(self) -> bool:
        """Return whether Protect has a safe zone for the reading."""
        return self.low is not None or self.high is not None

    def outside(self, value: float) -> bool:
        """Return whether ``value`` is below or above the zone."""
        return (self.low is not None and value < self.low) or (
            self.high is not None and value > self.high
        )


@dataclass(frozen=True, slots=True)
class AirSensor(ProtectDevice):
    """An UP-AirQuality sensor. A setting the sensor does not report is None."""

    ident: str  # Protect's own ID, for writes and updates
    update_available: bool
    readings: Mapping[str, Reading]
    zones: Mapping[str, SafeZone]  # every reading that takes thresholds
    events: Mapping[str, bool]  # "Events to Capture", per reading
    led_brightness: float | None
    led_metric: str | None  # a key of LED_METRICS
    status_light: bool | None
    night_mode: bool | None
    night_brightness: float | None
    vape_sensitivity: float | None

    @property
    def vape_detected(self) -> bool | None:
        """Return whether the sensor detects vaping; None while it does not measure it."""
        vape = self.readings.get("vape")
        if vape is None or vape.status is None:
            return None
        if vape.status == VAPE_SAFE:
            return False
        return None if vape.status == STATUS_UNKNOWN or vape.value is None else True

    def outside_safe_zone(self, metric: str) -> bool | None:
        """Return whether a reading is outside its safe zone; None without a value or a zone."""
        reading, zone = self.readings.get(metric), self.zones.get(metric)
        if reading is None or reading.value is None or zone is None or not zone.is_set:
            return None
        return zone.outside(reading.value)


def is_air_sensor(raw: Mapping[str, Any]) -> bool:
    """Return whether Protect's sensor object is an UP-AirQuality."""
    return raw.get("type") == SENSOR_TYPE and bool(raw.get("mac")) and bool(raw.get("id"))


def parse_air_sensors(sensors: list[dict[str, Any]]) -> dict[str, AirSensor]:
    """Return the UP-AirQuality sensors by MAC; equal names get the end of the MAC."""
    found = [_air_sensor(raw) for raw in sensors if is_air_sensor(raw)]
    names = Counter(sensor.name for sensor in found)
    return {
        sensor.mac: replace(sensor, name=f"{sensor.name} ({sensor.mac.replace(':', '')[-6:]})")
        if names[sensor.name] > 1
        else sensor
        for sensor in found
    }


def _air_sensor(raw: dict[str, Any]) -> AirSensor:
    settings = _dict(raw.get("airQualitySettings"))
    per_reading = {metric: _dict(settings.get(f"{metric}Settings")) for metric in RANGES}
    fields = device_fields(raw, SENSOR_TYPE)
    if "isConnected" in raw:
        fields["online"] = bool(raw["isConnected"])
    installed, latest = raw.get("firmwareVersion"), raw.get("latestFirmwareVersion")
    led_metric = settings.get("ringLedMetric")
    return AirSensor(
        **fields,
        ident=str(raw["id"]),
        update_available=raw.get("fwUpdateState") not in (None, "upToDate")
        or bool(installed and latest and installed != latest),
        readings={
            metric: Reading(_number(reading.get("value")), _text(reading.get("status")))
            for metric in RANGES
            if isinstance(reading := _dict(raw.get("airQuality")).get(metric), dict)
        },
        zones={
            metric: SafeZone(_number(limits[BOUNDS["low"]]), _number(limits[BOUNDS["high"]]))
            for metric, limits in per_reading.items()
            if all(field in limits for field in BOUNDS.values())
        },
        events={
            metric: limits["isEnabled"]
            for metric, limits in per_reading.items()
            if isinstance(limits.get("isEnabled"), bool)
        },
        led_brightness=_number(settings.get("ringLedBrightness")),
        led_metric=next(
            (key for key, value in LED_METRICS.items() if value == _number(led_metric)), None
        ),
        status_light=_bool(_dict(raw.get("ledSettings")).get("isEnabled")),
        night_mode=_bool(settings.get("nightModeEnabled")),
        night_brightness=_number(settings.get("nightModeBrightness")),
        vape_sensitivity=_number(_dict(settings.get("vapeSensitivitySettings")).get("sensitivity")),
    )


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return int(value) if value == int(value) else value


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None
