"""Switch "Enforce backup uplink", and the switches of the UP-AirQuality sensors.

Only with the admin opt-in. "Enforce backup uplink" switches the preferred
uplink off so the gateway fails over. It guards itself: it refuses while the
backup already carries the traffic or the LTE data plan is nearly used up,
and it switches back by itself after a while. The mechanics live in the
coordinator, shared with the button "Run speed test over backup uplink".
The switches of the air quality sensors need the setting for them as well.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .air import AirSensor
from .coordinator import NetworkConfigEntry
from .entity import (
    AirControl,
    NetworkPlusEntity,
    add_protect_entities,
    air_controls,
    remove_stale_entities,
)
from .protect import ProtectState

# Writes to the console must not overlap
PARALLEL_UPDATES = 1


@dataclass(frozen=True, slots=True)
class AirSwitchDescription:
    """A switch of an UP-AirQuality sensor and where Protect keeps it."""

    key: str
    value: Callable[[AirSensor], bool | None]
    changes: Callable[[bool], dict[str, Any]]


AIR_SWITCHES = (
    AirSwitchDescription(
        "status_light", lambda s: s.status_light, lambda on: {"ledSettings": {"isEnabled": on}}
    ),
    AirSwitchDescription(
        "night_mode",
        lambda s: s.night_mode,
        lambda on: {"airQualitySettings": {"nightModeEnabled": on}},
    ),
)


def _events(metric: str) -> AirSwitchDescription:
    """Return the switch of a reading under "Events to Capture"."""
    return AirSwitchDescription(
        f"{metric}_events",
        lambda s: s.events.get(metric),
        lambda on: {"airQualitySettings": {f"{metric}Settings": {"isEnabled": on}}},
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NetworkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the switches, only when admin credentials were given."""

    def _air(state: ProtectState) -> dict[str, Callable[[], SwitchEntity]]:
        wanted: dict[str, Callable[[], SwitchEntity]] = {}
        if not air_controls(entry):
            return wanted
        for mac, sensor in state.air.items():
            for switch in (*AIR_SWITCHES, *(_events(metric) for metric in sensor.events)):
                if switch.value(sensor) is not None:
                    wanted[f"{mac}_{switch.key}"] = partial(AirSwitch, entry, sensor, switch)
        return wanted

    add_protect_entities(hass, entry, Platform.SWITCH, async_add_entities, _air)
    if entry.runtime_data.admin_client is not None:
        async_add_entities([EnforceBackupSwitch(entry)])
        return
    # The opt-in was withdrawn: a switch from before must not linger
    mac = entry.runtime_data.coordinator.data.gateway.mac
    remove_stale_entities(hass, Platform.SWITCH, [f"{mac}_enforce_backup"])


class EnforceBackupSwitch(NetworkPlusEntity, SwitchEntity):
    """On while the preferred uplink is switched off in the console."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "enforce_backup"

    def __init__(self, entry: NetworkConfigEntry) -> None:
        """Initialize the switch."""
        super().__init__(entry, "enforce_backup")

    @property
    def available(self) -> bool:
        """Return whether the preferred uplink is known in the console's configuration."""
        primary = self.coordinator.primary_uplink
        return super().available and primary is not None and primary.config_id is not None

    @property
    def is_on(self) -> bool | None:
        """Return whether the preferred uplink is switched off."""
        return self.coordinator.backup_enforced

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return when the enforcing started and when it ends by itself; None while off."""
        started = self.coordinator.enforced_at if self.is_on else None
        return {
            "enforced_since": started.isoformat() if started else None,
            "auto_off_at": (started + self.coordinator.auto_off).isoformat() if started else None,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch the preferred uplink off, unless that would be unwise."""
        await self.async_require_admin()
        await self.coordinator.async_enforce_backup(self._context)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the preferred uplink on again."""
        await self.async_require_admin()
        await self.coordinator.async_release_backup(self._context)


class AirSwitch(AirControl, SwitchEntity):
    """A setting of an UP-AirQuality sensor that is on or off."""

    def __init__(
        self, entry: NetworkConfigEntry, sensor: AirSensor, description: AirSwitchDescription
    ) -> None:
        """Initialize the switch."""
        super().__init__(entry, sensor, description.key)
        self._description = description

    @property
    def is_on(self) -> bool | None:
        """Return the setting."""
        return self._description.value(device) if (device := self.device) else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch the setting on."""
        await self.async_change(self._description.changes(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the setting off."""
        await self.async_change(self._description.changes(False))
