"""Tests for the page: its WebSocket command, the panel and the shipped script."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import WebSocketGenerator

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, DATA_PANELS
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.network_plus.api import NetworkError
from custom_components.network_plus.const import DOMAIN, PANEL_URL_PATH, PROTECT_MAX_AGE
from custom_components.network_plus.frontend import DATA_CARD

from .conftest import (
    ADMIN_DATA,
    ENTRY_DATA,
    MAC,
    FakeConsole,
    gateway,
    glass_break_sensor,
    lte_device,
)

PACKAGE = Path(__file__).resolve().parent.parent / "custom_components" / "network_plus"
PANEL = PACKAGE / "frontend" / "network-plus-panel.js"


async def test_overview(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """The page gets the consoles, the uplinks now, the LTE backup and the history."""
    hass.config_entries.async_update_entry(setup_admin_entry, options={"expected_speed_wan": 2500})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "network_plus/overview"})
    result = (await client.receive_json())["result"]
    assert result["consoles"] == [
        {"entry_id": setup_admin_entry.entry_id, "title": "Gateway", "loaded": True}
    ]
    console = result["console"]
    assert (console["title"], console["active"], console["primary"]) == ("Gateway", "WAN", "WAN")
    assert console["admin"] is True
    assert console["backup_enforced"] is False
    assert console["gateway"] == {"model": "UDMPRO", "version": "4.0.0"}
    cable, lte = console["uplinks"]
    assert cable["key"] == "WAN"
    assert (cable["link_speed"], cable["full_duplex"], cable["expected_speed"]) == (
        2500,
        True,
        2500,
    )
    assert (cable["latency"], cable["ipv4"]) == (14, "198.51.100.7")
    assert lte["key"] == "WAN_LTE_FAILOVER" and lte["expected_speed"] is None
    assert cable["status_stale"] is False and lte["status_stale"] is False
    assert cable["unstable"] is None and console["internet_lost_since"] is None
    assert console["stable_after_minutes"] == 60
    assert console["lte"][0]["name"] == "LTE backup"
    assert console["lte"][0]["limit_bytes"] == 8_000_000_000
    assert console["speedtest_running"] is False
    assert console["remote"] == [
        {
            "name": "Phone",
            "type": "TELEPORT",
            "since": "2023-11-14T22:13:20+00:00",
            "down_bytes": 3_000_000,
            "up_bytes": 200_000,
            "network": "Default",
        }
    ]
    assert console["known_remote"] == [
        {
            "name": "Phone",
            "type": "TELEPORT",
            "last_seen": "2023-11-14T22:23:20+00:00",
            "connected": True,
            "network": "Default",
        },
        {
            "name": "Old tablet",
            "type": "TELEPORT",
            "last_seen": "2023-07-22T04:26:40+00:00",
            "connected": False,
            "network": "Default",
        },
    ]
    assert console["networks"] == [
        {
            "id": "net-lan",
            "name": "Default",
            "internet": True,
            "clients": 1,
            "uplinks": {"WAN": True, "WAN_LTE_FAILOVER": True},
        },
        {
            "id": "net-guest",
            "name": "Guest",
            "internet": True,
            "clients": 1,
            "uplinks": {"WAN": True, "WAN_LTE_FAILOVER": False},
        },
    ]
    # Without UniFi Protect
    assert console["protect"] is None
    assert set(console["history"]) == {
        "days",
        "events",
        "speedtests",
        "drills",
        "sessions",
        "actions",
    }
    # Asked for by its ID, the same console
    await client.send_json_auto_id(
        {"type": "network_plus/overview", "entry_id": setup_admin_entry.entry_id}
    )
    assert (await client.receive_json())["result"]["console"]["title"] == "Gateway"


async def test_overview_protect(
    hass: HomeAssistant,
    console: FakeConsole,
    config_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """The alarm's devices of UniFi Protect, without the modem's identifiers."""
    broke = dt_util.utcnow().replace(microsecond=0)
    console.add_protect()
    console.protect_sensors = [glass_break_sensor(last_break=broke)]
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "network_plus/overview"})
    protect = (await client.receive_json())["result"]["console"]["protect"]
    assert protect == {
        "alarm": {"has_key": False, "profiles": None, "changes": []},
        "gateways": [
            {
                "name": "Alarm gateway",
                "model": "SuperLink Gateway",
                "version": "1.0.0",
                "online": True,
                "id": "ls-1",
                "test": None,
                "testing": False,
                "entities": {
                    "run_test": None,
                    "test_result": None,
                    "last_test": None,
                    "battery": "sensor.alarm_gateway_battery",
                },
                "has_battery": True,
                "has_lte": True,
                "battery": 80,
                "charging": True,
                "power_source": "poe",
                "signal": 60,
                "rsrp": -95,
            }
        ],
        "sensors": [
            {
                "name": "Window",
                "model": "SuperLink Glass Break",
                "version": "1.0.0",
                "online": True,
                "id": "s-1",
                "kind": "glass_break",
                "mount": None,
                "battery": None,
                "battery_low": None,
                "opened": None,
                "opened_at": None,
                "motion": None,
                "motion_at": None,
                "leak_at": None,
                "tampered_at": None,
                "alarm_at": None,
                "glass_break": {"detected": True, "breaks": [broke.isoformat()]},
                "air": None,
            }
        ],
    }


async def test_overview_drops_old_alarm_values(
    hass: HomeAssistant,
    console: FakeConsole,
    config_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    freezer: FrozenDateTimeFactory,
) -> None:
    """With Protect out of reach the alarm's last values do not pass for current ones."""
    console.add_protect()
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    console.protect_error = NetworkError("down")
    freezer.tick(PROTECT_MAX_AGE)
    await config_entry.runtime_data.protect.async_refresh()
    await client.send_json_auto_id({"type": "network_plus/overview"})
    shown = (await client.receive_json())["result"]["console"]
    assert shown["protect"] is None
    assert shown["uplinks"]


