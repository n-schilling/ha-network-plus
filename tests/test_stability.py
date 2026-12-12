"""Tests for unstable uplinks and a lost internet."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.network_plus.const import (
    CONF_INTERNET_LOST_MINUTES,
    CONF_STABLE_AFTER_MINUTES,
    CONF_UNSTABLE_OUTAGES,
    CONF_UNSTABLE_WINDOW_MINUTES,
)
from custom_components.network_plus.model import UplinkEvent

from .conftest import FakeConsole, gateway

WAN = "binary_sensor.gateway_cable"
ACTIVE = "sensor.gateway_active_uplink"
EVENT = "event.gateway_internet"


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()


def _collect(entry: MockConfigEntry) -> list[UplinkEvent]:
    events: list[UplinkEvent] = []
    entry.runtime_data.coordinator.async_add_event_listener(events.append)
    return events


def _types(events: list[UplinkEvent], *wanted: str) -> list[str]:
    return [event.type for event in events if event.type in wanted]


def _unstable(hass: HomeAssistant) -> bool:
    state = hass.states.get(WAN)
    assert state is not None
    return bool(state.attributes["unstable"])


async def _outage(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
    minutes: float = 1,
) -> None:
    """The cable goes down for a moment and comes back, then time passes."""
    console.set_gateway(gateway(wan="offline", active="WAN_LTE_FAILOVER"))
    await _poll(hass, entry)
    console.set_gateway(gateway())
    await _poll(hass, entry)
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def _reload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.history.async_flush()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()


async def test_unstable_after_outages_in_window(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Three outages within half an hour make the uplink unstable, once."""
    events = _collect(setup_entry)
    await _outage(hass, setup_entry, console, freezer, 10)
    await _outage(hass, setup_entry, console, freezer, 10)
    assert not _unstable(hass)
    first = setup_entry.runtime_data.stability._outages["WAN"][0]
    await _outage(hass, setup_entry, console, freezer)
    assert _unstable(hass)
    assert _types(events, "uplink_unstable") == ["uplink_unstable"]
    unstable = next(e for e in events if e.type == "uplink_unstable").attributes
    assert unstable == {
        "uplink": "WAN",
        "uplink_name": "Cable",
        "outages": 3,
        "window_minutes": 30,
        "since": first.isoformat(),
    }
    history = setup_entry.runtime_data.history
    assert [e["type"] for e in history.events if e["type"] == "uplink_unstable"] == [
        "uplink_unstable"
    ]
    # A fourth outage keeps it unstable without a second event
    await _outage(hass, setup_entry, console, freezer)
    assert _types(events, "uplink_unstable") == ["uplink_unstable"]
    assert setup_entry.runtime_data.stability.unstable["WAN"].outages == 4


