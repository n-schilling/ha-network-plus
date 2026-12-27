"""Tests for the alarm's devices read from UniFi Protect."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import json
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.network_plus import async_remove_config_entry_device
from custom_components.network_plus.api import NetworkAuthError, NetworkError, NetworkServerError
from custom_components.network_plus.const import (
    CONF_GLASS_BREAK_MINUTES,
    DOMAIN,
    GLASS_BREAKS_KEPT,
    PROTECT_MAX_AGE,
    PROTECT_PREFIX,
    PROTECT_RETRY_INTERVAL,
)
from custom_components.network_plus.diagnostics import async_get_config_entry_diagnostics
from custom_components.network_plus.protect import parse_protect

from .conftest import (
    GLASS_BREAK_MAC,
    PROTECT_GATEWAY_MAC,
    PROTECT_GATEWAY_RAW,
    FakeConsole,
    glass_break_sensor,
    linkstation,
)

BATTERY = "sensor.alarm_gateway_battery"
SIGNAL = "sensor.alarm_gateway_lte_signal"
GLASS = "binary_sensor.window_glass_break"
UPLINK = "binary_sensor.gateway_cable"
NOW = datetime(2024, 1, 1, 12, tzinfo=UTC)
# The time a glass break shows without a setting
GLASS_BREAK_HOLD = timedelta(minutes=5)


@pytest.fixture
async def alarm_entry(
    hass: HomeAssistant,
    console: FakeConsole,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> MockConfigEntry:
    """Set up the integration with a console that runs UniFi Protect."""
    freezer.move_to(NOW)
    console.add_protect()
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.coordinator.async_refresh()
    await entry.runtime_data.protect.async_refresh()
    await hass.async_block_till_done()


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None
    return state.state


async def test_entities(hass: HomeAssistant, alarm_entry: MockConfigEntry) -> None:
    """The gateway's battery and signal and the glass-break sensor show up below the console."""
    battery = hass.states.get(BATTERY)
    assert battery is not None
    assert battery.state == "80"
    assert battery.attributes["charging"] is True
    assert battery.attributes["power_source"] == "poe"
    signal = hass.states.get(SIGNAL)
    assert signal is not None
    assert signal.state == "-95"
    assert signal.attributes["percent"] == 60
    assert "internet" not in signal.attributes
    glass = hass.states.get(GLASS)
    assert glass is not None
    assert glass.state == STATE_OFF
    assert glass.attributes["last_break"] is None
    device = _device(hass, alarm_entry, PROTECT_GATEWAY_MAC)
    assert device.via_device_id == alarm_entry.runtime_data.gateway_device_id
    assert device.model == "SuperLink Gateway"


