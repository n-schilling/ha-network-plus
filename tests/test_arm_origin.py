"""Tests for who in Home Assistant armed UniFi Protect's alarm."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.network_plus import arm_origin
from custom_components.network_plus.api import NetworkError
from custom_components.network_plus.const import CONF_ARM_ORIGINS
from custom_components.network_plus.websocket import _protect

from .conftest import FakeConsole

NOW = datetime(2024, 1, 1, 12, tzinfo=UTC)
LOGIN = "homeassistant"
AUTOMATION = {"kind": "automation", "name": "Everybody left"}


@pytest.fixture
async def panel(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> str:
    """Set up the integration beside the UniFi Protect integration's panel of a profile."""
    freezer.move_to(NOW)
    protect = MockConfigEntry(domain="unifiprotect", data={"username": LOGIN})
    protect.add_to_hass(hass)
    entity = er.async_get(hass).async_get_or_create(
        "alarm_control_panel", "unifiprotect", "AABB_arm_profile_p-1", config_entry=protect
    )
    hass.states.async_set(entity.entity_id, "disarmed")
    console.add_protect()
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return entity.entity_id


def _event(
    state: str, seconds: float = 0, user: str | None = "HomeAssistant", profile: str = "p-1"
) -> dict[str, Any]:
    return {
        "id": f"{state}-{seconds}",
        "type": state,
        "start": int((NOW + timedelta(seconds=seconds)).timestamp() * 1000),
        "metadata": {"armProfileId": profile, "armProfileName": "Away", "userName": user},
    }


def _automation(hass: HomeAssistant, name: str, parent: Context | None) -> Context:
    """Run an automation another context triggered; return its own."""
    context = Context(parent_id=parent.id if parent else None)
    hass.bus.async_fire("automation_triggered", {"name": name}, context=context)
    return context


async def _origins(
    hass: HomeAssistant, entry: MockConfigEntry, console: FakeConsole, *events: dict[str, Any]
) -> list[Any]:
    """Return the origins the page gets for these events of Protect's log."""
    await hass.async_block_till_done()
    console.arm_events = list(events)
    protect = entry.runtime_data.protect
    await protect.async_refresh()
    assert protect.data is not None
    return [
        change["origin"] for change in _protect(hass, protect, protect.data)["alarm"]["changes"]
    ]


