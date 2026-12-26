"""Tests for the state of UniFi Protect's alarm and who changed it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.core import HomeAssistant

from custom_components.network_plus.api import NetworkServerError
from custom_components.network_plus.arming import disarmed_at, join_arm_changes, parse_arm_changes
from custom_components.network_plus.const import ARM_LOOK_BACK, ARM_OVERLAP
from custom_components.network_plus.diagnostics import async_get_config_entry_diagnostics
from custom_components.network_plus.websocket import _protect

from .conftest import FakeConsole

NOW = datetime(2024, 1, 1, 12, tzinfo=UTC)


def _event(
    ident: str, state: str, minutes_ago: float, profile: str | None = "Away", user: str = "alice"
) -> dict[str, Any]:
    return {
        "id": ident,
        "type": state,
        "start": int((NOW - timedelta(minutes=minutes_ago)).timestamp() * 1000),
        "metadata": {
            "armProfileId": profile and profile.lower(),
            "armProfileName": profile,
            "userName": user,
        },
    }


def _change(
    state: str, minutes_ago: float, profile: str | None = "Away", user: str | None = "alice"
) -> dict[str, Any]:
    at = NOW - timedelta(minutes=minutes_ago)
    return {
        "at": at.isoformat(),
        "state": state,
        "profile": profile,
        "user": user,
        "origin": None,
    }


async def _start(hass: HomeAssistant, entry: MockConfigEntry, console: FakeConsole) -> None:
    console.add_protect()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _alarm(hass: HomeAssistant, entry: MockConfigEntry) -> Any:
    """Return the alarm as the page gets it."""
    protect = entry.runtime_data.protect
    assert protect.data is not None
    return _protect(hass, protect, protect.data)["alarm"]


async def test_disarmed(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """No profile is active; an exit delay that ended armed is no change of its own."""
    freezer.move_to(NOW)
    console.arm_events = [
        _event("5", "disarmed", 5, user="bob"),
        _event("4", "armed", 30),
        _event("3", "arming", 31),
        _event("2", "disarmed", 40),
        _event("1", "arming", 41),  # called off before it was armed
    ]
    await _start(hass, config_entry, console)
    assert _alarm(hass, config_entry) == {
        "active": [],
        "changes": [
            _change("disarmed", 5, user="bob"),
            _change("armed", 30),
            _change("disarmed", 40),
            _change("arming", 41),
        ],
    }


async def test_active_profiles(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Each profile has a state of its own; the page gets the last five changes."""
    freezer.move_to(NOW)
    console.arm_events = [
        _event("9", "arming", 1, "Night", "bob"),
        *(_event(f"n{n}", "disarmed", n, "Night") for n in range(2, 9)),
        _event("1", "armed", 60),
        _event("0", "disarmed", 70),
    ]
    await _start(hass, config_entry, console)
    alarm = _alarm(hass, config_entry)
    assert alarm["active"] == [_change("arming", 1, "Night", "bob"), _change("armed", 60)]
    assert len(alarm["changes"]) == 5


async def test_odd_events_are_left_out(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """An event without ID or time, or of another type, is no change; names may be missing."""
    freezer.move_to(NOW)
    nameless = _event("1", "armed", 1)
    del nameless["metadata"]
    console.arm_events = [
        nameless,
        {**_event("2", "armed", 2), "id": None},
        {**_event("3", "armed", 3), "start": None},
        _event("4", "motion", 4),
    ]
    await _start(hass, config_entry, console)
    change = _change("armed", 1, None, None)
    assert _alarm(hass, config_entry) == {"active": [change], "changes": [change]}


async def test_only_what_is_new_is_read(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """After the first read the known changes stay; a failed read makes the state unknown."""
    freezer.move_to(NOW)
    console.arm_events = [_event("1", "armed", 600)]
    await _start(hass, config_entry, console)
    protect = config_entry.runtime_data.protect
    assert console.arm_event_starts[0] == NOW - ARM_LOOK_BACK

    console.arm_events = []
    await protect.async_refresh()
    assert console.arm_event_starts[-1] == NOW - ARM_OVERLAP
    assert _alarm(hass, config_entry)["active"] == [_change("armed", 600)]

    console.arm_events_error = NetworkServerError("HTTP 500")
    freezer.tick(timedelta(hours=3))
    await protect.async_refresh()
    assert _alarm(hass, config_entry) is None

    # What happened during the gap is asked for as well
    console.arm_events_error = None
    console.arm_events = [_event("2", "disarmed", -60)]
    await protect.async_refresh()
    assert console.arm_event_starts[-1] == NOW - ARM_OVERLAP
    alarm = _alarm(hass, config_entry)
    assert alarm["active"] == []
    assert alarm["changes"] == [_change("disarmed", -60), _change("armed", 600)]


async def test_diagnostics_name_nobody(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The diagnostics tell the states, but neither who nor when nor the profile."""
    freezer.move_to(NOW)
    console.arm_events = [_event("1", "armed", 1)]
    await _start(hass, config_entry, console)
    result = (await async_get_config_entry_diagnostics(hass, config_entry))["protect"]
    assert result["alarm"] == [{"state": "armed", "has_profile": True, "has_user": True}]
    assert "alice" not in json.dumps(result)
    console.arm_events_error = NetworkServerError("HTTP 500")
    await config_entry.runtime_data.protect.async_refresh()
    result = (await async_get_config_entry_diagnostics(hass, config_entry))["protect"]
    assert result["alarm"] is None


def _at(minutes_ago: float) -> datetime:
    return NOW - timedelta(minutes=minutes_ago)


def test_disarmed_at() -> None:
    """Every profile counts, and each needs a change up to then: unknown is not disarmed."""
    changes = join_arm_changes(
        [],
        parse_arm_changes(
            [
                _event("5", "disarmed", 5),
                _event("4", "armed", 30),
                _event("3", "arming", 31),
                _event("2", "disarmed", 40),
                _event("1", "armed", 20, "Night"),
                _event("0", "disarmed", 45, "Night"),
            ]
        ),
        10,
    )
    assert not disarmed_at([], _at(0))  # Nothing known
    assert disarmed_at(changes, _at(35))
    assert not disarmed_at(changes, _at(30.5))
    assert not disarmed_at(changes, _at(25))
    assert not disarmed_at(changes, _at(1))  # Night is armed
    assert not disarmed_at(changes, _at(42))  # Away has no change yet
    assert not disarmed_at(changes, _at(50))  # Neither has one
