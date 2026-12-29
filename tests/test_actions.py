"""Tests for the activity log: every write to the console, who it was for, how it ended."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, MockUser

from homeassistant import config_entries
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.network_plus.actions import AUTOMATIC, START_SPEEDTEST, note_setup_action
from custom_components.network_plus.api import (
    NetworkPermissionError,
    NetworkServerError,
    NetworkWriteUnknownError,
)
from custom_components.network_plus.const import (
    ACTIONS_KEPT,
    CLEAR_GLASS_BREAK_PREFIX,
    CONF_CLEAR_OUTAGE_NOTICE,
    CONF_PROTECT_API_KEY,
    DOMAIN,
    OUTAGE_NOTICE_EVENT,
)
from custom_components.network_plus.diagnostics import async_get_config_entry_diagnostics
from custom_components.network_plus.history import History

from .conftest import ENTRY_DATA, GLASS_BREAK_MAC, MAC, FakeConsole, arm_profile, glass_break_sensor

NOW = datetime(2024, 1, 1, 12, tzinfo=UTC)
SWITCH = "switch.gateway_enforce_backup_uplink"
SPEEDTEST = "button.gateway_run_speed_test"
BY_ITSELF = {"kind": "automatic"}


def _log(entry: MockConfigEntry) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = entry.runtime_data.history.actions
    return actions


def _short(entry: MockConfigEntry) -> list[tuple[Any, ...]]:
    return [(a["action"], a["target"], a["origin"], a["result"]) for a in _log(entry)]


async def _call(hass: HomeAssistant, domain: str, service: str, entity: str, **kwargs: Any) -> None:
    await hass.services.async_call(
        domain, service, {ATTR_ENTITY_ID: entity}, blocking=True, **kwargs
    )
    await hass.async_block_till_done()


async def test_a_person_switches(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, hass_admin_user: MockUser
) -> None:
    """The backup enforced and released, by name."""
    by = {"kind": "user", "name": hass_admin_user.name}
    for service in ("turn_on", "turn_off"):
        await _call(hass, "switch", service, SWITCH, context=Context(user_id=hass_admin_user.id))
    assert _short(setup_admin_entry) == [
        ("enforce_backup", "Cable", by, "done"),
        ("release_backup", "Cable", by, "done"),
    ]


@pytest.mark.parametrize(
    ("error", "result"),
    [
        (NetworkServerError("500"), "failed"),
        (NetworkPermissionError("403"), "failed"),
        (NetworkWriteUnknownError("timeout"), "unknown"),
    ],
)
async def test_how_a_write_ended(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    error: Exception,
    result: str,
) -> None:
    """A refusal failed; without an answer it is not known; who it was for may not be known."""
    console.write_error = error
    with pytest.raises(HomeAssistantError):
        await _call(hass, "switch", "turn_on", SWITCH)
    assert _short(setup_admin_entry) == [("enforce_backup", "Cable", None, result)]
    assert _log(setup_admin_entry)[0]["error"]


async def test_cancelled_write(hass: HomeAssistant, setup_admin_entry: MockConfigEntry) -> None:
    """A write cut off is kept, its outcome not known."""
    actions = setup_admin_entry.runtime_data.coordinator.actions
    with pytest.raises(asyncio.CancelledError):
        async with actions.write(START_SPEEDTEST, None):
            raise asyncio.CancelledError
    assert _short(setup_admin_entry) == [("start_speedtest", None, None, "unknown")]


async def test_refused_before_a_request(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    """What never went out is no write."""
    with pytest.raises(HomeAssistantError):
        await setup_entry.runtime_data.coordinator.async_start_speedtest()
    assert _log(setup_entry) == []


async def test_glass_break_at_the_start(
    hass: HomeAssistant,
    console: FakeConsole,
    admin_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The first read may already write; it is kept, and stays through a reload."""
    freezer.move_to(NOW)
    console.add_protect()
    console.protect_sensors = [glass_break_sensor(last_break=NOW - timedelta(minutes=10))]
    console.arm_profiles = [arm_profile("disarmed", (NOW - timedelta(hours=1)).isoformat())]
    admin_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        admin_entry,
        options={f"{CLEAR_GLASS_BREAK_PREFIX}{GLASS_BREAK_MAC}": True},
        data={**admin_entry.data, CONF_PROTECT_API_KEY: "key"},
    )
    assert await hass.config_entries.async_setup(admin_entry.entry_id)
    await hass.async_block_till_done()
    expected = [("clear_glass_break", "Window", BY_ITSELF, "done")]
    assert _short(admin_entry) == expected
    await hass.config_entries.async_reload(admin_entry.entry_id)
    await hass.async_block_till_done()
    assert _short(admin_entry)[:1] == expected
    diagnostics = await async_get_config_entry_diagnostics(hass, admin_entry)
    assert diagnostics["actions"][0]["action"] == "clear_glass_break"
    assert "Window" not in str(diagnostics["actions"])