async def test_stable_again_after_quiet_time(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """An hour without outage makes it stable again, with the count and the duration."""
    events = _collect(setup_entry)
    for _ in range(3):
        await _outage(hass, setup_entry, console, freezer, 5)
    assert _unstable(hass)
    freezer.tick(timedelta(minutes=50))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _unstable(hass)
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not _unstable(hass)
    assert _types(events, "uplink_unstable", "uplink_stable") == [
        "uplink_unstable",
        "uplink_stable",
    ]
    stable = events[-1].attributes
    assert stable["outages"] == 3
    assert stable["uplink_name"] == "Cable"
    assert stable["unstable_minutes"] == 70


async def test_outages_spread_out_do_not_count(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Outages further apart than the window never make the uplink unstable."""
    events = _collect(setup_entry)
    for _ in range(4):
        await _outage(hass, setup_entry, console, freezer, 20)
    assert not _unstable(hass)
    assert _types(events, "uplink_unstable") == []


async def test_brief_failover_counts_for_the_preferred_uplink(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A failover that ended between two polls counts as an outage of the preferred uplink."""
    await _outage(hass, setup_entry, console, freezer)
    await _outage(hass, setup_entry, console, freezer)
    # A failover and return between two polls, well after the last switch seen;
    # it counts once no switch followed within the tolerance
    freezer.tick(timedelta(minutes=2))
    moment = int(dt_util.utcnow().timestamp() * 1000) - 10_000
    console.set_gateway(gateway(transition=moment))
    await _poll(hass, setup_entry)
    freezer.tick(timedelta(seconds=30))
    await _poll(hass, setup_entry)
    assert _unstable(hass)


async def test_detection_off(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """With 0 outages the detection is off."""
    hass.config_entries.async_update_entry(setup_entry, options={CONF_UNSTABLE_OUTAGES: 0})
    await _reload(hass, setup_entry)
    events = _collect(setup_entry)
    for _ in range(5):
        await _outage(hass, setup_entry, console, freezer)
    assert not _unstable(hass)
    assert _types(events, "uplink_unstable") == []


async def test_drill_is_no_outage(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Switching the preferred uplink off on purpose is no outage."""
    setup_admin_entry.runtime_data.coordinator.start_drill()
    for _ in range(3):
        await _outage(hass, setup_admin_entry, console, freezer)
    assert not _unstable(hass)


async def test_unstable_survives_a_restart(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """After a reload an unstable uplink stays unstable, without a second event."""
    for _ in range(3):
        await _outage(hass, setup_entry, console, freezer, 5)
    await _reload(hass, setup_entry)
    events = _collect(setup_entry)
    assert _unstable(hass)
    phase = setup_entry.runtime_data.stability.unstable["WAN"]
    assert phase.outages == 3
    assert events == []
    # The quiet time still counts from the last outage
    freezer.tick(timedelta(minutes=55))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not _unstable(hass)
    assert _types(events, "uplink_stable") == ["uplink_stable"]


async def test_stable_while_stopped(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """An uplink that became stable while Home Assistant was stopped is announced at the start."""
    for _ in range(3):
        await _outage(hass, setup_entry, console, freezer, 5)
    await setup_entry.runtime_data.history.async_flush()
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    await hass.async_block_till_done()
    freezer.tick(timedelta(hours=2))
    assert await hass.config_entries.async_setup(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert not _unstable(hass)
    history = setup_entry.runtime_data.history
    assert history.events[-1]["type"] == "uplink_stable"
    assert hass.states.get(EVENT).attributes["event_type"] == "uplink_stable"  # type: ignore[union-attr]


async def test_detection_switched_off_ends_an_unstable_uplink(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Switching the detection off ends an unstable uplink with the next start."""
    for _ in range(3):
        await _outage(hass, setup_entry, console, freezer, 5)
    hass.config_entries.async_update_entry(setup_entry, options={CONF_UNSTABLE_OUTAGES: 0})
    await _reload(hass, setup_entry)
    assert not _unstable(hass)
    assert setup_entry.runtime_data.history.events[-1]["type"] == "uplink_stable"


async def test_settings_apply(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Outages, window and quiet time come from the settings."""
    hass.config_entries.async_update_entry(
        setup_entry,
        options={
            CONF_UNSTABLE_OUTAGES: 2,
            CONF_UNSTABLE_WINDOW_MINUTES: 5,
            CONF_STABLE_AFTER_MINUTES: 10,
        },
    )
    await _reload(hass, setup_entry)
    await _outage(hass, setup_entry, console, freezer, 6)
    await _outage(hass, setup_entry, console, freezer, 1)
    assert not _unstable(hass)
    await _outage(hass, setup_entry, console, freezer, 1)
    assert _unstable(hass)
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not _unstable(hass)


def _lost(hass: HomeAssistant) -> bool:
    state = hass.states.get(ACTIVE)
    assert state is not None
    return bool(state.attributes["internet_lost"])


async def test_internet_lost_after_delay(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Every uplink offline for three minutes is the internet lost; one back ends it."""
    events = _collect(setup_entry)
    console.set_gateway(gateway(wan="offline", lte="offline"))
    await _poll(hass, setup_entry)
    started = dt_util.utcnow()
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not _lost(hass)
    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _lost(hass)
    lost = [e for e in events if e.type == "internet_lost"]
    assert lost == [UplinkEvent("internet_lost", {"since": started.isoformat()})]
    # Still lost with the next poll: no second event
    await _poll(hass, setup_entry)
    assert len(_types(events, "internet_lost")) == 1
    freezer.tick(timedelta(minutes=1))
    console.set_gateway(gateway(wan="offline", active="WAN_LTE_FAILOVER"))
    await _poll(hass, setup_entry)
    assert not _lost(hass)
    restored = events[-1]
    assert restored.type == "internet_restored"
    assert restored.attributes == {"since": started.isoformat(), "seconds": 240}
    history = setup_entry.runtime_data.history
    kinds = [e["type"] for e in history.events if e["type"].startswith("internet_")]
    assert kinds == ["internet_lost", "internet_restored"]


async def test_short_loss_is_not_announced(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Every uplink offline for less than the delay announces nothing."""
    events = _collect(setup_entry)
    console.set_gateway(gateway(wan="offline", lte="offline"))
    await _poll(hass, setup_entry)
    freezer.tick(timedelta(minutes=2))
    console.set_gateway(gateway())
    await _poll(hass, setup_entry)
    freezer.tick(timedelta(minutes=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _types(events, "internet_lost", "internet_restored") == []


async def test_internet_lost_at_once(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
) -> None:
    """With a delay of 0 the internet is lost as soon as every uplink is offline."""
    hass.config_entries.async_update_entry(setup_entry, options={CONF_INTERNET_LOST_MINUTES: 0})
    await _reload(hass, setup_entry)
    console.set_gateway(gateway(wan="offline", lte="offline"))
    await _poll(hass, setup_entry)
    assert _lost(hass)


async def test_internet_lost_survives_a_restart(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A lost internet stays lost after a reload; back, it is announced with its start."""
    console.set_gateway(gateway(wan="offline", lte="offline"))
    await _poll(hass, setup_entry)
    started = dt_util.utcnow()
    freezer.tick(timedelta(minutes=3))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _lost(hass)
    await _reload(hass, setup_entry)
    events = _collect(setup_entry)
    assert _lost(hass)
    console.set_gateway(gateway())
    await _poll(hass, setup_entry)
    assert not _lost(hass)
    assert events[-1].type == "internet_restored"
    assert events[-1].attributes["since"] == started.isoformat()


async def test_stuck_backup_is_not_offline(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A backup the gateway reports offline although it works keeps the internet."""
    events = _collect(setup_entry)
    console.set_gateway(gateway(lte="offline"))
    await _poll(hass, setup_entry)
    freezer.tick(timedelta(minutes=30))
    await _poll(hass, setup_entry)
    assert "WAN_LTE_FAILOVER" in setup_entry.runtime_data.coordinator.stale
    console.set_gateway(gateway(wan="offline", lte="offline", active="WAN_LTE_FAILOVER"))
    await _poll(hass, setup_entry)
    freezer.tick(timedelta(minutes=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not _lost(hass)
    assert _types(events, "internet_lost") == []


async def test_unknown_uplink_is_not_offline(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """An uplink without known status does not count as offline; a failed poll changes nothing."""
    stability = setup_entry.runtime_data.stability
    console.set_gateway(gateway(wan="offline", lte="unknown"))
    await _poll(hass, setup_entry)
    assert stability._offline_since is None
    coordinator = setup_entry.runtime_data.coordinator
    console.set_gateway(gateway(wan="offline", lte="offline"))
    coordinator.data = coordinator._build()
    coordinator.last_update_success = False
    stability._check_lost()
    assert stability._offline_since is None
    coordinator.last_update_success = True


def _history_item(kind: str, at: Any, **fields: Any) -> dict[str, Any]:
    return {"at": at.isoformat(), "type": kind, **fields}


async def test_history_without_uplink_is_skipped(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
) -> None:
    """History entries without a time or an uplink do not count."""
    history = setup_entry.runtime_data.history
    now = dt_util.utcnow()
    history.events.extend(
        [
            {"at": "junk", "type": "uplink_down", "uplink": "WAN"},
            _history_item("uplink_down", now, uplink=None),
            _history_item("uplink_unstable", now, uplink="WAN"),
        ]
    )
    history._changed()
    await _reload(hass, setup_entry)
    phase = setup_entry.runtime_data.stability.unstable["WAN"]
    assert (phase.outages, phase.since, phase.last) == (1, now, now)


async def test_seed_reads_the_whole_history(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
) -> None:
    """Ended unstable times and a lost internet that came back are over after a start."""
    history = setup_entry.runtime_data.history
    now = dt_util.utcnow()
    before = now - timedelta(minutes=10)
    history.events.extend(
        [
            _history_item("brief_failover", before),
            _history_item("uplink_unstable", before, uplink="WAN", since=before.isoformat()),
            _history_item("uplink_stable", now, uplink="WAN"),
            _history_item("internet_lost", before, since=before.isoformat()),
            _history_item("internet_restored", now),
        ]
    )
    history._changed()
    await _reload(hass, setup_entry)
    stability = setup_entry.runtime_data.stability
    assert stability.unstable == {}
    assert stability.lost_since is None
    assert stability._outages["WAN"] == [before]


async def test_event_without_uplink_is_skipped(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
) -> None:
    """An outage without an uplink key counts for nothing."""
    setup_entry.runtime_data.coordinator.emit([UplinkEvent("uplink_down", {})])
    assert setup_entry.runtime_data.stability._outages == {}