async def test_first_automation_of_a_chain(
    hass: HomeAssistant, panel: str, config_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Not the automation that passes the alarm on, but the one that began."""
    left = Context()  # somebody's tracker changed; nobody acted
    first = _automation(hass, "Everybody left", left)
    second = _automation(hass, "Arm Protect as well", first)
    hass.states.async_set(panel, "arming", context=second)
    assert await _origins(hass, config_entry, console, _event("arming", 1)) == [AUTOMATION]
    # The exit delay ends by itself, so "armed" goes back to the same; it outlasts a restart
    events = (_event("arming", 1), _event("armed", 61))
    hass.states.async_set(panel, "armed_away")
    assert await _origins(hass, config_entry, console, *events) == [AUTOMATION]
    assert config_entry.data[CONF_ARM_ORIGINS] == {"arming-1": AUTOMATION, "armed-61": AUTOMATION}
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert await _origins(hass, config_entry, console, *events) == [AUTOMATION]


async def test_person_behind_an_automation(
    hass: HomeAssistant, panel: str, config_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Somebody pressed a button, or tapped a notification, that an automation acts on."""
    user = await hass.auth.async_create_user("Account")
    named = {"kind": "user", "name": "Account"}
    for at, (state, source) in enumerate(
        (("armed_away", "call_service"), ("disarmed", "mobile_app_notification_action"))
    ):
        pressed = Context(user_id=user.id)
        hass.bus.async_fire(source, {}, context=pressed)
        await hass.async_block_till_done()
        hass.states.async_set(panel, state, context=_automation(hass, "Button", pressed))
        event = _event("armed" if at == 0 else "disarmed", at)
        assert (await _origins(hass, config_entry, console, event))[0] == named


async def test_person_directly(
    hass: HomeAssistant, panel: str, config_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A user with a person shows by the person's name; a deleted one not at all."""
    hass.states.async_set("person.x", "home", {"user_id": "u-1", "friendly_name": "Resident"})
    hass.states.async_set(panel, "armed_away", context=Context(user_id="u-1"))
    origin = await _origins(hass, config_entry, console, _event("armed"))
    assert origin == [{"kind": "user", "name": "Resident"}]
    hass.states.async_set(panel, "disarmed", context=Context(user_id="gone"))
    assert (await _origins(hass, config_entry, console, _event("disarmed", 2)))[0] is None


@pytest.mark.parametrize(
    "event",
    [
        _event("armed", user="Another app"),
        _event("armed", user=None),
        _event("armed", profile="p-2"),
        _event("armed", seconds=31),
        _event("disarmed"),
    ],
)
async def test_change_of_somebody_else(
    hass: HomeAssistant,
    panel: str,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    event: dict[str, Any],
) -> None:
    """User, profile, time and state must all fit, else Protect's own name stays."""
    hass.states.async_set(panel, "armed_away", context=_automation(hass, "Everybody left", None))
    assert await _origins(hass, config_entry, console, event) == [None]


async def test_same_user_without_an_action_here(
    hass: HomeAssistant, panel: str, config_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Another application that logs in with the same user is not Home Assistant."""
    hass.states.async_set(panel, "armed_away")
    assert await _origins(hass, config_entry, console, _event("armed")) == [None]


async def test_other_panels_do_not_count(
    hass: HomeAssistant, panel: str, config_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Only the panel of a profile does: no other alarm, no removed or unavailable panel."""
    registry = er.async_get(hass)
    other = registry.async_get_or_create("alarm_control_panel", "manual", "x_arm_profile_p-1")
    local = registry.async_get_or_create("alarm_control_panel", "unifiprotect", "AABB_alarm")
    context = _automation(hass, "Everybody left", None)
    for entity_id in (other.entity_id, local.entity_id, "alarm_control_panel.unregistered"):
        hass.states.async_set(entity_id, "armed_away", context=context)
    hass.states.async_set(panel, "unavailable", context=context)
    hass.states.async_set(panel, "unavailable", {"changed": 1}, context=context)
    hass.states.async_remove(panel, context=context)
    assert await _origins(hass, config_entry, console, _event("armed")) == [None]


async def test_only_the_newest_contexts_are_kept(
    hass: HomeAssistant,
    panel: str,
    config_entry: MockConfigEntry,
    console: FakeConsole,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Old contexts make room; a chain that leads into itself ends."""
    monkeypatch.setattr(arm_origin, "CONTEXTS_KEPT", 1)
    first = _automation(hass, "Forgotten", None)
    loop = Context(id="loop", parent_id="loop")
    hass.bus.async_fire("automation_triggered", {"name": "Everybody left"}, context=loop)
    hass.bus.async_fire("call_service", {}, context=Context())
    hass.states.async_set(panel, "arming", context=first)
    hass.states.async_set(panel, "armed_away", context=loop)
    origins = await _origins(hass, config_entry, console, _event("armed", 1), _event("arming"))
    assert origins == [AUTOMATION]
    assert "arming-0" not in config_entry.data[CONF_ARM_ORIGINS]


async def test_odd_kept_origins(
    hass: HomeAssistant, config_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """What the entry keeps is checked before it is shown."""
    console.add_protect()
    console.linkstations = []
    console.arm_events_error = NetworkError("down")
    config_entry.add_to_hass(hass)
    kept = {"a": AUTOMATION, "b": {"kind": "other", "name": "x"}, "c": {"kind": "user"}, "d": 1}
    hass.config_entries.async_update_entry(
        config_entry, data={**config_entry.data, CONF_ARM_ORIGINS: kept}
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert list(config_entry.runtime_data.protect.arm_origins) == ["a"]
