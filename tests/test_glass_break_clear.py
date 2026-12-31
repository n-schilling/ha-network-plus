"""Tests for acknowledging glass breaks in UniFi Protect while its alarm is disarmed."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import WebSocketGenerator

from homeassistant.core import HomeAssistant

from custom_components.network_plus.api import (
    NetworkError,
    NetworkPermissionError,
    NetworkServerError,
)
from custom_components.network_plus.const import (
    CLEAR_GLASS_BREAK_PREFIX,
    CONF_PROTECT_API_KEY,
    REFUSED_PAUSE,
)
from custom_components.network_plus.diagnostics import async_get_config_entry_diagnostics

from .conftest import GLASS_BREAK_MAC, FakeConsole, arm_profile, glass_break_sensor

NOW = datetime(2024, 1, 1, 12, tzinfo=UTC)
GLASS = "binary_sensor.window_glass_break"
OPTION = f"{CLEAR_GLASS_BREAK_PREFIX}{GLASS_BREAK_MAC}"


API_KEY = "protect-key"


def _profile(state: str, minutes_ago: float) -> dict[str, Any]:
    return arm_profile(state, (NOW - timedelta(minutes=minutes_ago)).isoformat())


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    """Look at once whether Protect took an acknowledgement."""
    monkeypatch.setattr(
        "custom_components.network_plus.protect_coordinator.CLEAR_CHECK_DELAYS", (0, 0)
    )


@pytest.fixture
def broken(console: FakeConsole, freezer: FrozenDateTimeFactory) -> FakeConsole:
    """Protect with a glass break ten minutes ago, disarmed for an hour."""
    freezer.move_to(NOW)
    console.add_protect()
    console.protect_sensors = [glass_break_sensor(last_break=NOW - timedelta(minutes=10))]
    console.arm_profiles = [_profile("disarmed", 60)]
    return console


async def _start(
    hass: HomeAssistant, entry: MockConfigEntry, *, on: bool = True, api_key: str = API_KEY
) -> None:
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry, options={OPTION: on}, data={**entry.data, CONF_PROTECT_API_KEY: api_key}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("profiles", "cleared"),
    [
        ([_profile("disarmed", 60)], True),
        ([_profile("disarmed", 60), _profile("disarmed", 11)], True),
        # A glass break while armed stays, also once somebody disarmed the alarm
        ([_profile("disarmed", 5)], False),
        ([_profile("disarmed", 60), _profile("disarmed", 5)], False),
        # Armed now, whenever that was
        ([_profile("armed", 5)], False),
        ([_profile("disarmed", 60), _profile("arming", 60)], False),
        # No profile: unknown, not disarmed
        ([], False),
    ],
)
async def test_only_while_disarmed(
    hass: HomeAssistant,
    broken: FakeConsole,
    admin_entry: MockConfigEntry,
    profiles: list[dict[str, Any]],
    cleared: bool,
) -> None:
    """Only if every profile is disarmed since before the glass break it is acknowledged, once."""
    broken.arm_profiles = profiles
    await _start(hass, admin_entry)
    await admin_entry.runtime_data.protect.async_refresh()
    assert broken.glass_break_clears == (["s-1"] if cleared else [])
    # It stays in the history either way
    kept = admin_entry.runtime_data.protect.glass_breaks[GLASS_BREAK_MAC]
    assert kept == [NOW - timedelta(minutes=10)]


async def test_off_by_default(
    hass: HomeAssistant, broken: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """Without the switch nothing is written."""
    await _start(hass, admin_entry, on=False)
    assert broken.glass_break_clears == []


async def test_not_without_the_admin_features(
    hass: HomeAssistant, broken: FakeConsole, config_entry: MockConfigEntry
) -> None:
    """The read-only user never writes."""
    await _start(hass, config_entry)
    assert broken.glass_break_clears == []


async def test_not_without_the_api_key(
    hass: HomeAssistant, broken: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """Without the key nothing tells whether the alarm is disarmed."""
    await _start(hass, admin_entry, api_key="")
    assert broken.glass_break_clears == []
    assert broken.arm_profile_keys == []


async def test_not_while_the_alarm_is_unknown(
    hass: HomeAssistant,
    broken: FakeConsole,
    admin_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An alarm that cannot be read may be armed; that is warned about once per outage."""
    broken.arm_profiles_error = NetworkServerError("HTTP 500")
    await _start(hass, admin_entry)
    protect = admin_entry.runtime_data.protect
    await protect.async_refresh()
    assert broken.glass_break_clears == []
    assert caplog.text.count("alarm is not readable") == 1
    assert protect.last_update_success
    broken.arm_profiles_error = None
    await protect.async_refresh()
    assert broken.glass_break_clears == ["s-1"]