async def test_overview_unknown_unloaded_and_none(
    hass: HomeAssistant,
    console: FakeConsole,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """An unknown console is an error, an unloaded one has no state, without any nothing."""
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "network_plus/overview", "entry_id": "nope"})
    response = await client.receive_json()
    assert response["error"]["code"] == "not_found"
    # Unknown LTE limit and remote clients pass as None
    console.clients_error = Exception("no")
    await hass.config_entries.async_unload(setup_entry.entry_id)
    await hass.async_block_till_done()
    await client.send_json_auto_id({"type": "network_plus/overview"})
    result = (await client.receive_json())["result"]
    assert result["consoles"][0]["loaded"] is False
    assert result["console"] is None
    await hass.config_entries.async_remove(setup_entry.entry_id)
    await hass.async_block_till_done()
    await client.send_json_auto_id({"type": "network_plus/overview"})
    assert (await client.receive_json())["result"] == {"consoles": [], "console": None}
    # The version has its own command, so the page keeps its last line on an error
    await client.send_json_auto_id({"type": "network_plus/about"})
    assert (await client.receive_json())["result"] == {"version": _version()}


async def test_overview_without_clients_and_lte_limit(
    hass: HomeAssistant,
    console: FakeConsole,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Remote clients the console does not tell are None; so is a limit that is off."""
    console.clients_error = NetworkError("no")
    console.devices[2] = lte_device(limit=False)
    await setup_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "network_plus/overview"})
    console_state = (await client.receive_json())["result"]["console"]
    assert console_state["remote"] is None
    # Known clients from the history alone; a network the console does not list has no name
    assert console_state["known_remote"][0]["name"] == "Old tablet"
    assert console_state["lte"][0]["limit_bytes"] is None
    assert console_state["lte"][0]["period_start"] is None
    # Without clients the networks are there, their clients unknown
    assert [n["clients"] for n in console_state["networks"]] == [None, None]


async def test_overview_is_for_admins(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_access_token: str,
) -> None:
    """Other users get nothing: the page names addresses and remote clients."""
    client = await hass_ws_client(hass, hass_read_only_access_token)
    for command in ("network_plus/overview", "network_plus/about"):
        await client.send_json_auto_id({"type": command})
        assert (await client.receive_json())["error"]["code"] == "unauthorized"


async def test_panel_stays_through_a_reload_and_goes_with_the_last_console(
    hass: HomeAssistant, console: FakeConsole
) -> None:
    """The page is in the sidebar for administrators while a console is set up."""
    console.devices.append({**gateway(), "mac": "02:00:00:00:00:09"})
    first = MockConfigEntry(domain=DOMAIN, title="Gateway", unique_id=MAC, data=ENTRY_DATA)
    second = MockConfigEntry(
        domain=DOMAIN,
        title="Other",
        unique_id="02:00:00:00:00:09",
        data={**ENTRY_DATA, **ADMIN_DATA},
    )
    for entry in (first, second):
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    panel = hass.data[DATA_PANELS][PANEL_URL_PATH]
    assert panel.require_admin is True
    assert panel.config["_panel_custom"]["name"] == "network-plus-panel"
    assert panel.config["_panel_custom"]["handle_safe_area"] is True
    digest = hashlib.sha256(PANEL.read_bytes()).hexdigest()[:12]
    assert panel.config["_panel_custom"]["module_url"].endswith(f"?v={digest}")
    await hass.config_entries.async_reload(first.entry_id)
    await hass.async_block_till_done()
    assert hass.data[DATA_PANELS][PANEL_URL_PATH] is panel
    await hass.config_entries.async_remove(first.entry_id)
    await hass.async_block_till_done()
    assert PANEL_URL_PATH in hass.data[DATA_PANELS]
    await hass.config_entries.async_remove(second.entry_id)
    await hass.async_block_till_done()
    assert PANEL_URL_PATH not in hass.data[DATA_PANELS]


async def test_card_is_loaded_until_the_last_console_goes(
    hass: HomeAssistant, console: FakeConsole
) -> None:
    """The card's script is loaded once and no longer after the last console is removed."""
    loaded: set[str] = set()
    hass.data[DATA_EXTRA_MODULE_URL] = loaded  # type: ignore[assignment]
    console.devices.append({**gateway(), "mac": "02:00:00:00:00:09"})
    first = MockConfigEntry(domain=DOMAIN, title="Gateway", unique_id=MAC, data=ENTRY_DATA)
    second = MockConfigEntry(
        domain=DOMAIN, title="Other", unique_id="02:00:00:00:00:09", data=ENTRY_DATA
    )
    for entry in (first, second):
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    url = hass.data[DATA_CARD]
    assert loaded == {url}
    await hass.config_entries.async_remove(first.entry_id)
    await hass.async_block_till_done()
    assert loaded == {url}
    await hass.config_entries.async_remove(second.entry_id)
    await hass.async_block_till_done()
    assert loaded == set()
    # A console added again loads it again
    again = MockConfigEntry(domain=DOMAIN, title="Gateway", unique_id=MAC, data=ENTRY_DATA)
    again.add_to_hass(hass)
    assert await hass.config_entries.async_setup(again.entry_id)
    await hass.async_block_till_done()
    assert loaded == {url}


def _version() -> str:
    return str(json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["version"])


def test_panel_script() -> None:
    """The script defines the element and asks the command; the version comes from there."""
    code = PANEL.read_text(encoding="utf-8")
    assert 'customElements.define("network-plus-panel"' in code
    assert "`${DOMAIN}/overview`" in code and "`${DOMAIN}/about`" in code
    assert 'const DOMAIN = "network_plus"' in code
    # manifest.json is the one place of the version
    assert re.search(r"\d+\.\d+\.\d+", code.replace("@mdi/js", "")) is None
    # Everything comes from Home Assistant: no requests of its own
    assert "fetch(" not in code and "http" not in code.replace("https://github.com", "")


def _language_keys(code: str, language: str) -> list[str]:
    """The keys of one language of the texts, in order, each as often as it is written."""
    start = code.index(f"\n    {language}: {{\n")
    end = code.index("\n    },", start)
    return re.findall(r'(?:^|", |\{ )\s*([A-Za-z_][A-Za-z0-9_]*): "', code[start:end], re.MULTILINE)


def test_texts_have_each_key_once_in_both_languages() -> None:
    """A key written twice silently takes the later text; both languages have the same keys."""
    code = PANEL.read_text(encoding="utf-8")
    english = _language_keys(code, "en")
    german = _language_keys(code, "de")
    assert len(english) > 100
    for keys in (english, german):
        twice = sorted({k for k in keys if keys.count(k) > 1})
        assert not twice, twice
    assert set(english) == set(german)
    # Every text the page asks for is there
    asked = set(re.findall(r'_t\("([A-Za-z_]+)"', code))
    assert asked <= set(english), sorted(asked - set(english))


async def test_overview_unstable(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """An unstable uplink comes with since when and its outages."""
    from datetime import UTC, datetime

    from custom_components.network_plus.stability import Phase

    since = datetime(2026, 1, 1, tzinfo=UTC)
    setup_admin_entry.runtime_data.stability.unstable["WAN"] = Phase(since, 3, since)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "network_plus/overview"})
    cable = (await client.receive_json())["result"]["console"]["uplinks"][0]
    assert cable["unstable"] == {"since": "2026-01-01T00:00:00+00:00", "outages": 3}


async def test_start_backup_speedtest(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    console: FakeConsole,
) -> None:
    """The page starts the speed test over the backup and follows its steps in the overview."""
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": "network_plus/start_backup_speedtest", "entry_id": setup_admin_entry.entry_id}
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    await client.send_json_auto_id({"type": "network_plus/overview"})
    test = (await client.receive_json())["result"]["console"]["backup_test"]
    assert test["speedtest"] is True and test["ended_at"] is None
    # A second start is refused with the message of the button
    await client.send_json_auto_id(
        {"type": "network_plus/start_backup_speedtest", "entry_id": setup_admin_entry.entry_id}
    )
    error = (await client.receive_json())["error"]
    assert error["code"] == "refused" and "in progress" in error["message"]
    await setup_admin_entry.runtime_data.coordinator.async_stop_backup_speedtest()
    await client.send_json_auto_id(
        {"type": "network_plus/start_backup_speedtest", "entry_id": "nope"}
    )
    assert (await client.receive_json())["error"]["code"] == "not_found"
