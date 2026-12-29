"""Tests for the UP-AirQuality sensors of UniFi Protect."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Generator
from datetime import timedelta
import json
import struct
from typing import Any
from unittest.mock import patch
import zlib

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, MockUser, async_fire_time_changed
from pytest_homeassistant.typing import WebSocketGenerator

from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.network_plus.api import (
    NetworkAuthError,
    NetworkError,
    NetworkPermissionError,
    NetworkServerError,
)
from custom_components.network_plus.const import (
    CONF_AIR_CONTROLS,
    CONF_AIR_INTERVAL,
    DOMAIN,
    PROTECT_MAX_AGE,
    PROTECT_PREFIX,
)
from custom_components.network_plus.diagnostics import async_get_config_entry_diagnostics
from custom_components.network_plus.protect_updates import MAX_INFLATED, decode_update, merge

from .conftest import AIR_MAC, FakeConsole, air_sensor, protect_packet

CO2 = "sensor.study_co2"
PM25 = "sensor.study_pm2_5"
VAPE = "binary_sensor.study_vape_detected"
CO2_ZONE = "binary_sensor.study_co2_outside_safe_zone"
UPDATE = "binary_sensor.study_firmware_update_available"
CONNECTION = "binary_sensor.gateway_protect_connection"
BRIGHTNESS = "number.study_led_brightness"
LED_METRIC = "select.study_led_metric"
NIGHT_MODE = "switch.study_night_mode"
CO2_EVENTS = "switch.study_co2_events"
CO2_HIGH = "number.study_co2_high_threshold"


@pytest.fixture(autouse=True)
def quick() -> Generator[None]:
    """Neither wait between two writes nor before the websocket connects again."""
    base = "custom_components.network_plus.protect_coordinator"
    with (
        patch(f"{base}.PROTECT_WRITE_GAP", 0),
        patch(f"{base}.RECONNECT_MIN", 0),
        patch(f"{base}.PROTECT_RECONNECT_MAX", 0),
    ):
        yield


@pytest.fixture
async def air_entry(
    hass: HomeAssistant,
    # The clock stands before the timers of the setup are set
    freezer: FrozenDateTimeFactory,
    console: FakeConsole,
    config_entry: MockConfigEntry,
) -> MockConfigEntry:
    """Set up the integration with an air quality sensor, read-only."""
    return await _setup(hass, console, config_entry)


@pytest.fixture
async def control_entry(
    hass: HomeAssistant,
    # The clock stands before the timers of the setup are set
    freezer: FrozenDateTimeFactory,
    console: FakeConsole,
    admin_entry: MockConfigEntry,
) -> MockConfigEntry:
    """Set up the integration with an air quality sensor and its controls."""
    admin_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(admin_entry, options={CONF_AIR_CONTROLS: True})
    return await _setup(hass, console, admin_entry)


async def _setup(
    hass: HomeAssistant, console: FakeConsole, entry: MockConfigEntry
) -> MockConfigEntry:
    console.protect_error = None
    console.protect_sensors = [air_sensor()]
    if hass.config_entries.async_get_entry(entry.entry_id) is None:
        entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.protect.async_refresh()
    await hass.async_block_till_done()


async def _wait(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def _until(condition: Callable[[], bool]) -> None:
    """Let the background tasks run until ``condition`` holds."""
    for _ in range(1000):
        if condition():
            return
        await asyncio.sleep(0)
    pytest.fail("did not happen")


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


def _air(**readings: Any) -> dict[str, Any]:
    return {"airQuality": readings}


async def test_entities(hass: HomeAssistant, air_entry: MockConfigEntry) -> None:
    """The readings come with unit, class and rating; without the opt-in there are no controls."""
    co2 = hass.states.get(CO2)
    assert co2 is not None
    assert co2.state == "655"
    assert co2.attributes["status"] == "good"
    assert co2.attributes["unit_of_measurement"] == "ppm"
    assert co2.attributes["device_class"] == "carbon_dioxide"
    assert co2.attributes["state_class"] == "measurement"
    assert _state(hass, PM25) == "4.59"
    assert _state(hass, "sensor.study_vape_index") == "0"
    assert _state(hass, "sensor.study_firmware_version") == "1.0.0"
    assert _state(hass, VAPE) == STATE_OFF
    assert _state(hass, UPDATE) == STATE_OFF
    assert _state(hass, CONNECTION) == STATE_ON
    zone = hass.states.get(CO2_ZONE)
    assert zone is not None
    assert zone.state == STATE_OFF
    assert (zone.attributes["low"], zone.attributes["high"]) == (None, 1000)
    # No safe zone set for it
    assert hass.states.get("binary_sensor.study_pm2_5_outside_safe_zone") is None
    for entity_id in (BRIGHTNESS, LED_METRIC, NIGHT_MODE, CO2_EVENTS):
        assert hass.states.get(entity_id) is None


async def test_updates_are_followed(
    hass: HomeAssistant,
    air_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A pushed value shows at once, the next one of the reading after the interval."""
    await console.push_protect(hass, protect_packet(_air(co2={"value": 700})))
    assert _state(hass, CO2) == "700"
    await console.push_protect(
        hass, protect_packet(_air(co2={"value": 1500, "status": "poor"}, pm2p5={"value": 5}))
    )
    held = hass.states.get(CO2)
    assert held is not None
    assert held.state == "700"
    # The rating, the safe zone and another reading do not wait
    assert held.attributes["status"] == "poor"
    assert _state(hass, CO2_ZONE) == STATE_ON
    assert _state(hass, PM25) == "5"
    await console.push_protect(hass, protect_packet(_air(co2={"value": 1600})))
    # What the polls in between answer
    console.protect_sensors = [air_sensor(airQuality={"co2": {"value": 1600}})]
    await _wait(hass, freezer, 61)
    assert _state(hass, CO2) == "1600"
    # Nothing new within the interval: the next value is taken at once
    await _wait(hass, freezer, 61)
    await console.push_protect(hass, protect_packet(_air(co2={"value": 900})))
    assert _state(hass, CO2) == "900"


