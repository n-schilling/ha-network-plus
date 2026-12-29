"""Tests for the test of an alarm gateway's battery and modem."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import json
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, MockUser
from pytest_homeassistant.typing import WebSocketGenerator

from homeassistant.const import ATTR_ENTITY_ID, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import entity_registry as er

from custom_components.network_plus.api import (
    NetworkAuthError,
    NetworkPermissionError,
    NetworkServerError,
)
from custom_components.network_plus.const import CONF_GATEWAY_TESTS, CONF_USE_ADMIN, DOMAIN
from custom_components.network_plus.diagnostics import async_get_config_entry_diagnostics

from .conftest import PROTECT_GATEWAY_MAC, FakeConsole, linkstation

BUTTON = "button.alarm_gateway_run_test"
RESULT = "sensor.alarm_gateway_test_result"
LAST = "sensor.alarm_gateway_last_test"
NOW = datetime(2024, 1, 1, 12, tzinfo=UTC)
FAILED = {
    "passed": False,
    "battery": {"reason": None},
    "lte": {"reason": "NotReady", "networkState": "searching"},
}


@pytest.fixture
async def entry(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    console: FakeConsole,
    admin_entry: MockConfigEntry,
) -> MockConfigEntry:
    """Set up a console with an alarm gateway and the admin features."""
    freezer.move_to(NOW)
    console.add_protect()
    admin_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(admin_entry.entry_id)
    await hass.async_block_till_done()
    return admin_entry


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


async def _press(hass: HomeAssistant, context: Context | None = None) -> None:
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: BUTTON}, blocking=True, context=context
    )


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.protect.async_refresh()
    await hass.async_block_till_done()


async def test_passed(hass: HomeAssistant, entry: MockConfigEntry, console: FakeConsole) -> None:
    """The result and its time are there as soon as the press returns."""
    assert _state(hass, RESULT) == STATE_UNKNOWN
    assert _state(hass, LAST) == STATE_UNKNOWN
    await _press(hass)
    assert console.gateway_tests == ["ls-1"]
    assert _state(hass, RESULT) == "passed"
    assert _state(hass, LAST) == NOW.isoformat()
    (action,) = entry.runtime_data.history.actions
    assert (action["action"], action["target"]) == ("test_gateway", "Alarm gateway")
    assert (action["value"], action["result"]) == ("passed", "done")


async def test_failed_and_kept(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A failed test tells why, and a restart keeps it."""
    console.gateway_test = FAILED
    await _press(hass)
    # The test ran, what it found is its value
    (action,) = entry.runtime_data.history.actions
    assert (action["value"], action["result"]) == ("failed", "done")
    freezer.tick(timedelta(hours=1))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(RESULT)
    assert state is not None
    assert state.state == "failed"
    assert state.attributes["battery_reason"] is None
    assert state.attributes["lte_reason"] == "NotReady"
    assert state.attributes["lte_state"] == "searching"
    assert _state(hass, LAST) == NOW.isoformat()
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["protect"]["gateways"][0]["test"] == {
        "passed": False,
        "battery_reason": None,
        "lte_reason": "NotReady",
        "lte_state": "searching",
    }
    assert "2024" not in json.dumps(diagnostics)


@pytest.mark.parametrize("kept", [None, "x", {"at": "x", "passed": True}, {"at": NOW.isoformat()}])
async def test_unreadable_kept_result(
    hass: HomeAssistant, console: FakeConsole, admin_entry: MockConfigEntry, kept: Any
) -> None:
    """A kept result that is none counts as no test."""
    console.add_protect()
    admin_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        admin_entry,
        data={**admin_entry.data, CONF_GATEWAY_TESTS: {PROTECT_GATEWAY_MAC: kept}},
    )
    assert await hass.config_entries.async_setup(admin_entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, RESULT) == STATE_UNKNOWN


