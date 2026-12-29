"""Buttons "Run speed test", "Run speed test over backup uplink" and an alarm gateway's "Run test".

Only with the admin opt-in, like the switch. A speed test runs over the
uplink that carries the traffic; the second button switches the preferred
uplink off first, waits for the failover, runs the test, waits for the
result and switches the uplink on again, whatever happened in between. The
third tests the battery and the modem of a SuperLink gateway in UniFi Protect.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from homeassistant.components.button import ButtonEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import NetworkConfigEntry
from .entity import (
    RUN_TEST,
    NetworkPlusEntity,
    ProtectEntity,
    add_protect_entities,
    remove_stale_entities,
)
from .protect import AlarmGateway, ProtectState

BUTTON_KEYS = ("run_speedtest", "run_backup_speedtest")

# Few buttons per entry, and their writes must not overlap
PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NetworkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the buttons, only when admin credentials were given."""

    def _protect(state: ProtectState) -> dict[str, Callable[[], ButtonEntity]]:
        return {
            f"{mac}_{RUN_TEST}": partial(AlarmGatewayTestButton, entry, gateway)
            for mac, gateway in state.gateways.items()
            if gateway.ident and entry.runtime_data.admin_client is not None
        }

    add_protect_entities(hass, entry, Platform.BUTTON, async_add_entities, _protect)
    if entry.runtime_data.admin_client is not None:
        async_add_entities([SpeedtestButton(entry), BackupSpeedtestButton(entry)])
        return
    # The opt-in was withdrawn: buttons from before must not linger
    mac = entry.runtime_data.coordinator.data.gateway.mac
    remove_stale_entities(hass, Platform.BUTTON, [f"{mac}_{key}" for key in BUTTON_KEYS])


class SpeedtestButton(NetworkPlusEntity, ButtonEntity):
    """Starts a speed test on the gateway; the sensors show the result when it is done."""

    _attr_translation_key = "run_speedtest"

    def __init__(self, entry: NetworkConfigEntry) -> None:
        """Initialize the button."""
        super().__init__(entry, "run_speedtest")

    async def async_press(self) -> None:
        """Start the speed test."""
        await self.async_require_admin()
        await self.coordinator.async_start_speedtest(self._context)


class BackupSpeedtestButton(NetworkPlusEntity, ButtonEntity):
    """Measures the backup uplink: enforce it, run the test, restore the preferred uplink.

    The press starts the sequence and returns at once; the attribute
    ``in_progress`` and the switch show what is going on, the speed test
    sensors carry the result with the backup as ``uplink``.
    """

    _attr_translation_key = "run_backup_speedtest"

    def __init__(self, entry: NetworkConfigEntry) -> None:
        """Initialize the button."""
        super().__init__(entry, "run_backup_speedtest")

    @property
    def available(self) -> bool:
        """Return whether the preferred uplink is known in the console's configuration."""
        primary = self.coordinator.primary_uplink
        return super().available and primary is not None and primary.config_id is not None

    @property
    def extra_state_attributes(self) -> dict[str, bool]:
        """Return whether a measurement of the backup uplink is going on."""
        return {"in_progress": self.coordinator.backup_speedtest is not None}

    async def async_press(self) -> None:
        """Start the measurement, unless that would be unwise."""
        await self.async_require_admin()
        await self.coordinator.async_start_backup_speedtest(self._context)


class AlarmGatewayTestButton(ProtectEntity[AlarmGateway], ButtonEntity):
    """Tests the battery and the modem of an alarm gateway, as "Run Test" in Protect does.

    The press returns once the result is there, so an automation can read
    the sensors "Test result" and "Last test" right after it.
    """

    _attr_translation_key = RUN_TEST

    def __init__(self, entry: NetworkConfigEntry, gateway: AlarmGateway) -> None:
        """Initialize the button."""
        super().__init__(entry, gateway, RUN_TEST)

    async def async_press(self) -> None:
        """Run the test."""
        await self.async_require_admin()
        gateway = self.device
        await self.coordinator.async_test_gateway(gateway.ident if gateway else None, self._context)
