"""Tests for the buttons "Run speed test" and "Run speed test over backup uplink"."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import timedelta
import logging
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, MockUser, async_fire_time_changed

from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util

from custom_components.network_plus.api import (
    NetworkAuthError,
    NetworkError,
    NetworkPermissionError,
    NetworkWriteUnknownError,
)
from custom_components.network_plus.const import CONF_DRILL, DOMAIN, ISSUE_ADMIN

from .conftest import MAC, SPEEDTEST_RUN, TRANSITION, FakeConsole, gateway, lte_device, sync

BUTTON = "button.gateway_run_speed_test"
BACKUP_BUTTON = "button.gateway_run_speed_test_over_backup_uplink"
SWITCH = "switch.gateway_enforce_backup_uplink"


async def _press(hass: HomeAssistant, entity_id: str = BUTTON) -> None:
    await hass.services.async_call(
        BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: entity_id}, blocking=True
    )
    await hass.async_block_till_done()


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


def _in_progress(hass: HomeAssistant) -> bool:
    return bool(hass.states.get(BACKUP_BUTTON).attributes["in_progress"])  # type: ignore[union-attr]


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()


def _task(entry: MockConfigEntry) -> asyncio.Task[None]:
    task = entry.runtime_data.coordinator.backup_speedtest
    assert task is not None
    return task


async def _settle(hass: HomeAssistant) -> None:
    """Let the background task run until it waits for the gateway."""
    for _ in range(20):
        await asyncio.sleep(0)
    await hass.async_block_till_done()


async def test_press_starts_a_speedtest(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Pressing sends the command for the gateway with the admin credentials."""
    assert hass.states.get(BUTTON) is not None
    await _press(hass)
    assert console.speedtests == [MAC]
    assert ("192.0.2.1", "netadmin", "admin-secret") in console.created_with


