"""Tests for the repair issues."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN, SERVICE_TURN_ON
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir

from custom_components.network_plus.api import (
    NetworkAuthError,
    NetworkError,
    NetworkPermissionError,
)
from custom_components.network_plus.const import (
    CONF_USE_ADMIN,
    DEFAULT_STALE_STATUS_MINUTES,
    DEFAULT_UNREACHABLE_MINUTES,
    DOMAIN,
    ISSUE_ADMIN,
    ISSUE_LTE_LIMIT,
    ISSUE_STATUS_STALE,
    ISSUE_UNREACHABLE,
    STALE_CARRIED_DELAY,
)

from .conftest import LTE_MAC, FakeConsole, gateway, lte_device


def _issue(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"{key}_{entry.entry_id}")


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()


async def test_console_unreachable(
    hass: HomeAssistant, setup_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """After a quarter of an hour without answers an issue says so; the next answer clears it."""
    console.error = NetworkError("down")
    for _ in range(DEFAULT_UNREACHABLE_MINUTES - 1):
        await _poll(hass, setup_entry)
    assert _issue(hass, setup_entry, ISSUE_UNREACHABLE) is None
    await _poll(hass, setup_entry)
    issue = _issue(hass, setup_entry, ISSUE_UNREACHABLE)
    assert issue is not None
    assert issue.translation_placeholders == {"title": "Gateway", "minutes": "15"}
    assert issue.severity is ir.IssueSeverity.WARNING and not issue.is_fixable
    # More failures do not re-create it
    await _poll(hass, setup_entry)
    console.error = None
    await _poll(hass, setup_entry)
    assert _issue(hass, setup_entry, ISSUE_UNREACHABLE) is None


async def test_lte_limit_turned_off(
    hass: HomeAssistant, setup_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """An LTE device without data limit gets an issue, named after the device."""
    key = f"{ISSUE_LTE_LIMIT}_{LTE_MAC}"
    assert _issue(hass, setup_entry, key) is None
    console.devices[2] = lte_device(limit=False)
    await _poll(hass, setup_entry)
    issue = _issue(hass, setup_entry, key)
    assert issue is not None
    assert issue.translation_key == ISSUE_LTE_LIMIT
    assert issue.translation_placeholders == {"title": "Gateway", "name": "LTE backup"}
    await _poll(hass, setup_entry)  # still off: nothing new
    console.devices[2] = lte_device(limit=True)
    await _poll(hass, setup_entry)
    assert _issue(hass, setup_entry, key) is None


@pytest.mark.parametrize(
    ("permissions", "admin_error", "reason"),
    [
        ({"network.management": ["readonly"]}, None, "the user lacks the admin role"),
        (
            {"network.management": ["admin"]},
            NetworkAuthError("no"),
            "the console rejected the admin credentials",
        ),
    ],
)
async def test_admin_cannot_write(
    hass: HomeAssistant,
    console: FakeConsole,
    admin_entry: MockConfigEntry,
    permissions: dict[str, list[str]],
    admin_error: Exception | None,
    reason: str,
) -> None:
    """An admin user without rights or with a rejected login gets an issue at setup."""
    console.permissions = permissions
    console.admin_error = admin_error
    admin_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(admin_entry.entry_id)
    await hass.async_block_till_done()
    issue = _issue(hass, admin_entry, ISSUE_ADMIN)
    assert issue is not None
    assert issue.translation_placeholders == {"title": "Gateway", "reason": reason}
    # Rights given: the next setup clears it
    console.permissions = {"network.management": ["admin"]}
    console.admin_error = None
    await hass.config_entries.async_reload(admin_entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, admin_entry, ISSUE_ADMIN) is None


async def test_admin_check_not_possible(
    hass: HomeAssistant, console: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """A console that does not answer the rights check gives no issue either way."""
    console.admin_error = NetworkError("busy")
    admin_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(admin_entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, admin_entry, ISSUE_ADMIN) is None


async def test_refused_write_raises_the_admin_issue(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A write the console refuses for lack of rights creates the issue right away."""
    console.write_error = NetworkPermissionError("403")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: "switch.gateway_enforce_backup_uplink"},
            blocking=True,
        )
    issue = _issue(hass, setup_admin_entry, ISSUE_ADMIN)
    assert issue is not None
    assert issue.translation_placeholders["reason"] == "the console refused the write"
    # Rights given: the next write that works clears it, without a reload
    console.write_error = None
    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: "switch.gateway_enforce_backup_uplink"},
        blocking=True,
    )
    assert _issue(hass, setup_admin_entry, ISSUE_ADMIN) is None