async def test_glass_break_still_shows(
    hass: HomeAssistant, broken: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """The binary sensor stays on for its time although Protect dropped the glass break."""
    await _start(hass, admin_entry)
    broken.protect_sensors = [glass_break_sensor(last_break=NOW)]
    protect = admin_entry.runtime_data.protect
    await protect.async_refresh()
    await protect.async_refresh()
    await hass.async_block_till_done()
    assert broken.glass_break_clears == ["s-1", "s-1"]
    state = hass.states.get(GLASS)
    assert state is not None
    assert state.state == "on"
    assert state.attributes["last_break"] == NOW


async def test_acknowledged_after_a_restart_is_no_new_glass_break(
    hass: HomeAssistant, broken: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """The event log's time differs a little from the sensor's; it is the same glass break."""
    at = NOW - timedelta(minutes=10, milliseconds=300)
    broken.sensor_alarms = [
        {
            "start": int(at.timestamp() * 1000),
            "metadata": {"sensorId": {"text": "s-1"}, "alarmType": {"text": "glassBreak"}},
        }
    ]
    await _start(hass, admin_entry)
    assert broken.glass_break_clears == ["s-1"]
    state = hass.states.get(GLASS)
    assert state is not None
    assert state.state == "off"


async def test_newer_glass_break_waits(
    hass: HomeAssistant, broken: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """One that comes in while the alarm's state is read waits for the next read."""
    await _start(hass, admin_entry, on=False)
    hass.config_entries.async_update_entry(admin_entry, options={OPTION: True})
    protect = admin_entry.runtime_data.protect
    read = broken.get_arm_profiles

    async def push_meanwhile(api_key: str) -> list[dict[str, Any]]:
        newer = int(NOW.timestamp() * 1000)
        broken.protect_sensors[0]["glassBreakTriggeredAt"] = newer
        protect._apply("s-1", {"glassBreakTriggeredAt": newer})
        return await read(api_key)

    broken.get_arm_profiles = push_meanwhile
    await protect.async_refresh()
    assert broken.glass_break_clears == []
    broken.get_arm_profiles = read
    await protect.async_refresh()
    assert broken.glass_break_clears == ["s-1"]


@pytest.mark.parametrize(
    ("error", "again"),
    [(NetworkPermissionError("HTTP 403"), False), (NetworkServerError("500"), True)],
)
async def test_refused(
    hass: HomeAssistant,
    broken: FakeConsole,
    admin_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    again: bool,
) -> None:
    """A refused user is left alone for an hour, a failure tried again; warned about once."""
    broken.protect_write_error = error
    await _start(hass, admin_entry)
    protect = admin_entry.runtime_data.protect
    await protect.async_refresh()
    tries = len(broken.glass_break_clears)
    assert tries >= 2 if again else tries == 1
    assert caplog.text.count("could not be acknowledged") == 1
    assert protect.last_update_success
    assert protect.data is not None
    broken.protect_write_error = None
    freezer.tick(REFUSED_PAUSE)
    await protect.async_refresh()
    assert len(broken.glass_break_clears) == tries + 1


async def test_taken_without_an_answer(
    hass: HomeAssistant,
    broken: FakeConsole,
    admin_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Protect took it but did not answer in time: the sensor tells, and the log says done."""
    broken.protect_write_error = NetworkError("TimeoutError")
    broken.clears_anyway = True
    await _start(hass, admin_entry)
    await admin_entry.runtime_data.protect.async_refresh()
    assert broken.glass_break_clears == ["s-1"]
    assert [a["result"] for a in admin_entry.runtime_data.history.actions] == ["done"]
    assert "could not be acknowledged" not in caplog.text


async def test_no_answer_and_not_readable(
    hass: HomeAssistant,
    broken: FakeConsole,
    admin_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """When the sensor cannot be read either, it stays open whether Protect took it."""
    clear = broken.clear_glass_break

    async def and_gone(ident: str) -> None:
        broken.protect_error = NetworkError("down")
        await clear(ident)

    broken.clear_glass_break = and_gone
    broken.protect_write_error = NetworkError("TimeoutError")
    broken.clears_anyway = True
    await _start(hass, admin_entry)
    assert caplog.text.count("could not be acknowledged") == 1


async def test_newer_glass_break_during_the_write(
    hass: HomeAssistant, broken: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """One that comes in while Protect takes the last one is not dropped with it."""
    await _start(hass, admin_entry, on=False)
    hass.config_entries.async_update_entry(admin_entry, options={OPTION: True})
    protect = admin_entry.runtime_data.protect
    clear = broken.clear_glass_break

    async def push_meanwhile(ident: str) -> None:
        await clear(ident)
        protect._apply(ident, {"glassBreakTriggeredAt": int(NOW.timestamp() * 1000)})

    broken.clear_glass_break = push_meanwhile
    await protect.async_refresh()
    assert protect.data.glass_break[GLASS_BREAK_MAC].last_break == NOW


@pytest.fixture
def two_broken(broken: FakeConsole) -> FakeConsole:
    """A second sensor with a glass break as old as the first one's."""
    second = glass_break_sensor(last_break=NOW - timedelta(minutes=10))
    broken.protect_sensors.append(second | {"id": "s-2", "mac": "02A1B2C3D4F9", "name": "Door"})
    return broken


async def _start_two(
    hass: HomeAssistant, entry: MockConfigEntry, console: FakeConsole, meanwhile: Callable[[], None]
) -> None:
    """Switch both on and read once; ``meanwhile`` happens while Protect takes the first one."""
    clear = console.clear_glass_break

    async def slow(ident: str) -> None:
        await clear(ident)
        if ident == "s-1":
            meanwhile()

    console.clear_glass_break = slow
    await _start(hass, entry, on=False)
    hass.config_entries.async_update_entry(
        entry, options={OPTION: True, f"{CLEAR_GLASS_BREAK_PREFIX}02:a1:b2:c3:d4:f9": True}
    )
    await entry.runtime_data.protect.async_refresh()


async def test_several_sensors(
    hass: HomeAssistant, two_broken: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """Every sensor's glass break goes with the same read; a push in between is kept."""
    read = two_broken.get_protect_sensors
    at = NOW - timedelta(minutes=1)

    async def push_meanwhile() -> list[dict[str, Any]]:
        answer = await read()
        if two_broken.glass_break_clears == ["s-1"]:
            admin_entry.runtime_data.protect._apply(
                "s-1", {"glassBreakTriggeredAt": int(at.timestamp() * 1000)}
            )
        return answer

    two_broken.get_protect_sensors = push_meanwhile
    await _start_two(hass, admin_entry, two_broken, lambda: None)
    assert two_broken.glass_break_clears == ["s-1", "s-2"]
    state = admin_entry.runtime_data.protect.data
    assert state.glass_break[GLASS_BREAK_MAC].last_break == at


async def test_armed_during_the_first_write(
    hass: HomeAssistant, two_broken: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """Once the alarm is armed nothing more is acknowledged."""

    def arm() -> None:
        two_broken.arm_profiles = [_profile("armed", 0)]

    await _start_two(hass, admin_entry, two_broken, arm)
    assert two_broken.glass_break_clears == ["s-1"]


async def test_newer_one_at_the_next_sensor(
    hass: HomeAssistant, two_broken: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """One no push told about is seen, kept and left to the next read."""

    def break_again() -> None:
        two_broken.protect_sensors[1]["glassBreakTriggeredAt"] = int(NOW.timestamp() * 1000)

    await _start_two(hass, admin_entry, two_broken, break_again)
    assert two_broken.glass_break_clears == ["s-1"]
    protect = admin_entry.runtime_data.protect
    assert protect.glass_breaks["02:a1:b2:c3:d4:f9"][-1] == NOW
    await protect.async_refresh()
    assert two_broken.glass_break_clears == ["s-1", "s-2"]


async def test_not_readable_after_the_first_write(
    hass: HomeAssistant, two_broken: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """Without a fresh look the others wait."""

    def go_away() -> None:
        two_broken.protect_error = NetworkError("down")

    await _start_two(hass, admin_entry, two_broken, go_away)
    assert two_broken.glass_break_clears == ["s-1"]
    two_broken.protect_error = None
    await admin_entry.runtime_data.protect.async_refresh()
    assert two_broken.glass_break_clears == ["s-1", "s-2"]


async def test_setting(
    hass: HomeAssistant,
    broken: FakeConsole,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """The page gets a switch per sensor; switched on, the open glass break goes at once."""
    protect = setup_admin_entry.runtime_data.protect
    await protect.async_refresh()
    hass.config_entries.async_update_entry(
        setup_admin_entry, data={**setup_admin_entry.data, CONF_PROTECT_API_KEY: API_KEY}
    )
    client = await hass_ws_client(hass)

    async def send(kind: str, **data: Any) -> dict[str, Any]:
        await client.send_json_auto_id(
            {"type": f"network_plus/{kind}", "entry_id": setup_admin_entry.entry_id, **data}
        )
        return await client.receive_json()

    result = (await send("settings"))["result"]
    assert result["protect_api_key"] is True
    assert API_KEY not in str(result)
    assert result["clear_glass_breaks"] == [{"key": OPTION, "name": "Window", "value": False}]
    for bad in ({OPTION: 1}, {f"{CLEAR_GLASS_BREAK_PREFIX}02:00:00:00:00:99": True}):
        assert (await send("save_settings", settings=bad))["error"]["code"] == "invalid_format"
    response = await send("save_settings", settings={OPTION: True})
    assert response["result"]["clear_glass_breaks"][0]["value"] is True
    await hass.async_block_till_done()
    assert setup_admin_entry.runtime_data.protect is protect
    # The page's switch asks for a read, which the coordinator may hold back some seconds
    await protect.async_refresh()
    assert broken.glass_break_clears == ["s-1"]


async def test_diagnostics_without_the_mac(
    hass: HomeAssistant, broken: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """The option's name holds a MAC, so the diagnostics tell it with the sensor instead."""
    await _start(hass, admin_entry)
    data = await async_get_config_entry_diagnostics(hass, admin_entry)
    assert GLASS_BREAK_MAC not in str(data)
    assert API_KEY not in str(data)
    assert data["protect"]["glass_break"][0]["clear"] is True
