"""Tests for the settings of the page."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import WebSocketGenerator

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.network_plus.const import CONF_AIR_CONTROLS, SETTINGS

from .conftest import FakeConsole, glass_break_sensor


async def _send(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator, message: dict[str, Any]
) -> dict[str, Any]:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(message)
    response = await client.receive_json()
    await hass.async_block_till_done()
    return response


async def test_settings(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """The page gets every setting with its default and limits, and a speed per WAN port."""
    hass.config_entries.async_update_entry(setup_admin_entry, options={"auto_off_minutes": 30})
    response = await _send(
        hass,
        hass_ws_client,
        {"type": "network_plus/settings", "entry_id": setup_admin_entry.entry_id},
    )
    result = response["result"]
    assert set(result["settings"]) == set(SETTINGS)
    assert result["settings"]["auto_off_minutes"] == {
        "value": 30,
        "default": 15,
        "min": 1,
        "max": 1440,
        "zero_off": False,
    }
    assert result["settings"]["unstable_outages"] == {
        "value": 3,
        "default": 3,
        "min": 2,
        "max": 20,
        "zero_off": True,
    }
    assert result["settings"]["internet_lost_minutes"]["value"] == 3
    assert result["switches"] == {CONF_AIR_CONTROLS: False, "clear_outage_notice": False}
    # WAN2 is configured, but the gateway does not monitor it; the LTE backup has no port
    assert result["speeds"] == [
        {
            "key": "expected_speed_wan",
            "uplink": "WAN",
            "name": "Cable",
            "value": None,
            "max": 100_000,
        }
    ]


async def test_save_settings(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Saved settings land in the options and the console is loaded anew with them."""
    response = await _send(
        hass,
        hass_ws_client,
        {
            "type": "network_plus/save_settings",
            "entry_id": setup_admin_entry.entry_id,
            "settings": {
                "unstable_outages": 4,
                "unstable_window_minutes": 60.0,
                "history_days": 30,
                "expected_speed_wan": 2500,
            },
        },
    )
    assert response["success"], response
    assert setup_admin_entry.options == {
        "unstable_outages": 4,
        "unstable_window_minutes": 60,
        "history_days": 30,
        "expected_speed_wan": 2500,
    }
    assert setup_admin_entry.state is ConfigEntryState.LOADED
    runtime = setup_admin_entry.runtime_data
    assert runtime.stability.outages_needed == 4
    assert runtime.history.days == 30
    assert response["result"]["speeds"][0]["value"] == 2500
    assert hass.states.get("binary_sensor.gateway_cable_link_slower_than_expected") is not None
    # 0 withdraws the expected speed and switches the detection off
    response = await _send(
        hass,
        hass_ws_client,
        {
            "type": "network_plus/save_settings",
            "entry_id": setup_admin_entry.entry_id,
            "settings": {"expected_speed_wan": 0, "unstable_outages": 0},
        },
    )
    assert response["success"], response
    assert "expected_speed_wan" not in setup_admin_entry.options
    assert setup_admin_entry.runtime_data.stability.enabled is False


async def test_save_unchanged_does_not_reload(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    console: FakeConsole,
) -> None:
    """Saving the values the console has already changes nothing."""
    runtime = setup_admin_entry.runtime_data
    response = await _send(
        hass,
        hass_ws_client,
        {
            "type": "network_plus/save_settings",
            "entry_id": setup_admin_entry.entry_id,
            "settings": {"expected_speed_wan": None},
        },
    )
    assert response["success"], response
    assert setup_admin_entry.runtime_data is runtime


async def test_save_invalid(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Values out of their limits, not whole, of unknown settings or ports are refused."""
    for settings in (
        {"unstable_outages": 1},
        {"unstable_outages": 21},
        {"auto_off_minutes": 0},
        {"internet_lost_minutes": 2.5},
        {"history_days": None},
        {"history_days": True},
        {"expected_speed_wan": -1},
        {"expected_speed_wan": 100_001},
        {"expected_speed_wan2": 1000},
        {"unknown": 1},
    ):
        response = await _send(
            hass,
            hass_ws_client,
            {
                "type": "network_plus/save_settings",
                "entry_id": setup_admin_entry.entry_id,
                "settings": settings,
            },
        )
        assert response["error"]["code"] == "invalid_format", settings
    assert setup_admin_entry.options == {}


async def test_settings_unknown_console(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """A console that is not loaded or not there has no settings."""
    for message in (
        {"type": "network_plus/settings", "entry_id": "nope"},
        {"type": "network_plus/save_settings", "entry_id": "nope", "settings": {}},
    ):
        response = await _send(hass, hass_ws_client, message)
        assert response["error"]["code"] == "not_found"


async def test_settings_need_admin(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_access_token: str,
) -> None:
    """Only administrators read or change the settings."""
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id(
        {"type": "network_plus/settings", "entry_id": setup_admin_entry.entry_id}
    )
    assert (await client.receive_json())["error"]["code"] == "unauthorized"


async def test_save_applies_without_reload(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Settings without a sensor of their own apply at once, the console stays loaded."""

    from custom_components.network_plus.stability import Phase

    runtime = setup_admin_entry.runtime_data
    now = dt_util.utcnow()
    runtime.stability.unstable["WAN"] = Phase(now - timedelta(minutes=5), 3, now)
    events: list[str] = []
    runtime.coordinator.async_add_event_listener(lambda event: events.append(event.type))
    response = await _send(
        hass,
        hass_ws_client,
        {
            "type": "network_plus/save_settings",
            "entry_id": setup_admin_entry.entry_id,
            "settings": {"history_days": 30, "unstable_outages": 0},
        },
    )
    assert response["success"], response
    assert setup_admin_entry.runtime_data is runtime
    assert runtime.history.days == 30
    # The detection switched off ends the unstable uplink at once
    assert runtime.stability.unstable == {}
    assert events == ["uplink_stable"]


async def test_time_a_glass_break_shows_applies_at_once(
    hass: HomeAssistant,
    console: FakeConsole,
    config_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """A shorter time ends a glass break that shows, without a reload."""
    console.add_protect()
    console.protect_sensors = [
        glass_break_sensor(last_break=dt_util.utcnow() - timedelta(minutes=3))
    ]
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    runtime = config_entry.runtime_data
    assert hass.states.is_state("binary_sensor.window_glass_break", "on")
    response = await _send(
        hass,
        hass_ws_client,
        {
            "type": "network_plus/save_settings",
            "entry_id": config_entry.entry_id,
            "settings": {"glass_break_minutes": 1},
        },
    )
    assert response["success"], response
    assert config_entry.runtime_data is runtime
    assert hass.states.is_state("binary_sensor.window_glass_break", "off")