async def test_glass_break_is_on_for_a_while(
    hass: HomeAssistant,
    alarm_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The time of a glass break turns the sensor on, and off again after the hold."""
    console.protect_sensors = [glass_break_sensor(last_break=NOW)]
    await _poll(hass, alarm_entry)
    assert _state(hass, GLASS) == STATE_ON
    freezer.move_to(NOW + GLASS_BREAK_HOLD - timedelta(seconds=1))
    await _poll(hass, alarm_entry)
    assert _state(hass, GLASS) == STATE_ON
    freezer.move_to(NOW + GLASS_BREAK_HOLD)
    await _poll(hass, alarm_entry)
    glass = hass.states.get(GLASS)
    assert glass is not None
    assert glass.state == STATE_OFF
    assert glass.attributes["last_break"] == NOW


async def test_glass_break_shows_as_long_as_set(
    hass: HomeAssistant,
    alarm_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The setting decides, also for a glass break from before a restart."""
    hass.config_entries.async_update_entry(alarm_entry, options={CONF_GLASS_BREAK_MINUTES: 60})
    console.protect_sensors = [glass_break_sensor(last_break=NOW)]
    await _poll(hass, alarm_entry)
    freezer.move_to(NOW + timedelta(minutes=59))
    assert await hass.config_entries.async_reload(alarm_entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, GLASS) == STATE_ON
    freezer.move_to(NOW + timedelta(minutes=60))
    await _poll(hass, alarm_entry)
    assert _state(hass, GLASS) == STATE_OFF


async def test_glass_break_stays_known_after_it_was_acknowledged(
    hass: HomeAssistant,
    alarm_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Protect drops the time then: the attribute keeps it, also over a restart."""
    console.protect_sensors = [glass_break_sensor(last_break=NOW)]
    await _poll(hass, alarm_entry)
    console.protect_sensors = [glass_break_sensor()]
    await _poll(hass, alarm_entry)
    # Acknowledged at once: it still shows for its five minutes
    assert _state(hass, GLASS) == STATE_ON
    first = NOW + timedelta(hours=3)
    freezer.tick(timedelta(hours=3))
    for _ in range(2):
        await _poll(hass, alarm_entry)
        glass = hass.states.get(GLASS)
        assert glass is not None
        assert glass.state == STATE_OFF
        assert glass.attributes["last_break"] == NOW
        assert await hass.config_entries.async_reload(alarm_entry.entry_id)
        await hass.async_block_till_done()
    # The next ones count as new, and only the newest are kept
    for minute in range(GLASS_BREAKS_KEPT):
        at = NOW + timedelta(hours=3, minutes=minute)
        console.protect_sensors = [glass_break_sensor(last_break=at)]
        await _poll(hass, alarm_entry)
        assert _state(hass, GLASS) == STATE_ON
        kept = alarm_entry.runtime_data.protect.glass_breaks[GLASS_BREAK_MAC]
        assert (kept[0], kept[-1]) == (NOW if minute < GLASS_BREAKS_KEPT - 1 else first, at)


async def test_glass_breaks_of_the_event_log(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Those Protect logged before are in the history, once, and set off nothing."""
    freezer.move_to(NOW)
    last = NOW - timedelta(minutes=30)

    def alarm(at: datetime, sensor: str = "s-1", kind: str = "glassBreak") -> dict[str, Any]:
        return {
            "start": int(at.timestamp() * 1000),
            "metadata": {"sensorId": {"text": sensor}, "alarmType": {"text": kind}},
        }

    console.add_protect()
    console.sensor_alarms = [
        alarm(last + timedelta(milliseconds=400)),
        alarm(NOW - timedelta(days=2)),
        alarm(NOW - timedelta(days=3), kind="tamper"),
        alarm(NOW - timedelta(days=4), sensor="gone"),
        {"start": 1},
    ]
    console.protect_sensors = [glass_break_sensor(last_break=last)]
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    breaks = config_entry.runtime_data.protect.glass_breaks[GLASS_BREAK_MAC]
    assert len(breaks) == 2
    assert breaks[0] == NOW - timedelta(days=2)
    assert _state(hass, GLASS) == STATE_OFF
    # Asked once per start; an unreadable log leaves what is kept
    await _poll(hass, config_entry)
    assert console.sensor_alarm_calls == 1
    console.sensor_alarms_error = NetworkServerError("HTTP 500")
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert console.sensor_alarm_calls == 2
    assert config_entry.runtime_data.protect.glass_breaks[GLASS_BREAK_MAC] == breaks


def test_full_battery_does_not_charge() -> None:
    """Protect goes on to say "charging" for a full battery."""
    raw = linkstation(battery=100)
    raw["power"]["battery"]["state"] = "full"
    assert parse_protect([raw], []).gateways[PROTECT_GATEWAY_MAC].charging is False


def test_every_sensor_is_listed() -> None:
    """The page lists all sensors by kind, also those without a device here."""
    base = {"type": "USL-Entry", "marketName": "Entry", "state": "CONNECTED"}
    door = {
        **base,
        "id": "e-1",
        "mac": "02A1B2C3D4F1",
        "name": "Front door",
        "mountType": "door",
        "isOpened": True,
        "openStatusChangedAt": 1_700_000_000_000,
        "batteryStatus": {"percentage": 90, "isLow": False},
    }
    leak = {**base, "id": "e-2", "mac": "02A1B2C3D4F2", "mountType": "leak", "isConnected": False}
    other = {**base, "id": "e-3", "mac": "02A1B2C3D4F3", "mountType": "none"}
    state = parse_protect([], [door, leak, other, glass_break_sensor(), {"mac": "02A1B2C3D4F4"}])
    listed = list(state.listed.values())
    assert [s.kind for s in listed] == ["contact", "leak", "other", "glass_break"]
    assert (listed[0].opened, listed[0].battery, listed[0].battery_low) == (True, 90, False)
    assert listed[0].opened_at == datetime.fromtimestamp(1_700_000_000, UTC)
    assert listed[1].online is False
    # Only the glass-break sensor has a device here
    assert list(state.devices) == [GLASS_BREAK_MAC]


async def test_glass_break_survives_a_restart(
    hass: HomeAssistant, alarm_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A glass break from right before a restart still shows after it."""
    console.protect_sensors = [glass_break_sensor(last_break=NOW - timedelta(minutes=1))]
    assert await hass.config_entries.async_reload(alarm_entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, GLASS) == STATE_ON


async def test_old_glass_break_does_not_count_after_a_restart(
    hass: HomeAssistant, alarm_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The first read has nothing to compare with: the age decides, in both directions."""
    for age in (GLASS_BREAK_HOLD, -GLASS_BREAK_HOLD):
        console.protect_sensors = [glass_break_sensor(last_break=NOW - age)]
        assert await hass.config_entries.async_reload(alarm_entry.entry_id)
        await hass.async_block_till_done()
        assert _state(hass, GLASS) == STATE_OFF


async def test_glass_break_during_a_gap_is_not_missed(
    hass: HomeAssistant,
    alarm_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A glass break from while Protect was not readable shows once it is, however late."""
    console.protect_error = NetworkServerError("HTTP 502")
    freezer.tick(timedelta(minutes=4))
    await _poll(hass, alarm_entry)
    assert _state(hass, GLASS) == STATE_UNAVAILABLE
    console.protect_sensors = [glass_break_sensor(last_break=NOW + timedelta(minutes=4))]
    freezer.tick(timedelta(minutes=30))
    console.protect_error = None
    await _poll(hass, alarm_entry)
    assert _state(hass, GLASS) == STATE_ON
    freezer.tick(GLASS_BREAK_HOLD)
    await _poll(hass, alarm_entry)
    assert _state(hass, GLASS) == STATE_OFF


@pytest.mark.parametrize("skew", [timedelta(hours=1), timedelta(hours=-1)])
async def test_glass_break_with_another_clock(
    hass: HomeAssistant,
    alarm_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
    skew: timedelta,
) -> None:
    """A console whose clock is off neither hides a glass break nor stretches it."""
    console.protect_sensors = [glass_break_sensor(last_break=NOW + skew)]
    await _poll(hass, alarm_entry)
    assert _state(hass, GLASS) == STATE_ON
    freezer.tick(GLASS_BREAK_HOLD)
    await _poll(hass, alarm_entry)
    assert _state(hass, GLASS) == STATE_OFF


async def test_glass_break_of_a_sensor_that_is_gone(
    hass: HomeAssistant,
    alarm_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A sensor torn down right after the glass broke still tells, then it is unavailable."""
    console.protect_sensors = [glass_break_sensor(online=False, last_break=NOW)]
    await _poll(hass, alarm_entry)
    assert _state(hass, GLASS) == STATE_ON
    freezer.tick(GLASS_BREAK_HOLD)
    await _poll(hass, alarm_entry)
    assert _state(hass, GLASS) == STATE_UNAVAILABLE


async def test_glass_break_switched_off_is_unknown(
    hass: HomeAssistant, alarm_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """With the detection off in Protect nobody listens: not "clear"."""
    console.protect_sensors = [glass_break_sensor(enabled=False)]
    await _poll(hass, alarm_entry)
    assert _state(hass, GLASS) == STATE_UNKNOWN


async def test_disconnected_devices_are_unavailable(
    hass: HomeAssistant, alarm_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The last values of a device Protect does not reach do not pass for current ones."""
    console.linkstations = [linkstation(online=False)]
    console.protect_sensors = [glass_break_sensor(online=False)]
    await _poll(hass, alarm_entry)
    for entity_id in (BATTERY, SIGNAL, GLASS):
        assert _state(hass, entity_id) == STATE_UNAVAILABLE


@pytest.mark.parametrize("error", [NetworkServerError("HTTP 502"), NetworkAuthError("HTTP 401")])
async def test_failed_reads_keep_the_values_only_briefly(
    hass: HomeAssistant,
    alarm_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
    error: Exception,
) -> None:
    """A Protect that restarts costs nothing at first, then only the alarm's entities."""
    console.protect_error = error
    freezer.tick(timedelta(minutes=1))
    await _poll(hass, alarm_entry)
    assert _state(hass, BATTERY) == "80"
    freezer.tick(PROTECT_MAX_AGE)
    await _poll(hass, alarm_entry)
    for entity_id in (BATTERY, SIGNAL, GLASS):
        assert _state(hass, entity_id) == STATE_UNAVAILABLE
    assert _state(hass, UPLINK) == STATE_ON
    assert not list(alarm_entry.async_get_active_flows(hass, {SOURCE_REAUTH}))
    # Read again with the very next poll
    console.protect_error = None
    await _poll(hass, alarm_entry)
    assert _state(hass, BATTERY) == "80"


async def test_failure_of_unifi_network_leaves_protect_alone(
    hass: HomeAssistant, alarm_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The two applications restart apart; one does not take the other's entities along."""
    console.error = NetworkError("down")
    await _poll(hass, alarm_entry)
    assert _state(hass, UPLINK) == STATE_UNAVAILABLE
    assert _state(hass, BATTERY) == "80"


async def test_console_without_protect(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
) -> None:
    """Without Protect there are no alarm entities, and it is not asked with every poll."""
    assert console.protect_calls == 1
    freezer.tick(PROTECT_RETRY_INTERVAL - timedelta(seconds=10))
    async_fire_time_changed(hass)
    # The poll is a background task, which the websocket's never ending one is as well
    for _ in range(20):
        await asyncio.sleep(0)
    assert console.protect_calls == 1
    freezer.tick(timedelta(seconds=20))
    async_fire_time_changed(hass)
    # The poll is a background task, which the websocket's never ending one is as well
    for _ in range(20):
        await asyncio.sleep(0)
    assert console.protect_calls == 2
    entities = er.async_entries_for_config_entry(er.async_get(hass), setup_entry.entry_id)
    assert not [e for e in entities if e.unique_id.startswith(PROTECT_GATEWAY_MAC)]
    assert _state(hass, UPLINK) == STATE_ON
    result = await async_get_config_entry_diagnostics(hass, setup_entry)
    assert result["protect"] is None


def _device(hass: HomeAssistant, entry: MockConfigEntry, mac: str) -> dr.DeviceEntry:
    identifier = (DOMAIN, f"{PROTECT_PREFIX}{mac}")
    device = dr.async_get(hass).async_get_device_by_identifier(identifier, entry.entry_id)
    assert device is not None
    return device


async def test_removal(
    hass: HomeAssistant, alarm_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Only a device Protect no longer reports can go; it is added anew when it returns."""
    device = _device(hass, alarm_entry, GLASS_BREAK_MAC)
    assert not await async_remove_config_entry_device(hass, alarm_entry, device)
    console.protect_sensors = []
    await _poll(hass, alarm_entry)
    assert await async_remove_config_entry_device(hass, alarm_entry, device)
    dr.async_get(hass).async_remove_device(device.id)
    await hass.async_block_till_done()
    assert hass.states.get(GLASS) is None
    console.protect_sensors = [glass_break_sensor()]
    await _poll(hass, alarm_entry)
    assert _state(hass, GLASS) == STATE_OFF


async def test_no_removal_while_unknown(
    hass: HomeAssistant,
    alarm_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A device is not gone because Protect or the console could not be read."""
    device = _device(hass, alarm_entry, GLASS_BREAK_MAC)
    console.protect_error = NetworkError("busy")
    freezer.tick(PROTECT_MAX_AGE)
    await _poll(hass, alarm_entry)
    assert not await async_remove_config_entry_device(hass, alarm_entry, device)
    console.protect_error = None
    console.error = NetworkError("down")
    await _poll(hass, alarm_entry)
    assert not await async_remove_config_entry_device(hass, alarm_entry, device)


async def test_diagnostics(
    hass: HomeAssistant, alarm_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The diagnostics hold the values, but no name, MAC, SIM or time."""
    console.protect_sensors = [glass_break_sensor(last_break=NOW)]
    await _poll(hass, alarm_entry)
    result = await async_get_config_entry_diagnostics(hass, alarm_entry)
    assert result["protect"] == {
        "alarm_state": None,
        "alarm": [],
        "gateways": [
            {
                "model": "SuperLink Gateway",
                "version": "1.0.0",
                "online": True,
                "battery": 80,
                "charging": True,
                "power_source": "poe",
                "signal": 60,
                "rsrp": -95,
                "test": None,
            }
        ],
        "glass_break": [
            {
                "model": "SuperLink Glass Break",
                "version": "1.0.0",
                "online": True,
                "enabled": True,
                "has_last_break": True,
                "clear": False,
            }
        ],
        "air": [],
    }
    text = json.dumps(result)
    for secret in ("123456789012345", "8900000000000000001", "Carrier", "Alarm gateway", "Window"):
        assert secret not in text
    for secret in (PROTECT_GATEWAY_MAC, PROTECT_GATEWAY_RAW, GLASS_BREAK_MAC, "2024"):
        assert secret not in text


def test_parse_only_what_the_alarm_adds() -> None:
    """Other sensors, gateways without battery and modem and those without MAC are left out."""
    plain = {**linkstation(), "featureFlags": {}}
    other = {**glass_break_sensor(), "featureFlags": {"alarmTypes": None}}
    state = parse_protect([{}, plain], [{}, other])
    assert state.gateways == {}
    assert state.glass_break == {}


@pytest.mark.parametrize(
    ("battery", "rsrp"), [(None, None), (101, 0), (-1, 5), (float("inf"), "x"), (True, True)]
)
def test_parse_odd_values(battery: Any, rsrp: Any) -> None:
    """A value that cannot be one is unknown."""
    state = parse_protect([linkstation(battery=battery, rsrp=rsrp)], [])
    gateway = state.gateways[PROTECT_GATEWAY_MAC]
    assert gateway.battery is None
    assert gateway.rsrp is None


async def test_parts_a_gateway_lacks_get_no_entity(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry
) -> None:
    """A gateway without modem has no signal sensor, one without battery no battery sensor."""
    console.add_protect()
    bare = {"mac": "02A1B2C3D4E9", "name": "Second", "state": "CONNECTED"}
    console.linkstations = [
        {**linkstation(), "featureFlags": {"hasBattery": True}},
        {**bare, "featureFlags": {"hasLte": True}},
    ]
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(BATTERY) is not None
    assert hass.states.get(SIGNAL) is None
    assert hass.states.get("sensor.second_battery") is None
    second = hass.states.get("sensor.second_lte_signal")
    assert second is not None
    assert second.state == STATE_UNKNOWN
