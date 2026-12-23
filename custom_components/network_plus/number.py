"""Numbers of the UP-AirQuality sensors: brightness, vape sensitivity and alert thresholds.

Only with the admin features and the setting for the controls.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .air import BOUNDS, RANGES, AirSensor
from .coordinator import NetworkConfigEntry
from .entity import AirControl, add_protect_entities, air_controls
from .protect import ProtectState
from .sensor import AIR_READINGS

# The coordinator writes one after another and skips outdated values; a limit
# here would keep the newer ones from it
PARALLEL_UPDATES = 0


@dataclass(frozen=True, slots=True)
class AirNumber:
    """A number under ``airQualitySettings``."""

    value: Callable[[AirSensor], float | None]
    path: tuple[str, ...]
    unit: str | None = None


NUMBERS = {
    "led_brightness": AirNumber(lambda s: s.led_brightness, ("ringLedBrightness",)),
    "night_brightness": AirNumber(lambda s: s.night_brightness, ("nightModeBrightness",)),
    "vape_sensitivity": AirNumber(
        lambda s: s.vape_sensitivity, ("vapeSensitivitySettings", "sensitivity"), PERCENTAGE
    ),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NetworkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the numbers each sensor reports."""

    def _wanted(state: ProtectState) -> dict[str, Callable[[], NumberEntity]]:
        wanted: dict[str, Callable[[], NumberEntity]] = {}
        if not air_controls(entry):
            return wanted
        for mac, sensor in state.air.items():
            for key, number in NUMBERS.items():
                if number.value(sensor) is not None:
                    wanted[f"{mac}_{key}"] = partial(AirSettingNumber, entry, sensor, key)
            for metric in sensor.zones:
                for bound in BOUNDS:
                    wanted[f"{mac}_{metric}_{bound}_threshold"] = partial(
                        AirThresholdNumber, entry, sensor, metric, bound
                    )
        return wanted

    add_protect_entities(hass, entry, Platform.NUMBER, async_add_entities, _wanted)


class AirSettingNumber(AirControl, NumberEntity):
    """A setting between 0 and 100."""

    _attr_mode = NumberMode.SLIDER
    _attr_native_max_value = 100
    _attr_native_min_value = 0
    _attr_native_step = 1

    def __init__(self, entry: NetworkConfigEntry, sensor: AirSensor, key: str) -> None:
        """Initialize the number ``key``."""
        super().__init__(entry, sensor, key)
        self._number = NUMBERS[key]
        self._attr_native_unit_of_measurement = self._number.unit

    @property
    def native_value(self) -> float | None:
        """Return the setting."""
        return self._number.value(device) if (device := self.device) else None

    async def async_set_native_value(self, value: float) -> None:
        """Change the setting."""
        changes: float | dict[str, object] = round(value)
        for field in reversed(self._number.path):
            changes = {field: changes}
        await self.async_change({"airQualitySettings": changes})


class AirThresholdNumber(AirControl, NumberEntity):
    """One end of a reading's safe zone; unknown while it is not set in Protect."""

    # Two per reading: there for who wants them, but not in the way
    _attr_entity_registry_enabled_default = False
    _attr_mode = NumberMode.BOX
    _attr_native_step = 1

    def __init__(
        self, entry: NetworkConfigEntry, sensor: AirSensor, metric: str, bound: str
    ) -> None:
        """Initialize the number of the end ``bound`` (low, high) of ``metric``."""
        super().__init__(entry, sensor, f"{metric}_{bound}_threshold")
        self._metric = metric
        self._bound = bound
        self._attr_native_min_value, self._attr_native_max_value = RANGES[metric]
        device_class, unit = AIR_READINGS[metric]
        # Physical units only; an index has none
        self._attr_native_unit_of_measurement = unit if device_class else None

    @property
    def native_value(self) -> float | None:
        """Return the threshold."""
        zone = device.zones.get(self._metric) if (device := self.device) else None
        if zone is None:
            return None
        return zone.low if self._bound == "low" else zone.high

    async def async_set_native_value(self, value: float) -> None:
        """Change the threshold."""
        limit = int(value) if value == int(value) else value
        await self.async_change(
            {"airQualitySettings": {f"{self._metric}Settings": {BOUNDS[self._bound]: limit}}}
        )
