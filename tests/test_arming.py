"""Tests for the state of UniFi Protect's alarm and who changed it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.core import HomeAssistant

from custom_components.network_plus.api import NetworkAuthError, NetworkServerError
from custom_components.network_plus.arming import disarmed_since, parse_arm_profiles
from custom_components.network_plus.const import ARM_LOOK_BACK, ARM_OVERLAP, CONF_PROTECT_API_KEY
from custom_components.network_plus.diagnostics import async_get_config_entry_diagnostics
from custom_components.network_plus.websocket import _protect

from .conftest import FakeConsole, arm_profile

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


def _set(state: str, minutes_ago: float, name: str = "Away") -> dict[str, Any]:
    return arm_profile(state, (NOW - timedelta(minutes=minutes_ago)).isoformat(), name)


async def _start(
    hass: HomeAssistant, entry: MockConfigEntry, console: FakeConsole, key: str | None = "key"
) -> None:
    console.add_protect()
    entry.add_to_hass(hass)
    if key:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_PROTECT_API_KEY: key}
        )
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
    """The state is the profile's; an exit delay that ended armed is no change of its own."""
    freezer.move_to(NOW)
    console.arm_profiles = [_set("disarmed", 4)]
    console.arm_events = [
        _event("5", "disarmed", 5, user="bob"),
        _event("4", "armed", 30),
        _event("3", "arming", 31),
        _event("2", "disarmed", 40),
        _event("1", "arming", 41),  # called off before it was armed
    ]
    await _start(hass, config_entry, console)
    # Also without the admin features: only the key is needed
    assert set(console.arm_profile_keys) == {"key"}
    assert _alarm(hass, config_entry) == {
        "has_key": True,
        "profiles": [_change("disarmed", 4, user="bob")],
        "changes": [
            _change("disarmed", 5, user="bob"),
            _change("armed", 30),
            _change("disarmed", 40),
            _change("arming", 41),
        ],
    }


async def test_profiles(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Each profile has a state of its own; who set it is told only if the log agrees."""
    freezer.move_to(NOW)
    console.arm_profiles = [
        _set("arming", 1, "Night"),
        _set("breached", 2),
        _set("armed", 3, "Guests"),
        _set("armed", 4, "New"),
    ]
    console.arm_events = [
        _event("9", "arming", 1, "Night", "bob"),
        *(_event(f"n{n}", "disarmed", n, "Night") for n in range(2, 9)),
        _event("1", "armed", 60),
        _event("0", "disarmed", 70, "Guests"),
    ]
    await _start(hass, config_entry, console)
    alarm = _alarm(hass, config_entry)
    assert alarm["profiles"] == [
        _change("arming", 1, "Night", "bob"),
        _change("breached", 2),
        _change("armed", 3, "Guests", None),
        _change("armed", 4, "New", None),
    ]
    assert len(alarm["changes"]) == 5


async def test_without_a_key(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The log never stands in for the state, and no key is created to get it."""
    freezer.move_to(NOW)
    console.arm_events = [_event("1", "armed", 1)]
    await _start(hass, config_entry, console, key=None)
    assert _alarm(hass, config_entry) == {
        "has_key": False,
        "profiles": None,
        "changes": [_change("armed", 1)],
    }
    assert console.arm_profile_keys == []
    assert console.keys_created == []


@pytest.mark.parametrize("failing", ["arm_profiles_error", "protect_error"])
async def test_unreadable_is_unknown(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    caplog: pytest.LogCaptureFixture,
    failing: str,
) -> None:
    """An old state does not pass for the present one, and a rejected key is not replaced."""
    console.arm_profiles = [_set("disarmed", 60)]
    await _start(hass, config_entry, console)
    protect = config_entry.runtime_data.protect
    setattr(console, failing, NetworkAuthError("HTTP 401"))
    await protect.async_refresh()
    await protect.async_refresh()
    assert _alarm(hass, config_entry)["profiles"] is None
    assert console.keys_created == []
    warned = caplog.text.count("alarm is not readable")
    assert warned == (1 if failing == "arm_profiles_error" else 0)
    setattr(console, failing, None)
    await protect.async_refresh()
    assert _alarm(hass, config_entry)["profiles"][0]["state"] == "disarmed"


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
    assert _alarm(hass, config_entry)["changes"] == [_change("armed", 1, None, None)]


async def test_only_what_is_new_is_read(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """After the first read the known changes stay; the state does not depend on the log."""
    freezer.move_to(NOW)
    console.arm_profiles = [_set("armed", 600)]
    console.arm_events = [_event("1", "armed", 600)]
    await _start(hass, config_entry, console)
    protect = config_entry.runtime_data.protect
    assert console.arm_event_starts[0] == NOW - ARM_LOOK_BACK

    console.arm_events = []
    await protect.async_refresh()
    assert console.arm_event_starts[-1] == NOW - ARM_OVERLAP
    assert _alarm(hass, config_entry)["changes"] == [_change("armed", 600)]

    console.arm_events_error = NetworkServerError("HTTP 500")
    freezer.tick(timedelta(hours=3))
    await protect.async_refresh()
    alarm = _alarm(hass, config_entry)
    assert alarm["changes"] == []
    assert alarm["profiles"] == [_change("armed", 600, user=None)]

    # What happened during the gap is asked for as well
    console.arm_events_error = None
    console.arm_events = [_event("2", "disarmed", -60)]
    await protect.async_refresh()
    assert console.arm_event_starts[-1] == NOW - ARM_OVERLAP
    assert _alarm(hass, config_entry)["changes"] == [
        _change("disarmed", -60),
        _change("armed", 600),
    ]


async def test_diagnostics_name_nobody(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The diagnostics tell the states, but neither who nor when nor the profile."""
    freezer.move_to(NOW)
    console.arm_profiles = [_set("armed", 1)]
    console.arm_events = [_event("1", "armed", 1)]
    await _start(hass, config_entry, console)
    result = (await async_get_config_entry_diagnostics(hass, config_entry))["protect"]
    assert result["alarm_state"] == [{"state": "armed", "has_time": True}]
    assert result["alarm"] == [{"state": "armed", "has_profile": True, "has_user": True}]
    assert "alice" not in json.dumps(result)
    assert "Away" not in json.dumps(result)
    console.arm_events_error = console.arm_profiles_error = NetworkServerError("HTTP 500")
    await config_entry.runtime_data.protect.async_refresh()
    result = (await async_get_config_entry_diagnostics(hass, config_entry))["protect"]
    assert result["alarm"] is None
    assert result["alarm_state"] is None


def test_disarmed_since() -> None:
    """Every profile counts, the one disarmed last sets the time; unknown is not disarmed."""
    early, late = "2024-01-01T08:00:00.000Z", "2024-01-01T10:00:00.000Z"
    disarmed = arm_profile("disarmed", early)

    def since(*profiles: dict[str, Any]) -> datetime | None:
        return disarmed_since(parse_arm_profiles(profiles))

    assert since(disarmed, arm_profile("disarmed", late)) == datetime(2024, 1, 1, 10, tzinfo=UTC)
    for other in ("arming", "armed", "breaching", "breached", "unknown", "new"):
        assert since(disarmed, arm_profile(other, early)) is None
    for at in (None, "", "no time", "2024-01-01T08:00:00"):
        assert since(disarmed, arm_profile("disarmed", at)) is None
    assert since() is None
    assert since({}) is None
