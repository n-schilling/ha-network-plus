"""Tests for the switch "Enforce backup"."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    MockUser,
    async_capture_events,
    async_fire_time_changed,
)

from homeassistant.components.switch import (
    DOMAIN as SWITCH_DOMAIN,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized
from homeassistant.util import dt as dt_util

from custom_components.network_plus.api import (
    NetworkAuthError,
    NetworkError,
    NetworkPermissionError,
    NetworkWriteUnknownError,
)
from custom_components.network_plus.const import (
    CONF_AUTO_OFF_MINUTES,
    CONF_DRILL,
    CONF_ENFORCED_AT,
    CONF_ENFORCED_WAN_TYPE,
    CONF_LTE_BILLING_DAY,
    CONF_LTE_LIMIT_PERCENT,
    DRILL_RETURN_GRACE,
    EVENT_DRILL,
)

from .conftest import TRANSITION, FakeConsole, gateway, lte_device, sync

SWITCH = "switch.gateway_enforce_backup_uplink"
EVENT = "event.gateway_internet"


async def _turn(hass: HomeAssistant, service: str) -> None:
    await hass.services.async_call(SWITCH_DOMAIN, service, {ATTR_ENTITY_ID: SWITCH}, blocking=True)
    await hass.async_block_till_done()


BACKUP = "binary_sensor.gateway_backup_uplink_active"


async def _poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()


async def test_no_switch_without_admin(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    """Without the admin opt-in there is no switch, and the coordinator refuses to write."""
    assert hass.states.get(SWITCH) is None
    with pytest.raises(HomeAssistantError, match="admin"):
        await setup_entry.runtime_data.coordinator.async_set_wan_type("WAN", "disabled")


async def test_switch_on_and_off(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Switching on disables the preferred uplink and remembers its type; off restores it."""
    assert hass.states.get(SWITCH).state == STATE_OFF  # type: ignore[union-attr]
    await _turn(hass, SERVICE_TURN_ON)
    assert console.writes == [("net-wan", "disabled")]
    assert hass.states.get(SWITCH).state == STATE_ON  # type: ignore[union-attr]
    assert setup_admin_entry.data[CONF_ENFORCED_WAN_TYPE] == "dhcp"
    attrs = hass.states.get(SWITCH).attributes  # type: ignore[union-attr]
    assert attrs["enforced_since"] is not None
    assert attrs["auto_off_at"] > attrs["enforced_since"]
    # The admin credentials were used for the write, the read-only ones for the rest
    assert ("192.0.2.1", "netadmin", "admin-secret") in console.created_with

    await _turn(hass, SERVICE_TURN_OFF)
    assert console.writes[-1] == ("net-wan", "dhcp")
    assert hass.states.get(SWITCH).state == STATE_OFF  # type: ignore[union-attr]
    assert CONF_ENFORCED_WAN_TYPE not in setup_admin_entry.data
    assert hass.states.get(SWITCH).attributes["enforced_since"] is None  # type: ignore[union-attr]


