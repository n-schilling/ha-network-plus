"""Select of the UP-AirQuality sensors: what the LED ring shows.

Only with the admin features and the setting for the controls.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from homeassistant.components.select import SelectEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .air import LED_METRICS, AirSensor
from .coordinator import NetworkConfigEntry
from .entity import AirControl, add_protect_entities, air_controls
from .protect import ProtectState

# As for the numbers: the coordinator puts the writes in order
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NetworkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the select of each sensor that reports what its ring shows."""

    def _wanted(state: ProtectState) -> dict[str, Callable[[], SelectEntity]]:
        if not air_controls(entry):
            return {}
        return {
            f"{mac}_led_metric": partial(AirLedMetricSelect, entry, sensor)
            for mac, sensor in state.air.items()
            if sensor.led_metric is not None
        }

    add_protect_entities(hass, entry, Platform.SELECT, async_add_entities, _wanted)


class AirLedMetricSelect(AirControl, SelectEntity):
    """The reading the LED ring shows."""

    _attr_options = list(LED_METRICS)

    def __init__(self, entry: NetworkConfigEntry, sensor: AirSensor) -> None:
        """Initialize the select."""
        super().__init__(entry, sensor, "led_metric")

    @property
    def current_option(self) -> str | None:
        """Return what the ring shows."""
        return device.led_metric if (device := self.device) else None

    async def async_select_option(self, option: str) -> None:
        """Change what the ring shows."""
        await self.async_change({"airQualitySettings": {"ringLedMetric": LED_METRICS[option]}})