@pytest.mark.parametrize(
    ("error", "answer", "key"),
    [
        (NetworkPermissionError("HTTP 403"), None, "protect_not_allowed"),
        (NetworkAuthError("rejected"), None, "admin_login_rejected"),
        (NetworkServerError("HTTP 502"), None, "gateway_test_no_result"),
        (None, [], "gateway_test_no_result"),
        (None, {"passed": None}, "gateway_test_no_result"),
    ],
)
async def test_no_result_keeps_the_last(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    console: FakeConsole,
    error: Exception | None,
    answer: Any,
    key: str,
) -> None:
    """A test without a result is an error, no failed test."""
    await _press(hass)
    console.protect_write_error, console.gateway_test = error, answer
    with pytest.raises(HomeAssistantError) as raised:
        await _press(hass)
    assert raised.value.translation_key == key
    assert _state(hass, RESULT) == "passed"
    assert entry.runtime_data.protect.testing == set()


async def test_refused(hass: HomeAssistant, entry: MockConfigEntry, console: FakeConsole) -> None:
    """No test out of reach, on battery power or of a gateway that is not there."""
    protect = entry.runtime_data.protect
    raw = linkstation()
    raw["power"]["powerSource"]["activeSource"] = "battery"
    for gateways, ident, key in (
        ([raw], "ls-1", "gateway_on_battery"),
        ([linkstation(online=False)], "ls-1", "gateway_not_reached"),
        ([linkstation()], "other", "gateway_not_reached"),
        ([linkstation()], None, "gateway_not_reached"),
    ):
        console.linkstations = gateways
        await _poll(hass, entry)
        with pytest.raises(HomeAssistantError) as raised:
            await protect.async_test_gateway(ident)
        assert raised.value.translation_key == key
    assert console.gateway_tests == []


async def test_only_one_at_a_time(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    console: FakeConsole,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """While a test runs, the page says so and a second one is refused."""
    console.gateway_test_gate = asyncio.Event()
    protect = entry.runtime_data.protect
    first = hass.async_create_task(protect.async_test_gateway("ls-1"))
    for _ in range(20):
        await asyncio.sleep(0)
    assert console.gateway_tests == ["ls-1"]
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "network_plus/overview"})
    (gateway,) = (await client.receive_json())["result"]["console"]["protect"]["gateways"]
    assert gateway["testing"] is True
    assert gateway["entities"]["run_test"] == BUTTON
    command = {"type": "network_plus/test_gateway", "entry_id": entry.entry_id, "gateway": "ls-1"}
    await client.send_json_auto_id(command)
    answer = await client.receive_json()
    assert answer["error"]["code"] == "refused"
    console.gateway_test_gate.set()
    await first
    await client.send_json_auto_id(command)
    assert (await client.receive_json())["success"] is True
    await client.send_json_auto_id({**command, "entry_id": "gone"})
    assert (await client.receive_json())["error"]["code"] == "not_found"
    assert console.gateway_tests == ["ls-1", "ls-1"]
    # The refused one was no test; the page's is the user's
    origins = [action["origin"] for action in entry.runtime_data.history.actions]
    assert origins[0] is None and origins[1]["kind"] == "user"


async def test_only_admins(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    console: FakeConsole,
    hass_read_only_user: MockUser,
) -> None:
    """A user without administrator rights starts no test."""
    hass_read_only_user.mock_policy({"entities": {"all": True}})
    with pytest.raises(Unauthorized):
        await _press(hass, Context(hass_read_only_user.id))
    assert console.gateway_tests == []


async def test_entities_go_with_the_admin_features(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """Without the admin features the test's entities leave, the others stay."""
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_USE_ADMIN: False})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    for platform, key in (
        ("button", "run_test"),
        ("sensor", "test_result"),
        ("sensor", "last_test"),
    ):
        unique_id = f"{PROTECT_GATEWAY_MAC}_{key}"
        assert registry.async_get_entity_id(platform, DOMAIN, unique_id) is None
    assert hass.states.get("sensor.alarm_gateway_battery") is not None
    with pytest.raises(HomeAssistantError) as raised:
        await entry.runtime_data.protect.async_test_gateway("ls-1")
    assert raised.value.translation_key == "no_admin"