async def test_admin_features_turned_off(
    hass: HomeAssistant, console: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """Without the admin features their issue goes."""
    console.permissions = {"network.management": ["readonly"]}
    admin_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(admin_entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, admin_entry, ISSUE_ADMIN) is not None
    hass.config_entries.async_update_entry(
        admin_entry, data={**admin_entry.data, CONF_USE_ADMIN: False}
    )
    await hass.config_entries.async_reload(admin_entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, admin_entry, ISSUE_ADMIN) is None


async def test_issues_settled_during_a_reload(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """What was solved by the time the entry is loaded again leaves no issue behind."""
    console.set_gateway(gateway(lte="offline"))
    await _poll(hass, setup_entry)
    freezer.tick(timedelta(minutes=DEFAULT_STALE_STATUS_MINUTES))
    await _poll(hass, setup_entry)
    console.devices[2] = lte_device(limit=False)
    await _poll(hass, setup_entry)
    console.error = NetworkError("down")
    for _ in range(DEFAULT_UNREACHABLE_MINUTES):
        await _poll(hass, setup_entry)
    keys = (ISSUE_UNREACHABLE, f"{ISSUE_LTE_LIMIT}_{LTE_MAC}", STALE)
    assert all(_issue(hass, setup_entry, key) for key in keys)
    console.error = None
    console.devices[2] = lte_device()
    console.set_gateway(gateway())
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert not any(_issue(hass, setup_entry, key) for key in keys)


async def test_issues_go_with_the_entry(
    hass: HomeAssistant, setup_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Removing the console removes its issues, and nobody else's."""
    console.devices[2] = lte_device(limit=False)
    await _poll(hass, setup_entry)
    registry = ir.async_get(hass)
    ir.async_create_issue(
        hass,
        DOMAIN,
        "other_console",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_UNREACHABLE,
    )
    assert len([i for d, i in registry.issues if d == DOMAIN]) == 2
    await hass.config_entries.async_remove(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert [i for d, i in registry.issues if d == DOMAIN] == ["other_console"]


STALE = f"{ISSUE_STATUS_STALE}_wan_lte_failover"
LTE = "binary_sensor.gateway_lte"
EVENT = "event.gateway_internet"


def _stale_attribute(hass: HomeAssistant) -> bool:
    state = hass.states.get(LTE)
    assert state is not None
    return bool(state.attributes["status_stale"])


async def test_stale_status_by_device_after_delay(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A backup reported offline whose device works is stuck after the delay, once."""
    console.set_gateway(gateway(lte="offline"))
    await _poll(hass, setup_entry)
    assert _issue(hass, setup_entry, STALE) is None
    assert hass.states.get(LTE).state == "off"  # type: ignore[union-attr]
    assert not _stale_attribute(hass)
    freezer.tick(timedelta(minutes=DEFAULT_STALE_STATUS_MINUTES) - timedelta(seconds=1))
    await _poll(hass, setup_entry)
    assert _issue(hass, setup_entry, STALE) is None
    freezer.tick(timedelta(seconds=1))
    await _poll(hass, setup_entry)
    issue = _issue(hass, setup_entry, STALE)
    assert issue is not None
    assert issue.translation_key == ISSUE_STATUS_STALE
    assert issue.translation_placeholders == {"title": "Gateway", "name": "LTE"}
    # The sensor keeps what the console says, the attribute tells it is stuck
    assert hass.states.get(LTE).state == "off"  # type: ignore[union-attr]
    assert _stale_attribute(hass)
    event = hass.states.get(EVENT)
    assert event is not None
    assert event.attributes["event_type"] == "status_stale"
    assert (event.attributes["uplink"], event.attributes["uplink_name"]) == (
        "WAN_LTE_FAILOVER",
        "LTE",
    )
    assert event.attributes["evidence"] == "device"
    fired = event.state
    history = setup_entry.runtime_data.history
    assert history.events[-1]["type"] == "status_stale"
    assert history.events[-1]["evidence"] == "device"
    # Still stuck: no second event
    freezer.tick(timedelta(minutes=1))
    await _poll(hass, setup_entry)
    assert hass.states.get(EVENT).state == fired  # type: ignore[union-attr]
    # The console reports it online again: the issue and the attribute go
    console.set_gateway(gateway())
    await _poll(hass, setup_entry)
    assert _issue(hass, setup_entry, STALE) is None
    assert not _stale_attribute(hass)


async def test_stale_status_carried(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The gateway routing over a backup it reports offline for two minutes proves it."""
    console.devices[2] = lte_device(connected="no")
    console.set_gateway(gateway(wan="offline", lte="offline", active="WAN_LTE_FAILOVER"))
    await _poll(hass, setup_entry)
    assert _issue(hass, setup_entry, STALE) is None
    freezer.tick(STALE_CARRIED_DELAY)
    await _poll(hass, setup_entry)
    assert _issue(hass, setup_entry, STALE) is not None
    event = hass.states.get(EVENT)
    assert event is not None
    assert event.attributes["evidence"] == "carried"


async def test_stale_status_ends_with_the_evidence(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A device that reaches its limit makes the offline status right again."""
    console.set_gateway(gateway(lte="offline"))
    await _poll(hass, setup_entry)
    freezer.tick(timedelta(minutes=DEFAULT_STALE_STATUS_MINUTES))
    await _poll(hass, setup_entry)
    assert _issue(hass, setup_entry, STALE) is not None
    console.devices[2] = lte_device(rx=8_000_000_000)
    await _poll(hass, setup_entry)
    assert _issue(hass, setup_entry, STALE) is None
    # The clock starts anew: working again, it takes the whole delay
    console.devices[2] = lte_device()
    await _poll(hass, setup_entry)
    assert _issue(hass, setup_entry, STALE) is None
