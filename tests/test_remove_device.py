"""Tests for removing a device by hand: only an LTE device the console no longer reports."""

from __future__ import annotations

from dataclasses import replace

from pytest_homeassistant.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, issue_registry as ir

from custom_components.network_plus import async_remove_config_entry_device
from custom_components.network_plus.api import NetworkError
from custom_components.network_plus.const import DOMAIN

from .conftest import LTE_MAC, MAC, FakeConsole, lte_device

LTE_PERCENT = "sensor.lte_backup_lte_data_used"
SIM = "binary_sensor.lte_backup_sim_problem"


def _device(hass: HomeAssistant, entry: MockConfigEntry, identifier: str) -> dr.DeviceEntry:
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, identifier), entry.entry_id)
    assert device is not None
    return device


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()


async def _remove(hass: HomeAssistant, entry: MockConfigEntry, device: dr.DeviceEntry) -> bool:
    """Do what Home Assistant does when a user deletes the device."""
    if not await async_remove_config_entry_device(hass, entry, device):
        return False
    dr.async_get(hass).async_remove_device(device.id)
    await hass.async_block_till_done()
    return True


async def test_gateway_cannot_be_removed(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    """The gateway goes only with its entry."""
    assert not await _remove(hass, setup_entry, _device(hass, setup_entry, MAC))


async def test_reported_lte_device_cannot_be_removed(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """A device the console reports stays."""
    assert not await _remove(hass, setup_entry, _device(hass, setup_entry, LTE_MAC))
    assert hass.states.get(LTE_PERCENT) is not None


async def test_lte_device_gone_is_removed_and_comes_back(
    hass: HomeAssistant, setup_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A device the console no longer reports can be removed; when it returns it is added anew."""
    console.devices = console.devices[:2]
    await _poll(hass, setup_entry)
    assert hass.states.get(LTE_PERCENT).state == "unavailable"  # type: ignore[union-attr]
    assert await _remove(hass, setup_entry, _device(hass, setup_entry, LTE_MAC))
    assert (
        dr.async_get(hass).async_get_device_by_identifier((DOMAIN, LTE_MAC), setup_entry.entry_id)
        is None
    )
    assert hass.states.get(LTE_PERCENT) is None
    assert hass.states.get(SIM) is None

    console.devices = [*console.devices, lte_device()]
    await _poll(hass, setup_entry)
    assert hass.states.get(LTE_PERCENT).state == "0.01875"  # type: ignore[union-attr]
    assert hass.states.get(SIM) is not None
    device = _device(hass, setup_entry, LTE_MAC)
    assert device.via_device_id == setup_entry.runtime_data.gateway_device_id


async def test_removal_drops_the_devices_repair_issue(
    hass: HomeAssistant, setup_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The issue about a turned-off data limit goes with the device; it would stay otherwise."""
    console.devices = [*console.devices[:2], lte_device(limit=False)]
    await _poll(hass, setup_entry)
    issue_id = f"lte_limit_disabled_{LTE_MAC}_{setup_entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
    console.devices = console.devices[:2]
    await _poll(hass, setup_entry)
    assert await _remove(hass, setup_entry, _device(hass, setup_entry, LTE_MAC))
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_no_removal_after_a_failed_poll(
    hass: HomeAssistant, setup_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Not reported because the console did not answer is not gone."""
    console.devices = console.devices[:2]
    await _poll(hass, setup_entry)
    console.error = NetworkError("down")
    await _poll(hass, setup_entry)
    assert not await _remove(hass, setup_entry, _device(hass, setup_entry, LTE_MAC))


async def test_no_removal_while_lte_devices_are_unknown(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Without the console's list of devices nothing counts as gone."""
    coordinator = setup_entry.runtime_data.coordinator
    coordinator.data = replace(coordinator.data, lte=None)
    assert not await _remove(hass, setup_entry, _device(hass, setup_entry, LTE_MAC))


async def test_no_removal_while_not_loaded(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """An entry that is not loaded knows nothing about its devices."""
    device = _device(hass, setup_entry, LTE_MAC)
    await hass.config_entries.async_unload(setup_entry.entry_id)
    assert not await async_remove_config_entry_device(hass, setup_entry, device)


async def test_device_of_another_integration_is_refused(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """A device without an identifier of this integration is not this integration's to remove."""
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=setup_entry.entry_id, identifiers={("other", "x")}
    )
    assert not await async_remove_config_entry_device(hass, setup_entry, device)