async def test_auto_off(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The preferred uplink comes back by itself after the configured time."""
    hass.config_entries.async_update_entry(setup_admin_entry, options={CONF_AUTO_OFF_MINUTES: 5})
    await hass.async_block_till_done()
    await _turn(hass, SERVICE_TURN_ON)
    freezer.tick(timedelta(minutes=4, seconds=59))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == STATE_ON  # type: ignore[union-attr]
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert console.writes[-1] == ("net-wan", "dhcp")
    assert hass.states.get(SWITCH).state == STATE_OFF  # type: ignore[union-attr]


async def test_auto_off_retries_after_a_failed_write(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A failed switch-back is tried again a minute later."""
    await _turn(hass, SERVICE_TURN_ON)
    console.write_error = NetworkError("busy")
    freezer.tick(timedelta(minutes=15, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == STATE_ON  # type: ignore[union-attr]
    console.write_error = None
    freezer.tick(timedelta(minutes=1, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == STATE_OFF  # type: ignore[union-attr]


async def test_auto_off_survives_a_restart(
    hass: HomeAssistant, console: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """An enforcement older than the auto-off time is undone right after setup."""
    console.configs[0]["wan_type"] = "disabled"
    started = (dt_util.utcnow() - timedelta(minutes=30)).isoformat()
    admin_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        admin_entry,
        data={**admin_entry.data, CONF_ENFORCED_WAN_TYPE: "pppoe", CONF_ENFORCED_AT: started},
    )
    assert await hass.config_entries.async_setup(admin_entry.entry_id)
    await hass.async_block_till_done()
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert console.writes == [("net-wan", "pppoe")]
    assert hass.states.get(SWITCH).state == STATE_OFF  # type: ignore[union-attr]


async def test_refuses_while_backup_active(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """While the backup carries the traffic the switch does nothing."""
    await console.push(hass, sync(gateway(wan="offline", active="WAN_LTE_FAILOVER")))
    with pytest.raises(ServiceValidationError, match="already"):
        await _turn(hass, SERVICE_TURN_ON)
    assert console.writes == []


async def test_refuses_near_the_data_plan_limit(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """From the configured LTE usage on the switch refuses; a lower limit can be set."""
    console.devices[2] = lte_device(rx=6_500_000_000, tx=0)  # 81 % of 8 GB
    await _poll(hass, setup_admin_entry)
    with pytest.raises(ServiceValidationError, match="81 %"):
        await _turn(hass, SERVICE_TURN_ON)
    assert console.writes == []
    hass.config_entries.async_update_entry(
        setup_admin_entry, options={CONF_LTE_LIMIT_PERCENT: 90, CONF_AUTO_OFF_MINUTES: 15}
    )
    await hass.async_block_till_done()
    await _turn(hass, SERVICE_TURN_ON)
    assert console.writes == [("net-wan", "disabled")]


async def test_refuses_by_the_higher_lte_count(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """With a billing day the console's calendar month counts too: its own limit goes by it."""
    console.devices[2] = lte_device(rx=6_500_000_000, tx=0)  # 81 % of 8 GB this month
    console.report_error = NetworkError("not readable")  # the billing period stays unknown
    hass.config_entries.async_update_entry(
        setup_admin_entry, options={CONF_LTE_BILLING_DAY: 15, CONF_AUTO_OFF_MINUTES: 15}
    )
    await hass.async_block_till_done()
    await _poll(hass, setup_admin_entry)
    with pytest.raises(ServiceValidationError, match="81 %"):
        await _turn(hass, SERVICE_TURN_ON)
    assert console.writes == []


@pytest.mark.parametrize(
    ("error", "match"),
    [
        (NetworkAuthError("no"), "rejected the admin credentials"),
        (NetworkPermissionError("403"), "may not change"),
        (NetworkError("boom"), "did not take the change: boom"),
    ],
)
async def test_write_errors(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    error: Exception,
    match: str,
) -> None:
    """Errors of the console come back as readable errors."""
    console.write_error = error
    with pytest.raises(HomeAssistantError, match=match):
        await _turn(hass, SERVICE_TURN_ON)
    assert hass.states.get(SWITCH).state == STATE_OFF  # type: ignore[union-attr]


async def test_console_keeps_another_type(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A write the console silently ignores is an error."""
    console.configs[0]["_id"] = "net-other"
    await _poll(hass, setup_admin_entry)
    console.configs[0]["_id"] = "net-wan"  # the fake now returns "" for net-other
    with pytest.raises(HomeAssistantError, match="kept nothing"):
        await _turn(hass, SERVICE_TURN_ON)


async def test_unavailable_without_configuration(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Without the uplink in the console's configuration the switch is unavailable."""
    del console.configs[0]["_id"]
    await _poll(hass, setup_admin_entry)
    assert hass.states.get(SWITCH).state == STATE_UNAVAILABLE  # type: ignore[union-attr]
    with pytest.raises(HomeAssistantError, match="not found"):
        await setup_admin_entry.runtime_data.coordinator.async_set_wan_type("WAN", "disabled")


async def test_without_uplinks(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Without a preferred uplink the switch is unavailable and refuses to switch."""
    raw = gateway()
    raw["last_wan_status"] = {}
    await console.push(hass, sync(raw))
    assert hass.states.get(SWITCH).state == STATE_UNAVAILABLE  # type: ignore[union-attr]
    # Home Assistant does not deliver service calls to an unavailable entity;
    # the methods themselves still refuse cleanly
    entity = hass.data["entity_components"]["switch"].get_entity(SWITCH)
    with pytest.raises(HomeAssistantError, match="not found"):
        await entity.async_turn_on()
    with pytest.raises(HomeAssistantError, match="not found"):
        await entity.async_turn_off()


async def test_unknown_wan_type(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A configuration without a WAN type leaves the switch's state unknown."""
    del console.configs[0]["wan_type"]
    await _poll(hass, setup_admin_entry)
    assert hass.states.get(SWITCH).state == STATE_UNKNOWN  # type: ignore[union-attr]


async def test_timer_does_nothing_when_already_off(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Switched back by hand in the console, the timer has nothing left to do."""
    await _turn(hass, SERVICE_TURN_ON)
    console.configs[0]["wan_type"] = "dhcp"
    await _poll(hass, setup_admin_entry)
    assert hass.states.get(SWITCH).state == STATE_OFF  # type: ignore[union-attr]
    writes = len(console.writes)
    freezer.tick(timedelta(minutes=16))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(console.writes) == writes


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


async def test_drill_protocol(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A drill times the failover and the return and counts the LTE data it cost."""
    coordinator = setup_admin_entry.runtime_data.coordinator
    events = async_capture_events(hass, EVENT_DRILL)
    assert coordinator.drill is None
    await _turn(hass, SERVICE_TURN_ON)
    started = dt_util.utcnow()
    assert coordinator.drill.started_at == started  # type: ignore[union-attr]
    assert coordinator.drill.completed is False  # type: ignore[union-attr]
    assert setup_admin_entry.data[CONF_DRILL]["usage_start"] == 1_500_000

    freezer.tick(timedelta(seconds=15))
    failed_over = gateway(wan="offline", active="WAN_LTE_FAILOVER", transition=TRANSITION + 1000)
    console.set_gateway(failed_over)
    await console.push(hass, sync(failed_over))
    assert coordinator.drill.failover_seconds == 15.0  # type: ignore[union-attr]
    assert coordinator.drill.restore_seconds is None  # type: ignore[union-attr]
    assert hass.states.get(BACKUP).attributes["drill"] is True  # type: ignore[union-attr]
    # Data flows over LTE meanwhile
    console.devices[2] = lte_device(rx=2_000_000, tx=500_000)
    await _poll(hass, setup_admin_entry)

    freezer.tick(timedelta(seconds=60))
    await _turn(hass, SERVICE_TURN_OFF)
    assert setup_admin_entry.data[CONF_DRILL]["ended_at"] == dt_util.utcnow().isoformat()
    # The uplink is on its way back: still on purpose
    await _poll(hass, setup_admin_entry)
    assert hass.states.get(BACKUP).state == "on"  # type: ignore[union-attr]
    assert hass.states.get(BACKUP).attributes["drill"] is True  # type: ignore[union-attr]
    freezer.tick(timedelta(seconds=12))
    back = gateway(transition=TRANSITION + 2000)
    console.set_gateway(back)
    await console.push(hass, sync(back))
    await hass.async_block_till_done()
    attributes = {
        "started_at": started.isoformat(),
        "failover_seconds": 15.0,
        "restore_seconds": 12.0,
        "data_used_bytes": 1_000_000,
        "on_backup_at": (started + timedelta(seconds=15)).isoformat(),
        "switched_back_at": (started + timedelta(seconds=75)).isoformat(),
        "back_at": (started + timedelta(seconds=87)).isoformat(),
        "speedtest": False,
        "result_at": None,
        "download": None,
        "upload": None,
        "ping": None,
        "error": None,
    }
    event = hass.states.get(EVENT)
    assert event.attributes["event_type"] == "drill_completed"  # type: ignore[union-attr]
    assert {key: event.attributes[key] for key in attributes} == attributes  # type: ignore[union-attr]
    # The bus event for the logbook and the page
    assert [e.data for e in events] == [
        {"entry_id": setup_admin_entry.entry_id, "gateway": "Gateway", **attributes}
    ]
    kept = {k: v for k, v in attributes.items() if k != "started_at"}
    assert setup_admin_entry.runtime_data.history.drills == [{"at": started.isoformat(), **kept}]
    # Another return changes nothing
    await console.push(hass, sync(failed_over))
    await console.push(hass, sync(back))
    await hass.async_block_till_done()
    assert len(events) == 1


async def test_backup_that_outlasts_a_drill_is_no_drill(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A backup that carries on long after the switch-back is an outage, not a drill."""
    assert hass.states.get(BACKUP).attributes["drill"] is False  # type: ignore[union-attr]
    await _turn(hass, SERVICE_TURN_ON)
    failed_over = gateway(wan="offline", active="WAN_LTE_FAILOVER", transition=TRANSITION + 1000)
    console.set_gateway(failed_over)
    await console.push(hass, sync(failed_over))
    freezer.tick(timedelta(seconds=30))
    await _turn(hass, SERVICE_TURN_OFF)
    freezer.tick(DRILL_RETURN_GRACE - timedelta(seconds=1))
    await _poll(hass, setup_admin_entry)
    assert hass.states.get(BACKUP).attributes["drill"] is True  # type: ignore[union-attr]
    freezer.tick(timedelta(seconds=1))
    await _poll(hass, setup_admin_entry)
    assert hass.states.get(BACKUP).state == "on"  # type: ignore[union-attr]
    assert hass.states.get(BACKUP).attributes["drill"] is False  # type: ignore[union-attr]


async def test_failover_after_a_drill_without_failover_is_no_drill(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Switched back before the gateway left the uplink: an outage right after is an outage."""
    await _turn(hass, SERVICE_TURN_ON)
    await _turn(hass, SERVICE_TURN_OFF)
    failed_over = gateway(wan="offline", active="WAN_LTE_FAILOVER", transition=TRANSITION + 1000)
    console.set_gateway(failed_over)
    await console.push(hass, sync(failed_over))
    assert hass.states.get(BACKUP).state == "on"  # type: ignore[union-attr]
    assert hass.states.get(BACKUP).attributes["drill"] is False  # type: ignore[union-attr]


async def test_drill_back_before_the_switch_back(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Switched back by hand in the console: the drill completes without a restore time."""
    await _turn(hass, SERVICE_TURN_ON)
    failed_over = gateway(wan="offline", active="WAN_LTE_FAILOVER", transition=TRANSITION + 1000)
    console.set_gateway(failed_over)
    await console.push(hass, sync(failed_over))
    freezer.tick(timedelta(seconds=30))
    await console.push(hass, sync(gateway(transition=TRANSITION + 2000)))
    drill = setup_admin_entry.runtime_data.coordinator.drill
    assert drill.completed is True  # type: ignore[union-attr]
    assert drill.restore_seconds is None  # type: ignore[union-attr]
    assert drill.failover_seconds == 0.0  # type: ignore[union-attr]
    assert hass.states.get(EVENT).attributes["event_type"] == "drill_completed"  # type: ignore[union-attr]


async def test_drill_keeps_running_when_the_switch_back_fails(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A switch-back the console refuses does not end the drill."""
    await _turn(hass, SERVICE_TURN_ON)
    console.write_error = NetworkError("busy")
    with pytest.raises(HomeAssistantError):
        await _turn(hass, SERVICE_TURN_OFF)
    assert setup_admin_entry.data[CONF_DRILL]["ended_at"] is None
    console.write_error = None
    await _turn(hass, SERVICE_TURN_OFF)
    assert setup_admin_entry.data[CONF_DRILL]["ended_at"] is not None


async def test_failed_switch_off_keeps_the_timer(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A switch-off the console refuses leaves the automatic switch-back armed."""
    await _turn(hass, SERVICE_TURN_ON)
    console.write_error = NetworkError("busy")
    with pytest.raises(HomeAssistantError):
        await _turn(hass, SERVICE_TURN_OFF)
    console.write_error = None
    freezer.tick(timedelta(minutes=15, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert console.writes[-1] == ("net-wan", "dhcp")
    assert hass.states.get(SWITCH).state == STATE_OFF  # type: ignore[union-attr]


async def test_drill_survives_a_restart(
    hass: HomeAssistant, console: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """The last drill comes back from the entry; unreadable data gives none."""
    admin_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        admin_entry,
        data={
            **admin_entry.data,
            CONF_DRILL: {
                "started_at": "2024-01-01T12:00:00+00:00",
                "usage_start": 10,
                "failover_at": "2024-01-01T12:00:20+00:00",
                "ended_at": "2024-01-01T12:05:00+00:00",
                "restored_at": "2024-01-01T12:05:15+00:00",
                "usage_end": 40_000_010,
            },
        },
    )
    assert await hass.config_entries.async_setup(admin_entry.entry_id)
    await hass.async_block_till_done()
    drill = admin_entry.runtime_data.coordinator.drill
    assert drill.started_at.isoformat() == "2024-01-01T12:00:00+00:00"  # type: ignore[union-attr]
    assert (drill.failover_seconds, drill.restore_seconds) == (20.0, 15.0)  # type: ignore[union-attr]
    assert drill.data_used == 40_000_000  # type: ignore[union-attr]
    hass.config_entries.async_update_entry(admin_entry, data={**admin_entry.data, CONF_DRILL: "x"})
    await hass.config_entries.async_reload(admin_entry.entry_id)
    await hass.async_block_till_done()
    assert admin_entry.runtime_data.coordinator.drill is None


async def test_write_of_unknown_outcome_keeps_the_timer(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The console took the write, but the check after it failed: the timer still switches back."""
    console.write_unknown = NetworkWriteUnknownError("written, not read back (HTTP 502)")
    with pytest.raises(HomeAssistantError, match="did not confirm the change"):
        await _turn(hass, SERVICE_TURN_ON)
    assert console.writes == [("net-wan", "disabled")]
    assert CONF_ENFORCED_AT in setup_admin_entry.data
    # The drill began before the write
    assert setup_admin_entry.data[CONF_DRILL]["started_at"] is not None
    console.write_unknown = None
    await _poll(hass, setup_admin_entry)
    assert hass.states.get(SWITCH).state == STATE_ON  # type: ignore[union-attr]
    freezer.tick(timedelta(minutes=15, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert console.writes[-1] == ("net-wan", "dhcp")
    assert hass.states.get(SWITCH).state == STATE_OFF  # type: ignore[union-attr]
    assert CONF_ENFORCED_AT not in setup_admin_entry.data


async def test_refused_write_leaves_nothing_behind(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A write the console refused forgets the start, the timer and the new drill."""
    console.write_error = NetworkPermissionError("403")
    with pytest.raises(HomeAssistantError, match="may not change"):
        await _turn(hass, SERVICE_TURN_ON)
    assert CONF_ENFORCED_AT not in setup_admin_entry.data
    assert CONF_ENFORCED_WAN_TYPE not in setup_admin_entry.data
    assert CONF_DRILL not in setup_admin_entry.data
    attrs = hass.states.get(SWITCH).attributes  # type: ignore[union-attr]
    assert attrs["enforced_since"] is None and attrs["auto_off_at"] is None
    console.write_error = None
    freezer.tick(timedelta(minutes=16))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert console.writes == []


async def test_auto_off_while_the_state_is_unknown(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """An unknown state at the end of the time does not keep the uplink off."""
    await _turn(hass, SERVICE_TURN_ON)
    del console.configs[0]["wan_type"]
    await _poll(hass, setup_admin_entry)
    assert hass.states.get(SWITCH).state == STATE_UNKNOWN  # type: ignore[union-attr]
    freezer.tick(timedelta(minutes=15, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert console.writes[-1] == ("net-wan", "dhcp")
    assert CONF_ENFORCED_AT not in setup_admin_entry.data


async def test_switched_on_in_the_console_forgets_the_start(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
) -> None:
    """Someone switched the uplink on in the console: a later restart must not touch it."""
    await _turn(hass, SERVICE_TURN_ON)
    console.configs[0]["wan_type"] = "dhcp"
    await _poll(hass, setup_admin_entry)
    assert CONF_ENFORCED_AT not in setup_admin_entry.data
    assert setup_admin_entry.data[CONF_DRILL]["ended_at"] is not None
    # Later switched off on purpose in the console, then Home Assistant restarts
    console.configs[0]["wan_type"] = "disabled"
    writes = len(console.writes)
    await hass.config_entries.async_reload(setup_admin_entry.entry_id)
    await hass.async_block_till_done()
    assert len(console.writes) == writes


async def test_switch_off_without_a_start_writes_nothing_while_on(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Turning the switch off while the uplink is on does not write a guessed type."""
    await _turn(hass, SERVICE_TURN_OFF)
    assert console.writes == []
    # Unknown state and nothing remembered: nothing to restore
    del console.configs[0]["wan_type"]
    await _poll(hass, setup_admin_entry)
    with pytest.raises(HomeAssistantError, match="not found"):
        await _turn(hass, SERVICE_TURN_OFF)
    assert console.writes == []


async def test_guard_while_the_console_limit_is_off(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The plan size set in the console still guards when its data limit is turned off."""
    console.devices[2] = {**lte_device(rx=6_500_000_000, tx=0), "lte_data_limit_enabled": False}
    await _poll(hass, setup_admin_entry)
    with pytest.raises(ServiceValidationError, match="81 %"):
        await _turn(hass, SERVICE_TURN_ON)
    assert console.writes == []


async def test_only_administrators_switch(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    hass_admin_user: MockUser,
) -> None:
    """A user without administrator rights may not switch; administrators and automations may."""
    # A user of the group "Users": may control entities, is no administrator
    user = await hass.auth.async_create_user("Visitor", group_ids=["system-users"])
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: SWITCH},
            blocking=True,
            context=Context(user_id=user.id),
        )
    assert console.writes == []
    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: SWITCH},
        blocking=True,
        context=Context(user_id=hass_admin_user.id),
    )
    assert console.writes == [("net-wan", "disabled")]
    await _turn(hass, SERVICE_TURN_OFF)  # no user: an automation
    assert console.writes[-1] == ("net-wan", "dhcp")
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_OFF,
            {ATTR_ENTITY_ID: SWITCH},
            blocking=True,
            context=Context(user_id="no-such-user"),
        )


async def test_refused_write_keeps_the_last_drill(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The page keeps showing the last real drill after an attempt the console refused."""
    await _turn(hass, SERVICE_TURN_ON)
    await _turn(hass, SERVICE_TURN_OFF)
    drill = setup_admin_entry.data[CONF_DRILL]
    console.write_error = NetworkError("busy")
    with pytest.raises(HomeAssistantError):
        await _turn(hass, SERVICE_TURN_ON)
    assert setup_admin_entry.data[CONF_DRILL] == drill
    assert setup_admin_entry.runtime_data.coordinator.drill.as_dict() == drill  # type: ignore[union-attr]


async def test_timer_without_anything_enforced(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A timer that finds nothing enforced and the uplink on does nothing."""
    setup_admin_entry.runtime_data.coordinator.arm_auto_off(timedelta(seconds=1))
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert console.writes == []


async def test_switched_off_in_the_console_is_not_guessed(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Off in the console without a start here: only the console knows the type to restore."""
    console.configs[0]["wan_type"] = "disabled"
    await _poll(hass, setup_admin_entry)
    assert hass.states.get(SWITCH).state == STATE_ON  # type: ignore[union-attr]
    with pytest.raises(HomeAssistantError, match="switched off in the console"):
        await _turn(hass, SERVICE_TURN_OFF)
    with pytest.raises(ServiceValidationError, match="switched off in the console"):
        await _turn(hass, SERVICE_TURN_ON)
    assert console.writes == []
    assert CONF_ENFORCED_AT not in setup_admin_entry.data


async def test_remembered_start_without_type_is_not_guessed(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A start without its type (an entry edited by hand) writes nothing either."""
    console.configs[0]["wan_type"] = "disabled"
    hass.config_entries.async_update_entry(
        setup_admin_entry,
        data={**setup_admin_entry.data, CONF_ENFORCED_AT: dt_util.utcnow().isoformat()},
    )
    await _poll(hass, setup_admin_entry)
    with pytest.raises(HomeAssistantError, match="switched off in the console"):
        await _turn(hass, SERVICE_TURN_OFF)
    assert console.writes == []