async def test_repeats_are_one_line_a_day(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Only what Network Plus repeats by itself, with the same outcome, on the same day."""
    freezer.move_to(NOW)
    actions = setup_admin_entry.runtime_data.coordinator.actions

    async def write(by: Any, error: str | None = None) -> None:
        freezer.tick(60)
        try:
            async with actions.write(START_SPEEDTEST, by):
                if error:
                    raise HomeAssistantError(error)
        except HomeAssistantError:
            pass

    for error in ("down", "down", "down", None, "down"):
        await write(AUTOMATIC, error)
    log = _log(setup_admin_entry)
    assert [(a["result"], a.get("count", 1)) for a in log] == [
        ("failed", 3),
        ("done", 1),
        ("failed", 1),
    ]
    assert log[0]["at"] == (NOW + timedelta(minutes=1)).isoformat()
    assert log[0]["last_at"] == (NOW + timedelta(minutes=3)).isoformat()
    freezer.tick(timedelta(days=1))
    await write(AUTOMATIC, "down")
    # What somebody asked for twice was asked for twice
    await write(None)
    await write(None)
    assert [a.get("count", 1) for a in _log(setup_admin_entry)[3:]] == [1, 1, 1]


async def test_kept_as_long_as_the_history(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """By the time of the last repeat, never more than the limit, nothing after the unload."""
    freezer.move_to(NOW)
    history = History(hass, "entry", 30)

    def item(days: int, **more: Any) -> dict[str, Any]:
        at = (NOW - timedelta(days=days)).isoformat()
        fields = dict.fromkeys(("target", "setting", "value", "origin", "error"))
        return {"at": at, "action": "start_speedtest", "result": "done", **fields, **more}

    recent = {"last_at": (NOW - timedelta(days=29)).isoformat()}
    for old in (item(31), item(31, **recent), item(1)):
        history.add_action(old)
    assert [a["at"] for a in history.actions] == [item(31)["at"], item(1)["at"]]
    for _ in range(ACTIONS_KEPT):
        history.add_action(item(0))
    assert len(history.actions) == ACTIONS_KEPT
    await history.async_flush()
    history.add_action(item(0, action="late"))
    assert history.actions[-1]["action"] == "start_speedtest"


async def test_outage_notice(
    hass: HomeAssistant, console: FakeConsole, setup_admin_entry: MockConfigEntry
) -> None:
    """Marked by Network Plus itself."""
    console.notices = [{"event": OUTAGE_NOTICE_EVENT}]
    hass.config_entries.async_update_entry(
        setup_admin_entry, options={CONF_CLEAR_OUTAGE_NOTICE: True}
    )
    await hass.async_block_till_done()
    await setup_admin_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    assert ("clear_outage_notice", None, BY_ITSELF, "done") in _short(setup_admin_entry)


async def test_created_key(hass: HomeAssistant, console: FakeConsole) -> None:
    """The setup creates a key: a failed and a done attempt are kept, never the key."""
    console.add_protect()
    console.create_key_error = NetworkPermissionError("403")
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], ENTRY_DATA)
    for error in (console.create_key_error, None):
        console.create_key_error = error
        result = await flow.async_configure(result["flow_id"], {"alarm_access": "create"})
    await hass.async_block_till_done()
    entry = result["result"]
    by = {"kind": "setup"}
    assert _short(entry) == [
        ("create_api_key", None, by, "failed"),
        ("create_api_key", None, by, "done"),
    ]
    assert "created-key" not in str(_log(entry))


async def test_setup_action_of_another_console(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Only the console it was made on takes it over."""
    note_setup_action(hass, "another", "create_api_key", None)
    note_setup_action(hass, MAC, "create_api_key", None)
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert len(_log(setup_entry)) == 1