async def test_press_refused_while_a_test_runs(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """While the gateway reports a running test, the button does not start another."""
    await console.push(hass, sync(gateway(speedtest_summary=1)))
    with pytest.raises(ServiceValidationError, match="already running"):
        await _press(hass)
    assert console.speedtests == []
    await console.push(hass, sync(gateway(speedtest_summary=2)))
    await _press(hass)
    assert console.speedtests == [MAC]


@pytest.mark.parametrize(
    ("error", "match"),
    [
        (NetworkAuthError("no"), "rejected the admin credentials"),
        (NetworkPermissionError("403"), "may not change"),
        (NetworkError("busy"), "did not start the speed test: busy"),
    ],
)
async def test_press_errors(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    error: Exception,
    match: str,
) -> None:
    """Errors of the console come back as readable errors; missing rights raise the issue."""
    console.write_error = error
    with pytest.raises(HomeAssistantError, match=match):
        await _press(hass)
    assert console.speedtests == []
    issue = ir.async_get(hass).async_get_issue(
        DOMAIN, f"{ISSUE_ADMIN}_{setup_admin_entry.entry_id}"
    )
    assert (issue is not None) is isinstance(error, NetworkPermissionError)


async def test_no_button_without_admin(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry
) -> None:
    """Without the admin opt-in there are no buttons, old ones are removed, and nothing starts."""
    config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for key in ("run_speedtest", "run_backup_speedtest"):
        registry.async_get_or_create("button", DOMAIN, f"{MAC}_{key}", config_entry=config_entry)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(BUTTON) is None
    assert hass.states.get(BACKUP_BUTTON) is None
    for key in ("run_speedtest", "run_backup_speedtest"):
        assert registry.async_get_entity_id("button", DOMAIN, f"{MAC}_{key}") is None
    coordinator = config_entry.runtime_data.coordinator
    with pytest.raises(HomeAssistantError, match="admin"):
        await coordinator.async_start_speedtest()
    with pytest.raises(HomeAssistantError, match="admin"):
        await coordinator.async_start_backup_speedtest()
    assert console.speedtests == []


async def test_backup_speedtest_runs_the_whole_sequence(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Enforce, wait for the failover, test, wait for the result, restore; the drill is recorded."""
    assert _in_progress(hass) is False
    await _press(hass, BACKUP_BUTTON)
    task = _task(setup_admin_entry)
    await _settle(hass)
    assert _in_progress(hass) is True
    assert console.writes == [("net-wan", "disabled")]
    assert _state(hass, SWITCH) == STATE_ON
    assert console.speedtests == []
    # The gateway fails over: the test starts
    freezer.tick(timedelta(seconds=15))
    failed_over = gateway(wan="offline", active="WAN_LTE_FAILOVER", transition=TRANSITION + 1000)
    console.set_gateway(failed_over)
    await console.push(hass, sync(failed_over))
    await _settle(hass)
    assert console.speedtests == [MAC]
    assert console.writes == [("net-wan", "disabled")]
    # The result arrives over the backup: the preferred uplink comes back
    finished = gateway(
        wan="offline",
        active="WAN_LTE_FAILOVER",
        transition=TRANSITION + 1000,
        interface="gre1",
        download=40.0,
        speedtest_run=SPEEDTEST_RUN + 60,
    )
    console.set_gateway(finished)
    await console.push(hass, sync(finished))
    await _settle(hass)
    coordinator = setup_admin_entry.runtime_data.coordinator
    test = coordinator.backup_test
    assert test is not None and test.ended_at is None
    assert coordinator.drill is not None and coordinator.drill.download == 40.0
    assert console.writes == [("net-wan", "disabled"), ("net-wan", "dhcp")]
    assert _state(hass, SWITCH) == STATE_OFF
    # Still running until the gateway routes over the preferred uplink again
    assert _in_progress(hass) is True
    freezer.tick(timedelta(seconds=20))
    back = gateway(
        interface="gre1",
        download=40.0,
        speedtest_run=SPEEDTEST_RUN + 60,
        transition=TRANSITION + 2000,
    )
    console.set_gateway(back)
    await console.push(hass, sync(back))
    await task
    await hass.async_block_till_done()
    assert _in_progress(hass) is False
    speedtest = coordinator.data.speedtest
    assert (speedtest.download, speedtest.uplink) == (40.0, "WAN_LTE_FAILOVER")  # type: ignore[union-attr]
    drill = setup_admin_entry.data[CONF_DRILL]
    assert drill["failover_at"] is not None and drill["ended_at"] is not None
    shown = test.as_dict(coordinator.drill)
    assert shown["ended_at"] is not None and shown["error"] is None
    # The drill in the page's history keeps the steps and the speed test's result
    kept = setup_admin_entry.runtime_data.history.drills[-1]
    assert kept["at"] == setup_admin_entry.data[CONF_DRILL]["started_at"]
    assert kept["speedtest"] is True and kept["download"] == 40.0 and kept["error"] is None
    assert kept["on_backup_at"] and kept["back_at"] and kept["restore_seconds"] == 20.0
    assert shown["failover_seconds"] == 15.0 and shown["restore_seconds"] == 20.0
    assert shown["on_backup_at"] and shown["switched_back_at"] and shown["back_at"]
    assert shown["ended_at"] is not None
    # Pressing again starts a new one
    await _press(hass, BACKUP_BUTTON)
    assert _in_progress(hass) is True
    assert console.writes[-1] == ("net-wan", "disabled")


async def test_backup_speedtest_refusals(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The button refuses what the switch refuses, a running test and a second measurement."""
    await console.push(hass, sync(gateway(wan="offline", active="WAN_LTE_FAILOVER")))
    with pytest.raises(ServiceValidationError, match="already"):
        await _press(hass, BACKUP_BUTTON)
    await console.push(hass, sync(gateway(speedtest_summary=1)))
    with pytest.raises(ServiceValidationError, match="already running"):
        await _press(hass, BACKUP_BUTTON)
    await console.push(hass, sync(gateway()))
    console.devices[2] = lte_device(rx=6_500_000_000, tx=0)  # 81 % of 8 GB
    await _poll(hass, setup_admin_entry)
    with pytest.raises(ServiceValidationError, match="81 %"):
        await _press(hass, BACKUP_BUTTON)
    assert console.writes == []
    console.devices[2] = lte_device()
    await _poll(hass, setup_admin_entry)
    with patch("custom_components.network_plus.coordinator.FAILOVER_TIMEOUT", 0.5):
        await _press(hass, BACKUP_BUTTON)
        task = _task(setup_admin_entry)
        with pytest.raises(ServiceValidationError, match="already in progress"):
            await _press(hass, BACKUP_BUTTON)
        assert console.writes == [("net-wan", "disabled")]
        # Let the measurement end without a failover
        await task
    assert console.writes[-1] == ("net-wan", "dhcp")


async def test_backup_speedtest_without_failover(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """When the gateway does not switch in time, the uplink comes back and no test runs."""
    with patch("custom_components.network_plus.coordinator.FAILOVER_TIMEOUT", 0.01):
        await _press(hass, BACKUP_BUTTON)
        task = _task(setup_admin_entry)
        await task
    await hass.async_block_till_done()
    assert console.speedtests == []
    assert console.writes == [("net-wan", "disabled"), ("net-wan", "dhcp")]
    assert _in_progress(hass) is False
    assert "did not switch to the backup in time" in caplog.text
    coordinator = setup_admin_entry.runtime_data.coordinator
    test = coordinator.backup_test
    assert test is not None and test.error == "no_failover" and test.ended_at is not None
    assert coordinator.drill is not None and coordinator.drill.error == "no_failover"


async def test_backup_speedtest_without_result(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """When no result arrives in time, the uplink comes back anyway."""
    with patch("custom_components.network_plus.coordinator.RESULT_TIMEOUT", 0.01):
        await _press(hass, BACKUP_BUTTON)
        task = _task(setup_admin_entry)
        failed_over = gateway(
            wan="offline", active="WAN_LTE_FAILOVER", transition=TRANSITION + 1000
        )
        console.set_gateway(failed_over)
        await console.push(hass, sync(failed_over))
        await task
    assert console.speedtests == [MAC]
    assert console.writes == [("net-wan", "disabled"), ("net-wan", "dhcp")]
    assert "no result in time" in caplog.text
    test = setup_admin_entry.runtime_data.coordinator.backup_test
    assert test is not None and test.error == "no_result"


async def test_backup_speedtest_restore_fails(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A refused switch-back is logged; the timer brings the uplink back later."""
    caplog.set_level(logging.WARNING)
    await _press(hass, BACKUP_BUTTON)
    task = _task(setup_admin_entry)
    failed_over = gateway(wan="offline", active="WAN_LTE_FAILOVER", transition=TRANSITION + 1000)
    console.set_gateway(failed_over)
    await console.push(hass, sync(failed_over))
    await _settle(hass)
    assert console.speedtests == [MAC]
    console.write_error = NetworkError("busy")
    finished = gateway(
        wan="offline",
        active="WAN_LTE_FAILOVER",
        transition=TRANSITION + 1000,
        speedtest_run=SPEEDTEST_RUN + 60,
    )
    console.set_gateway(finished)
    await console.push(hass, sync(finished))
    await task
    assert console.writes == [("net-wan", "disabled")]
    assert "did not take the change: busy" in caplog.text
    test = setup_admin_entry.runtime_data.coordinator.backup_test
    assert test is not None and test.error == "error" and "busy" in (test.message or "")
    assert _state(hass, SWITCH) == STATE_ON
    console.write_error = None
    freezer.tick(timedelta(minutes=15, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert console.writes[-1] == ("net-wan", "dhcp")
    assert _state(hass, SWITCH) == STATE_OFF


async def test_backup_button_unavailable_without_configuration(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Without the uplink in the console's configuration the button is unavailable."""
    del console.configs[0]["_id"]
    await _poll(hass, setup_admin_entry)
    assert _state(hass, BACKUP_BUTTON) == STATE_UNAVAILABLE
    raw = gateway()
    raw["last_wan_status"] = {}
    await console.push(hass, sync(raw))
    with pytest.raises(HomeAssistantError, match="not found"):
        await setup_admin_entry.runtime_data.coordinator.async_start_backup_speedtest()


async def test_wait_returns_at_once_when_already_true(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry
) -> None:
    """A condition that already holds needs no state change."""
    coordinator = setup_admin_entry.runtime_data.coordinator
    assert await coordinator._async_wait(lambda _s: True, 1) is True


async def test_backup_speedtest_refused_write_restores_nothing(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """When the console refuses to switch the uplink off, nothing is switched back."""
    console.write_error = NetworkPermissionError("403")
    await _press(hass, BACKUP_BUTTON)
    task = setup_admin_entry.runtime_data.coordinator.backup_speedtest
    if task is not None:
        await task
    await hass.async_block_till_done()
    assert console.writes == []
    assert _in_progress(hass) is False
    # And the button can be pressed again
    console.write_error = None
    await _press(hass, BACKUP_BUTTON)
    assert console.writes == [("net-wan", "disabled")]


async def test_backup_speedtest_write_of_unknown_outcome_switches_back(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """When the switch-off may have reached the console, the uplink is switched on again."""
    console.write_unknown = NetworkWriteUnknownError("timeout")
    await _press(hass, BACKUP_BUTTON)
    await _settle(hass)
    assert console.writes == [("net-wan", "disabled"), ("net-wan", "dhcp")]
    assert console.speedtests == []


async def test_unload_during_backup_speedtest_switches_back_first(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A reload while the backup is measured ends it over the still open admin session."""
    await _press(hass, BACKUP_BUTTON)
    await _settle(hass)
    assert console.writes == [("net-wan", "disabled")]
    detached_before = console.detached
    written_at: list[int] = []
    original = console.set_wan_type

    async def note(network_id: str, wan_type: str) -> str:
        written_at.append(console.detached)
        return await original(network_id, wan_type)

    console.set_wan_type = note  # type: ignore[method-assign]
    await hass.config_entries.async_unload(setup_admin_entry.entry_id)
    await hass.async_block_till_done()
    assert console.writes[-1] == ("net-wan", "dhcp")
    # Switched back before any session was given back
    assert written_at == [detached_before]


async def test_only_administrators_press(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    hass_owner_user: MockUser,
) -> None:
    """The buttons write with the admin credentials: users without admin rights may not press."""
    # A user of the group "Users" (the owner exists, so this one is none)
    user = await hass.auth.async_create_user("Visitor", group_ids=["system-users"])
    assert not user.is_admin
    for button in (BUTTON, BACKUP_BUTTON):
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                BUTTON_DOMAIN,
                SERVICE_PRESS,
                {ATTR_ENTITY_ID: button},
                blocking=True,
                context=Context(user_id=user.id),
            )
    assert console.speedtests == []
    assert console.writes == []


async def test_backup_speedtest_without_return(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
) -> None:
    """A gateway that stays on the backup after the switch-back ends the test as failed."""
    with patch("custom_components.network_plus.coordinator.DRILL_RETURN_GRACE", timedelta(0)):
        await _press(hass, BACKUP_BUTTON)
        task = _task(setup_admin_entry)
        failed_over = gateway(
            wan="offline", active="WAN_LTE_FAILOVER", transition=TRANSITION + 1000
        )
        console.set_gateway(failed_over)
        await console.push(hass, sync(failed_over))
        await _settle(hass)
        finished = gateway(
            wan="offline",
            active="WAN_LTE_FAILOVER",
            transition=TRANSITION + 1000,
            speedtest_run=SPEEDTEST_RUN + 60,
        )
        console.set_gateway(finished)
        await console.push(hass, sync(finished))
        await task
    test = setup_admin_entry.runtime_data.coordinator.backup_test
    assert test is not None and test.error == "no_return"


async def test_backup_speedtest_stopped(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A test stopped on the way (unload) is noted as stopped."""
    coordinator = setup_admin_entry.runtime_data.coordinator
    await _press(hass, BACKUP_BUTTON)
    await _settle(hass)
    await coordinator.async_stop_backup_speedtest()
    test = coordinator.backup_test
    assert test is not None and test.error == "cancelled"
    # A completed drill keeps what it has
    assert coordinator.drill is not None
    coordinator._save_drill(replace(coordinator.drill, restored_at=dt_util.utcnow()))
    coordinator._note_test(error="late")
    assert coordinator.drill.error == "cancelled"