async def test_no_interval(
    hass: HomeAssistant, air_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """With 0 every change shows."""
    hass.config_entries.async_update_entry(air_entry, options={CONF_AIR_INTERVAL: 0})
    for value in (700, 710, 720):
        await console.push_protect(hass, protect_packet(_air(co2={"value": value})))
        assert _state(hass, CO2) == str(value)


async def test_reading_switched_off(
    hass: HomeAssistant, air_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Without its events Protect sends no value: unknown at once, not the last one."""
    await console.push_protect(hass, protect_packet(_air(co2={"value": 700})))
    off = {"value": None, "status": "unknown"}
    await console.push_protect(hass, protect_packet(_air(co2=off, vape=off)))
    for entity_id in (CO2, CO2_ZONE, VAPE):
        assert _state(hass, entity_id) == STATE_UNKNOWN
    await console.push_protect(hass, protect_packet(_air(co2={"value": 710})))
    assert _state(hass, CO2) == "710"


@pytest.mark.parametrize(
    ("vape", "state"),
    [
        ({"value": 80, "status": "detected"}, STATE_ON),
        ({"value": 80, "status": "safe"}, STATE_OFF),
        ({"value": 80, "status": None}, STATE_UNKNOWN),
        ({"value": 80, "status": "unknown"}, STATE_UNKNOWN),
    ],
)
async def test_vape(
    hass: HomeAssistant,
    air_entry: MockConfigEntry,
    console: FakeConsole,
    vape: dict[str, Any],
    state: str,
) -> None:
    """Protect's rating tells whether somebody vapes."""
    await console.push_protect(hass, protect_packet(_air(vape=vape)))
    assert _state(hass, VAPE) == state


async def test_safe_zone_comes_and_goes(
    hass: HomeAssistant, air_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The entity follows the safe zone set in Protect."""

    def limits(low: float | None, high: float | None) -> bytes:
        settings = {"co2Settings": {"lowThreshold": low, "highThreshold": high}}
        return protect_packet({"airQualitySettings": settings})

    await console.push_protect(hass, limits(None, None))
    assert hass.states.get(CO2_ZONE) is None
    assert er.async_get(hass).async_get(CO2_ZONE) is None
    await console.push_protect(hass, limits(700, None))
    assert _state(hass, CO2_ZONE) == STATE_ON
    # A reading the sensor did not report before
    await console.push_protect(hass, protect_packet(_air(voc={"value": 107, "status": "good"})))
    voc = hass.states.get("sensor.study_voc_index")
    assert voc is not None
    assert voc.state == "107"
    assert voc.attributes["unit_of_measurement"] == "idx"


@pytest.mark.parametrize(
    "changes", [{"fwUpdateState": "available"}, {"latestFirmwareVersion": "2"}]
)
async def test_firmware_update(
    hass: HomeAssistant, air_entry: MockConfigEntry, console: FakeConsole, changes: dict[str, Any]
) -> None:
    """An update shows by Protect's state or by a newer version."""
    await console.push_protect(hass, protect_packet(changes))
    assert _state(hass, UPDATE) == STATE_ON


async def test_name_version_and_connection(
    hass: HomeAssistant, air_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A renamed or updated sensor keeps its entities; one out of reach is unavailable."""
    await console.push_protect(hass, protect_packet({"name": "Office", "firmwareVersion": "2.0"}))
    device = _device(hass, air_entry)
    assert device is not None
    assert (device.name, device.sw_version) == ("Office", "2.0")
    assert _state(hass, CO2) == "655"
    await console.push_protect(hass, protect_packet({"isConnected": False}))
    assert _state(hass, CO2) == STATE_UNAVAILABLE


def _device(hass: HomeAssistant, entry: MockConfigEntry) -> dr.DeviceEntry | None:
    return dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, f"{PROTECT_PREFIX}{AIR_MAC}"), entry.entry_id
    )


async def test_equal_names(
    hass: HomeAssistant, air_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Two sensors of one name are told apart by the end of the MAC; odd objects are left out."""
    second = air_sensor(id="air-2", mac="02A1B2C3D4F2")
    console.protect_sensors = [air_sensor(), second, air_sensor(id=None), air_sensor(mac="")]
    await _poll(hass, air_entry)
    sensors = air_entry.runtime_data.protect.data.air
    assert [s.name for s in sensors.values()] == ["Study (c3d4f1)", "Study (c3d4f2)"]


async def test_reading_gone_for_a_while_keeps_its_entity_id(
    hass: HomeAssistant, air_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A renamed reading that Protect leaves out for a while comes back under its name."""
    registry = er.async_get(hass)
    registry.async_update_entity(CO2, new_entity_id="sensor.desk_co2", name="Desk")
    await hass.async_block_till_done()
    protect = air_entry.runtime_data.protect
    console.protect_sensors = [{**air_sensor(), "airQuality": {}}]
    await protect.async_refresh()
    await hass.async_block_till_done()
    console.protect_sensors = [air_sensor()]
    await protect.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, "sensor.desk_co2") == "655"
    entity = registry.async_get("sensor.desk_co2")
    assert entity is not None
    assert entity.name == "Desk"


async def test_sensor_removed_from_protect(
    hass: HomeAssistant, air_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The device goes once two reads lack it, and comes back when Protect has it again."""
    console.protect_sensors = []
    await _poll(hass, air_entry)
    assert _device(hass, air_entry) is not None
    assert _state(hass, CO2) == STATE_UNAVAILABLE
    # Back in the next answer: nothing happened
    console.protect_sensors = [air_sensor()]
    await _poll(hass, air_entry)
    assert _state(hass, CO2) == "655"
    console.protect_sensors = []
    await _poll(hass, air_entry)
    await _poll(hass, air_entry)
    assert _device(hass, air_entry) is None
    assert hass.states.get(CO2) is None
    console.protect_sensors = [air_sensor()]
    await _poll(hass, air_entry)
    assert _state(hass, CO2) == "655"


async def test_added_and_removed_are_read_again(
    hass: HomeAssistant,
    air_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Only a new or removed air quality sensor and a change of the alarm need a new read."""

    async def reads(packet: bytes) -> int:
        await _wait(hass, freezer, 11)
        before = console.protect_calls
        await console.push_protect(hass, packet)
        return console.protect_calls - before

    assert await reads(protect_packet({"type": "UP-AirQuality"}, action="add", ident="new")) == 1
    assert await reads(protect_packet({}, action="add", ident="new")) == 1
    assert await reads(protect_packet({}, action="remove")) == 1
    assert await reads(protect_packet({"type": "Other"}, action="add", ident="new")) == 0
    assert await reads(protect_packet({"type": "armed"}, action="add", model="event")) == 1
    assert await reads(protect_packet({"type": "motion"}, action="add", model="event")) == 0
    assert await reads(protect_packet({"type": "armed"}, model="event")) == 0
    assert await reads(protect_packet({}, action="remove", ident="other")) == 0
    assert await reads(protect_packet({"name": "x"}, ident="other")) == 0
    assert await reads(protect_packet({"name": "x"}, model="camera")) == 0
    assert await reads(protect_packet([])) == 0
    assert await reads(b"junk") == 0
    assert _state(hass, CO2) == "655"


async def test_update_during_a_read(
    hass: HomeAssistant, air_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """An update that comes while a read is on its way is newer than its answer."""
    console.protect_gate = asyncio.Event()
    read = hass.async_create_task(air_entry.runtime_data.protect.async_refresh())
    await asyncio.sleep(0)
    console.protect_packets.put_nowait(protect_packet(_air(co2={"value": 800})))
    await _until(lambda: _state(hass, CO2) == "800")
    console.protect_gate.set()
    await read
    assert air_entry.runtime_data.protect.data.air[AIR_MAC].readings["co2"].value == 800


async def test_connection(
    hass: HomeAssistant,
    air_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Off only when Protect does not answer; a rejected login says nothing about it."""
    console.protect_error = NetworkAuthError("HTTP 401")
    await _poll(hass, air_entry)
    assert _state(hass, CONNECTION) == STATE_ON
    console.protect_error = NetworkServerError("HTTP 502")
    await _poll(hass, air_entry)
    assert _state(hass, CONNECTION) == STATE_OFF
    assert _state(hass, CO2) == "655"
    freezer.tick(PROTECT_MAX_AGE)
    await _poll(hass, air_entry)
    assert _state(hass, CO2) == STATE_UNAVAILABLE
    # An update does not bring old values back
    await console.push_protect(hass, protect_packet(_air(co2={"value": 800})))
    assert _state(hass, CO2) == STATE_UNAVAILABLE
    console.protect_error = None
    await _poll(hass, air_entry)
    assert _state(hass, CONNECTION) == STATE_ON
    # Down at the next start: the sensor tells instead of missing
    console.protect_error = NetworkServerError("HTTP 502")
    assert await hass.config_entries.async_reload(air_entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, CONNECTION) == STATE_OFF


async def test_without_protect(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    """A console without Protect gets no connection sensor."""
    assert hass.states.get(CONNECTION) is None


async def test_websocket_connects_again(
    hass: HomeAssistant,
    air_entry: MockConfigEntry,
    console: FakeConsole,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Whatever ends the connection, the updates are followed again."""
    for calls, end in enumerate((None, NetworkError("gone"), RuntimeError("odd")), start=2):
        await console.push_protect(hass, end)
        await _until(lambda calls=calls: console.protect_listen_calls >= calls)
    assert "Unexpected error while handling an update" in caplog.text
    await console.push_protect(hass, protect_packet(_air(co2={"value": 700})))
    assert _state(hass, CO2) == "700"
    await console.push_protect(hass, None)
    await _until(lambda: console.protect_listen_calls >= 5)


async def test_websocket_login_rejected(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry
) -> None:
    """A rejected login is tried again after the long wait, and then followed."""
    console.protect_listen_error = NetworkAuthError("rejected")
    with patch("custom_components.network_plus.protect_coordinator.RECONNECT_MAX", 0):
        await _setup(hass, console, config_entry)
        await _until(lambda: console.protect_listen_calls >= 2)
        console.protect_listen_error = None
        calls = console.protect_listen_calls
        await _until(lambda: console.protect_listen_calls > calls)
    await console.push_protect(hass, protect_packet(_air(co2={"value": 700})))
    assert _state(hass, CO2) == "700"


@pytest.mark.parametrize(
    ("domain", "service", "entity_id", "data", "changes", "state"),
    [
        ("number", "set_value", BRIGHTNESS, {"value": 70}, {"ringLedBrightness": 70}, "70"),
        (
            "number",
            "set_value",
            "number.study_vape_sensitivity",
            {"value": 60},
            {"vapeSensitivitySettings": {"sensitivity": 60}},
            "60",
        ),
        ("select", "select_option", LED_METRIC, {"option": "co2"}, {"ringLedMetric": 0}, "co2"),
        ("switch", "turn_on", NIGHT_MODE, {}, {"nightModeEnabled": True}, STATE_ON),
        (
            "switch",
            "turn_off",
            CO2_EVENTS,
            {},
            {"co2Settings": {"isEnabled": False}},
            STATE_OFF,
        ),
    ],
)
async def test_controls(
    hass: HomeAssistant,
    control_entry: MockConfigEntry,
    console: FakeConsole,
    domain: str,
    service: str,
    entity_id: str,
    data: dict[str, Any],
    changes: dict[str, Any],
    state: str,
) -> None:
    """A control writes the changed field alone and shows the new setting."""
    await hass.services.async_call(
        domain, service, {ATTR_ENTITY_ID: entity_id, **data}, blocking=True
    )
    assert console.protect_changes == [("air-1", {"airQualitySettings": changes})]
    assert _state(hass, entity_id) == state
    # The activity log names the sensor, the control and its new value
    (action,) = control_entry.runtime_data.history.actions
    assert (action["action"], action["result"]) == ("change_sensor", "done")
    assert action["target"] and action["setting"]
    while isinstance(changes, dict):
        (changes,) = changes.values()
    assert action["value"] == changes


async def test_status_light(
    hass: HomeAssistant, control_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The status light is no air quality setting."""
    await hass.services.async_call(
        "switch", "turn_off", {ATTR_ENTITY_ID: "switch.study_status_light"}, blocking=True
    )
    assert console.protect_changes == [("air-1", {"ledSettings": {"isEnabled": False}})]


async def test_thresholds(
    hass: HomeAssistant, control_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The thresholds are deactivated at first; an end that is not set is unknown."""
    registry = er.async_get(hass)
    for entity_id in (CO2_HIGH, "number.study_co2_low_threshold"):
        assert (item := registry.async_get(entity_id)) is not None
        assert item.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        registry.async_update_entity(entity_id, disabled_by=None)
    assert await hass.config_entries.async_reload(control_entry.entry_id)
    await hass.async_block_till_done()
    high = hass.states.get(CO2_HIGH)
    assert high is not None
    assert high.state == "1000"
    assert high.attributes["max"] == 40000
    assert high.attributes["unit_of_measurement"] == "ppm"
    assert _state(hass, "number.study_co2_low_threshold") == STATE_UNKNOWN
    await hass.services.async_call(
        "number", "set_value", {ATTR_ENTITY_ID: CO2_HIGH, "value": 600}, blocking=True
    )
    assert console.protect_changes == [
        ("air-1", {"airQualitySettings": {"co2Settings": {"highThreshold": 600}}})
    ]
    assert _state(hass, CO2_ZONE) == STATE_ON
    # The settings gone from the sensor's object: unknown, not an error
    console.protect_sensors = [air_sensor(airQualitySettings={})]
    await _poll(hass, control_entry)
    assert hass.states.get(CO2_HIGH) is None


async def test_controls_go_with_the_setting(
    hass: HomeAssistant,
    control_entry: MockConfigEntry,
    console: FakeConsole,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Switched off on the page, the controls leave the registry; the readings stay."""
    client = await hass_ws_client(hass)

    async def save(value: Any) -> dict[str, Any]:
        await client.send_json_auto_id(
            {
                "type": "network_plus/save_settings",
                "entry_id": control_entry.entry_id,
                "settings": {CONF_AIR_CONTROLS: value},
            }
        )
        response: dict[str, Any] = await client.receive_json()
        await hass.async_block_till_done()
        return response

    assert (await save(1))["error"]["code"] == "invalid_format"
    assert (await save(False))["result"]["switches"] == {
        CONF_AIR_CONTROLS: False,
        "clear_outage_notice": False,
    }
    registry = er.async_get(hass)
    for entity_id in (BRIGHTNESS, CO2_HIGH, LED_METRIC, NIGHT_MODE, CO2_EVENTS):
        assert registry.async_get(entity_id) is None
    assert registry.async_get("switch.gateway_enforce_backup_uplink") is not None
    assert _state(hass, CO2) == "655"


async def test_only_admins_change_settings(
    hass: HomeAssistant,
    control_entry: MockConfigEntry,
    console: FakeConsole,
    hass_read_only_user: MockUser,
    hass_admin_user: MockUser,
) -> None:
    """A user without administrator rights writes nothing to the console."""
    entity = {ATTR_ENTITY_ID: NIGHT_MODE}
    hass_read_only_user.mock_policy({"entities": {"all": True}})
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            "switch", "turn_on", entity, blocking=True, context=Context(hass_read_only_user.id)
        )
    assert console.protect_changes == []
    await hass.services.async_call(
        "switch", "turn_on", entity, blocking=True, context=Context(hass_admin_user.id)
    )
    assert len(console.protect_changes) == 1


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (NetworkPermissionError("HTTP 403"), "protect_not_allowed"),
        (NetworkAuthError("rejected"), "admin_login_rejected"),
        (NetworkServerError("HTTP 502"), "console_write_failed"),
    ],
)
async def test_failed_write(
    hass: HomeAssistant,
    control_entry: MockConfigEntry,
    console: FakeConsole,
    error: Exception,
    key: str,
) -> None:
    """A refused write is an error, and the old setting stays."""
    console.protect_write_error = error
    with pytest.raises(HomeAssistantError) as raised:
        await hass.services.async_call(
            "switch", "turn_on", {ATTR_ENTITY_ID: NIGHT_MODE}, blocking=True
        )
    assert raised.value.translation_key == key
    assert _state(hass, NIGHT_MODE) == STATE_OFF


async def test_newest_write_wins(
    hass: HomeAssistant, control_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Of several values that wait for one control only the last is written."""
    protect = control_entry.runtime_data.protect
    await asyncio.gather(
        *(protect.async_change_sensor("air-1", "a", {"value": value}) for value in (1, 2, 3)),
        protect.async_change_sensor("air-1", "b", {"value": 4}),
    )
    assert [changes["value"] for _, changes in console.protect_changes] == [3, 4]


async def test_no_write_without_admin(hass: HomeAssistant, air_entry: MockConfigEntry) -> None:
    """Without the admin features nothing can be written."""
    with pytest.raises(HomeAssistantError):
        await air_entry.runtime_data.protect.async_change_sensor("air-1", "a", {})


async def test_page_and_diagnostics(
    hass: HomeAssistant,
    air_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """The page gets values and safe zones; the diagnostics neither values nor names."""
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "network_plus/overview"})
    (sensor,) = (await client.receive_json())["result"]["console"]["protect"]["sensors"]
    assert sensor["name"] == "Study"
    assert sensor["online"] is True
    assert sensor["kind"] == "air"
    air = sensor["air"]
    assert air["readings"][0] == {
        "key": "co2",
        "value": 655,
        "unit": "ppm",
        "status": "good",
        "low": None,
        "high": 1000,
        "outside": False,
    }
    result = await async_get_config_entry_diagnostics(hass, air_entry)
    assert result["protect_connected"] is True
    (sensor,) = result["protect"]["air"]
    assert sensor["readings"]["co2"] == {"has_value": True, "status": "good", "safe_zone": True}
    text = json.dumps(result)
    for secret in ("Study", "655", AIR_MAC, "02A1B2C3D4F1"):
        assert secret not in text


def _frame(content: bytes, *, deflated: bool = False, kind: int = 1) -> bytes:
    return struct.pack(">BBBxI", 1, kind, deflated, len(content)) + content


@pytest.mark.parametrize(
    "packet",
    [
        b"",
        _frame(b"{}")[:-1],
        _frame(b"no zlib", deflated=True),
        _frame(zlib.compress(b" " * (MAX_INFLATED + 1)), deflated=True),
        _frame(b"{"),
    ],
)
def test_unreadable_packets(packet: bytes) -> None:
    """A broken packet is an error, also one that would fill the memory."""
    with pytest.raises(ValueError):
        decode_update(packet)


def test_packets_of_another_format() -> None:
    """Only JSON is read."""
    assert decode_update(_frame(b"x", kind=2)) is None
    action = _frame(b'{"modelKey": "sensor", "action": "remove", "id": "a"}')
    decoded = decode_update(action + _frame(b"x", kind=2))
    assert decoded is not None
    assert decoded[1] == {}


def test_merge() -> None:
    """Changes go in field by field and leave the object they apply to alone."""
    base = {"a": {"b": 1, "c": 2}, "d": 3}
    assert merge(base, {"a": {"b": 5}, "d": {"e": 1}}) == {"a": {"b": 5, "c": 2}, "d": {"e": 1}}
    assert base == {"a": {"b": 1, "c": 2}, "d": 3}
