"""Tests for the LTE usage another entity reports, for example read from the provider."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import WebSocketGenerator

from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN, SERVICE_TURN_ON
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from custom_components.network_plus.const import (
    CONF_AUTO_OFF_MINUTES,
    CONF_LTE_EXTERNAL_MAX_HOURS,
    CONF_LTE_FORECAST_ENTITY,
    CONF_LTE_MIN_REMAINING_MB,
    CONF_LTE_REMAINING_ENTITY,
    CONF_LTE_TOTAL_ENTITY,
    CONF_LTE_USAGE_ENTITY,
)
from custom_components.network_plus.external import read_external, read_forecast, read_remaining
from custom_components.network_plus.model import (
    EXTERNAL_NO_TOTAL,
    EXTERNAL_NOT_A_NUMBER,
    EXTERNAL_NOT_FOUND,
    EXTERNAL_OLD_PERIOD,
    EXTERNAL_SEVERAL_DEVICES,
    EXTERNAL_STALE,
    EXTERNAL_UNAVAILABLE,
    EXTERNAL_UNIT,
    SOURCE_EXTERNAL,
    SOURCE_UNIFI,
    ExternalUsage,
    apply_external,
    parse_lte,
)

from .conftest import LTE_MAC, FakeConsole, lte_device

USED = "sensor.plan_used"
REMAINING = "sensor.plan_remaining"
TOTAL = "sensor.plan_total"
FORECAST = "binary_sensor.plan_runs_short"
LTE_PERCENT = "sensor.lte_backup_lte_data_used"
LTE_USAGE = "sensor.lte_backup_lte_data_this_month"
LTE_LIMIT = "sensor.lte_backup_lte_data_limit"
SWITCH = "switch.gateway_enforce_backup_uplink"
GB = {"unit_of_measurement": "GB", "device_class": "data_size"}
NOW = datetime(2026, 10, 18, 12, tzinfo=UTC)
PERIOD = datetime(2026, 10, 1, tzinfo=UTC)
DAY = timedelta(hours=25)


async def _setup(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory | None,
    options: dict[str, Any] | None = None,
) -> None:
    """Set up with the entities set; the provider reports 2 of 10 GB.

    With ``freezer`` on 18 October; without it now (the websocket client's
    token is not valid at another time).
    """
    if freezer is not None:
        freezer.move_to(NOW)
    hass.states.async_set(USED, "2", GB)
    hass.states.async_set(TOTAL, "10", GB)
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry,
        options=options
        if options is not None
        else {CONF_LTE_USAGE_ENTITY: USED, CONF_LTE_TOTAL_ENTITY: TOTAL},
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _attributes(hass: HomeAssistant, entity_id: str) -> dict[str, Any]:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return dict(state.attributes)


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


async def test_usage_and_size_from_the_entities(
    hass: HomeAssistant,
    console: FakeConsole,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The provider's usage and plan size count; the console's count stays an attribute."""
    await _setup(hass, config_entry, freezer)
    assert _state(hass, LTE_USAGE) == "2.0"
    usage = _attributes(hass, LTE_USAGE)
    assert usage["state_class"] == "total"
    # The period starts at midnight in the console's (here Home Assistant's) zone
    assert usage["last_reset"] == "2026-10-01T00:00:00-07:00"
    assert usage["source"] == SOURCE_EXTERNAL
    assert usage["console_bytes"] == 1_500_000
    assert usage["external_reported_at"] == NOW
    assert usage["external_problem"] is None
    assert "month_bytes" not in usage
    assert _state(hass, LTE_PERCENT) == "20.0"
    assert _attributes(hass, LTE_PERCENT)["source"] == SOURCE_EXTERNAL
    assert _state(hass, LTE_LIMIT) == "10.0"
    # The console warns at 6 of 8 GB: the same share of the provider's size
    limit = _attributes(hass, LTE_LIMIT)
    assert (limit["warning_bytes"], limit["source"]) == (7_500_000_000, SOURCE_EXTERNAL)


async def test_follows_the_entity_and_falls_back(
    hass: HomeAssistant,
    console: FakeConsole,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A change of the entity counts at once; an unusable value leaves the console's count."""
    await _setup(hass, config_entry, freezer)
    hass.states.async_set(USED, "3.5", GB)
    await hass.async_block_till_done()
    assert _state(hass, LTE_USAGE) == "3.5"
    hass.states.async_set(USED, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    assert _state(hass, LTE_USAGE) == "0.0015"
    usage = _attributes(hass, LTE_USAGE)
    assert (usage["source"], usage["external_problem"]) == (SOURCE_UNIFI, EXTERNAL_UNAVAILABLE)
    # Without the provider's usage its size does not count either
    assert _state(hass, LTE_LIMIT) == "8.0"
    assert _attributes(hass, LTE_LIMIT)["source"] == SOURCE_UNIFI
    assert _attributes(hass, LTE_PERCENT)["source"] == SOURCE_UNIFI


async def test_too_old_after_the_hours(
    hass: HomeAssistant,
    console: FakeConsole,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A value not reported again within the hours set counts no longer, from the next poll."""
    await _setup(hass, config_entry, freezer)
    coordinator = config_entry.runtime_data.coordinator
    freezer.tick(timedelta(hours=25, seconds=1))
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    usage = _attributes(hass, LTE_USAGE)
    assert (usage["source"], usage["external_problem"]) == (SOURCE_UNIFI, EXTERNAL_STALE)
    # Written again unchanged, it is fresh again
    hass.states.async_set(USED, "2", GB, force_update=False)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert _attributes(hass, LTE_USAGE)["source"] == SOURCE_EXTERNAL


async def test_only_the_usage_entity(
    hass: HomeAssistant,
    console: FakeConsole,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Without an entity for the size, the console's data limit is the plan's size."""
    await _setup(hass, config_entry, freezer, {CONF_LTE_USAGE_ENTITY: USED})
    assert _state(hass, LTE_PERCENT) == "25.0"
    assert _state(hass, LTE_LIMIT) == "8.0"
    assert _attributes(hass, LTE_LIMIT)["warning_bytes"] == 6_000_000_000


async def test_without_entities_nothing_changes(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Without an entity set the sensors carry no source and the usage stays total increasing."""
    usage = _attributes(hass, LTE_USAGE)
    assert usage["state_class"] == "total_increasing"
    assert "source" not in usage
    assert "source" not in _attributes(hass, LTE_LIMIT)
    assert hass.states.get(LTE_PERCENT).attributes.get("source") is None  # type: ignore[union-attr]


async def test_rebuild_keeps_a_failing_poll(
    hass: HomeAssistant,
    console: FakeConsole,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A change of the entity while the poll fails does not bring the state back."""
    await _setup(hass, config_entry, freezer)
    coordinator = config_entry.runtime_data.coordinator
    coordinator.last_update_success = False
    before = coordinator.data
    hass.states.async_set(USED, "4", GB)
    await hass.async_block_till_done()
    assert coordinator.data is before


async def test_guard_takes_the_higher_share(
    hass: HomeAssistant,
    console: FakeConsole,
    admin_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The switch refuses by the provider's share, and by the console's when that is higher."""
    await _setup(
        hass,
        admin_entry,
        freezer,
        {
            CONF_LTE_USAGE_ENTITY: USED,
            CONF_LTE_TOTAL_ENTITY: TOTAL,
            CONF_AUTO_OFF_MINUTES: 15,
        },
    )
    hass.states.async_set(USED, "9", GB)
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError, match="90 %"):
        await hass.services.async_call(
            SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: SWITCH}, blocking=True
        )
    # The provider lags: the console's 81 % of its own limit counts as well
    hass.states.async_set(USED, "1", GB)
    console.devices[2] = lte_device(rx=6_500_000_000, tx=0)
    await admin_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError, match="81 %"):
        await hass.services.async_call(
            SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: SWITCH}, blocking=True
        )
    assert console.writes == []


async def test_page_shows_the_source(
    hass: HomeAssistant,
    console: FakeConsole,
    admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """The overview carries the source, the console's count and the entity's state."""
    await _setup(hass, admin_entry, None)
    reported = hass.states.get(USED).last_reported  # type: ignore[union-attr]
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "network_plus/overview"})
    lte = (await client.receive_json())["result"]["console"]["lte"][0]
    assert {key: lte[key] for key in ("used_bytes", "limit_bytes", "warning_bytes")} == {
        "used_bytes": 2_000_000_000,
        "limit_bytes": 10_000_000_000,
        "warning_bytes": 7_500_000_000,
    }
    assert lte["used_percent"] == 20
    assert lte["source"] == SOURCE_EXTERNAL
    assert lte["console_bytes"] == 1_500_000
    assert lte["external"] == {
        "entity_id": USED,
        "reported_at": reported.isoformat(),
        "problem": None,
        "total": True,
    }


async def _send(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator, message: dict[str, Any]
) -> dict[str, Any]:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(message)
    response = await client.receive_json()
    await hass.async_block_till_done()
    return response


async def test_settings_take_the_entities(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """An entity setting takes a sensor, reloads the console, and goes again when emptied."""
    entry = setup_admin_entry
    save = {"type": "network_plus/save_settings", "entry_id": entry.entry_id}
    response = await _send(
        hass, hass_ws_client, {"type": "network_plus/settings", "entry_id": entry.entry_id}
    )
    assert response["result"]["entities"] == {
        CONF_LTE_USAGE_ENTITY: None,
        CONF_LTE_REMAINING_ENTITY: None,
        CONF_LTE_TOTAL_ENTITY: None,
        CONF_LTE_FORECAST_ENTITY: None,
    }
    assert response["result"]["settings"][CONF_LTE_EXTERNAL_MAX_HOURS]["value"] == 25
    assert response["result"]["settings"][CONF_LTE_MIN_REMAINING_MB]["value"] == 1000
    hass.states.async_set(USED, "2", GB)
    response = await _send(
        hass, hass_ws_client, {**save, "settings": {CONF_LTE_USAGE_ENTITY: USED}}
    )
    assert response["result"]["entities"][CONF_LTE_USAGE_ENTITY] == USED
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.coordinator.lte_external
    assert _attributes(hass, LTE_USAGE)["state_class"] == "total"
    assert _state(hass, LTE_USAGE) == "2.0"
    # Something else than a sensor is refused; nothing is kept
    for wrong in ("light.kitchen", "not an entity", 5):
        response = await _send(
            hass, hass_ws_client, {**save, "settings": {CONF_LTE_TOTAL_ENTITY: wrong}}
        )
        assert response["error"]["code"] == "invalid_format"
    assert CONF_LTE_TOTAL_ENTITY not in entry.options
    response = await _send(hass, hass_ws_client, {**save, "settings": {CONF_LTE_USAGE_ENTITY: ""}})
    assert response["result"]["entities"][CONF_LTE_USAGE_ENTITY] is None
    assert CONF_LTE_USAGE_ENTITY not in entry.options
    assert not entry.runtime_data.coordinator.lte_external


async def test_settings_hours_apply_at_once(
    hass: HomeAssistant,
    console: FakeConsole,
    admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Fewer hours make an older value count no longer, without a reload or a poll."""
    await _setup(hass, admin_entry, None)
    # Reported two hours ago
    old = hass.states.get(USED)
    assert old is not None
    hass.states.async_set(USED, "2", GB, timestamp=old.last_reported_timestamp - 7200)
    response = await _send(
        hass,
        hass_ws_client,
        {
            "type": "network_plus/save_settings",
            "entry_id": admin_entry.entry_id,
            "settings": {CONF_LTE_EXTERNAL_MAX_HOURS: 1},
        },
    )
    assert response["success"]
    usage = _attributes(hass, LTE_USAGE)
    assert (usage["source"], usage["external_problem"]) == (SOURCE_UNIFI, EXTERNAL_STALE)


# ---- Reading the entity ----


def _read(hass: HomeAssistant, total: str | None = TOTAL) -> ExternalUsage:
    return read_external(hass, USED, total, DAY, PERIOD, NOW)


@pytest.mark.parametrize(
    ("value", "attributes", "used"),
    [
        ("2", GB, 2_000_000_000),
        ("1024", {"unit_of_measurement": "MiB"}, 1_073_741_824),
        ("1.5", {"unit_of_measurement": "GiB"}, 1_610_612_736),
        ("800", {"unit_of_measurement": "Mbit"}, 100_000_000),
        ("0", {"unit_of_measurement": "B"}, 0),
    ],
)
async def test_read_converts_the_unit(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    value: str,
    attributes: dict[str, str],
    used: int,
) -> None:
    """Every data size unit is converted to bytes."""
    freezer.move_to(NOW)
    hass.states.async_set(USED, value, attributes)
    assert _read(hass, None) == ExternalUsage(USED, used, None, NOW, None)


@pytest.mark.parametrize(
    ("value", "attributes", "problem"),
    [
        ("unknown", GB, EXTERNAL_UNAVAILABLE),
        ("unavailable", GB, EXTERNAL_UNAVAILABLE),
        ("a lot", GB, EXTERNAL_NOT_A_NUMBER),
        ("inf", GB, EXTERNAL_NOT_A_NUMBER),
        ("-1", GB, EXTERNAL_NOT_A_NUMBER),
        ("2", {}, EXTERNAL_UNIT),
        ("2", {"unit_of_measurement": "%"}, EXTERNAL_UNIT),
    ],
)
async def test_read_refuses_what_is_no_data_size(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    value: str,
    attributes: dict[str, str],
    problem: str,
) -> None:
    """A state that is no data size leaves the usage unknown, with the reason."""
    freezer.move_to(NOW)
    hass.states.async_set(USED, value, attributes)
    assert _read(hass) == ExternalUsage(USED, None, None, NOW, problem)


async def test_read_missing_old_and_last_period(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """A missing entity, one too old, and one from before the period count no longer."""
    assert _read(hass) == ExternalUsage(USED, None, None, None, EXTERNAL_NOT_FOUND)
    reported = NOW - DAY - timedelta(seconds=1)
    freezer.move_to(reported)
    hass.states.async_set(USED, "2", GB)
    assert _read(hass) == ExternalUsage(USED, None, None, reported, EXTERNAL_STALE)
    # Within the hours, but still from the last period
    reported = PERIOD - timedelta(minutes=1)
    freezer.move_to(reported)
    hass.states.async_set(USED, "3", GB)
    early = read_external(hass, USED, None, DAY, PERIOD, PERIOD + timedelta(hours=1))
    assert early == ExternalUsage(USED, None, None, reported, EXTERNAL_OLD_PERIOD)


async def test_read_size_only_with_usage(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """The size counts only beside a usable usage, and only when it is usable itself."""
    freezer.move_to(NOW)
    hass.states.async_set(TOTAL, "10", GB)
    hass.states.async_set(USED, STATE_UNAVAILABLE)
    assert _read(hass).total is None
    hass.states.async_set(USED, "2", GB)
    assert _read(hass).total == 10_000_000_000
    hass.states.async_set(TOTAL, "0", GB)
    assert _read(hass).total is None
    hass.states.async_set(TOTAL, "unknown", GB)
    assert _read(hass).total is None


# ---- The plan with the entity's values ----


def test_several_devices_take_none() -> None:
    """One value for the plan is not split over several LTE devices."""
    from custom_components.network_plus.model import parse_state

    from .conftest import gateway, wan_configs

    state = parse_state(
        gateway(), wan_configs(), [lte_device(), lte_device(mac="aa:bb:cc:dd:ee:02")]
    )
    external = ExternalUsage(USED, 2_000_000_000, 10_000_000_000, NOW)
    for lte in apply_external(state, external).lte.values():  # type: ignore[union-attr]
        assert lte.external == ExternalUsage(USED, None, None, NOW, EXTERNAL_SEVERAL_DEVICES)
        assert lte.source == SOURCE_UNIFI
    # Without an entity, or without a device, the state stays
    assert apply_external(state, None) is state
    empty = replace(state, lte={})
    assert apply_external(empty, external) is empty


def test_plan_shares() -> None:
    """Shares, sizes and the warning limit with and without the entity's values."""
    lte = parse_lte(lte_device(mac=LTE_MAC, rx=2_000_000_000, tx=0))
    taken = replace(lte, external=ExternalUsage(USED, 5_000_000_000, 10_000_000_000))
    assert (taken.plan_bytes, taken.plan_limit, taken.plan_warning) == (
        5_000_000_000,
        10_000_000_000,
        7_500_000_000,
    )
    assert taken.usage_percent == 50
    assert taken.month_percent == 25  # the console's own count against its limit
    assert taken.guard_percent == 50
    # Without the console's data limit size the warning share is unknown
    assert replace(taken, hard_limit=None).plan_warning is None
    assert replace(taken, soft_limit=None).plan_warning is None
    # The usage alone counts against the console's limit
    alone = replace(lte, external=ExternalUsage(USED, 5_000_000_000))
    assert (alone.plan_limit, alone.usage_percent, alone.guard_percent) == (
        8_000_000_000,
        62.5,
        62.5,
    )
    # Neither a size of its own nor the console's: no share
    bare = replace(alone, hard_limit=None, limit_enabled=False)
    assert (bare.usage_percent, bare.guard_percent) == (None, None)
    # An unusable value leaves the console's count
    unusable = replace(lte, external=ExternalUsage(USED, None, problem=EXTERNAL_STALE))
    assert (unusable.source, unusable.plan_bytes, unusable.external_total) == (
        SOURCE_UNIFI,
        2_000_000_000,
        None,
    )


# ---- The remaining data beside the plan's size ----


async def test_usage_from_remaining_and_size(
    hass: HomeAssistant,
    console: FakeConsole,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """With the remaining data the usage is the size minus it; both must be usable."""
    hass.states.async_set(REMAINING, "7.5", GB)
    await _setup(
        hass,
        config_entry,
        freezer,
        {CONF_LTE_REMAINING_ENTITY: REMAINING, CONF_LTE_TOTAL_ENTITY: TOTAL},
    )
    assert _state(hass, LTE_USAGE) == "2.5"
    assert _state(hass, LTE_PERCENT) == "25.0"
    assert _state(hass, LTE_LIMIT) == "10.0"
    usage = _attributes(hass, LTE_USAGE)
    assert (usage["source"], usage["state_class"]) == (SOURCE_EXTERNAL, "total")
    hass.states.async_set(TOTAL, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    usage = _attributes(hass, LTE_USAGE)
    assert (usage["source"], usage["external_problem"]) == (SOURCE_UNIFI, EXTERNAL_NO_TOTAL)


async def test_remaining_without_size_is_not_read(
    hass: HomeAssistant,
    console: FakeConsole,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Remaining data without a size (set outside the page) leaves the console's count."""
    await _setup(hass, config_entry, freezer, {CONF_LTE_REMAINING_ENTITY: REMAINING})
    usage = _attributes(hass, LTE_USAGE)
    assert usage["source"] == SOURCE_UNIFI
    assert usage["external_problem"] is None


async def test_read_remaining(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """The size minus the remaining data, never below nothing; the remaining data's problems."""
    freezer.move_to(NOW)

    def read() -> ExternalUsage:
        return read_remaining(hass, REMAINING, TOTAL, DAY, PERIOD, NOW)

    assert read() == ExternalUsage(REMAINING, None, None, None, EXTERNAL_NOT_FOUND)
    hass.states.async_set(REMAINING, "7.5", GB)
    assert read() == ExternalUsage(REMAINING, None, None, NOW, EXTERNAL_NO_TOTAL)
    hass.states.async_set(TOTAL, "10", GB)
    assert read() == ExternalUsage(REMAINING, 2_500_000_000, 10_000_000_000, NOW)
    hass.states.async_set(REMAINING, "12", GB)
    assert read().used == 0
    hass.states.async_set(TOTAL, "0", GB)
    assert read().problem == EXTERNAL_NO_TOTAL


async def test_settings_remaining_needs_size_and_no_usage(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """The remaining data needs the size and excludes the usage; refused otherwise."""
    entry = setup_admin_entry
    save = {"type": "network_plus/save_settings", "entry_id": entry.entry_id}
    for settings in (
        {CONF_LTE_REMAINING_ENTITY: REMAINING},
        {
            CONF_LTE_REMAINING_ENTITY: REMAINING,
            CONF_LTE_TOTAL_ENTITY: TOTAL,
            CONF_LTE_USAGE_ENTITY: USED,
        },
    ):
        response = await _send(hass, hass_ws_client, {**save, "settings": settings})
        assert response["error"]["code"] == "invalid_format"
    assert CONF_LTE_REMAINING_ENTITY not in entry.options
    response = await _send(
        hass,
        hass_ws_client,
        {**save, "settings": {CONF_LTE_REMAINING_ENTITY: REMAINING, CONF_LTE_TOTAL_ENTITY: TOTAL}},
    )
    assert response["success"]
    assert entry.runtime_data.coordinator.lte_external


async def _turn_on(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: SWITCH}, blocking=True
    )


async def test_forecast_replaces_the_share(
    hass: HomeAssistant,
    console: FakeConsole,
    admin_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A usable forecast judges the plan, with the data left; the console's limit counts by share."""
    hass.states.async_set(FORECAST, STATE_ON)
    await _setup(
        hass,
        admin_entry,
        freezer,
        {
            CONF_LTE_USAGE_ENTITY: USED,
            CONF_LTE_TOTAL_ENTITY: TOTAL,
            CONF_LTE_FORECAST_ENTITY: FORECAST,
            CONF_LTE_MIN_REMAINING_MB: 2000,
            CONF_AUTO_OFF_MINUTES: 15,
        },
    )
    hass.states.async_set(USED, "9", GB)
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError, match="period's end"):
        await _turn_on(hass)
    # 90 % used: the forecast says it lasts, but 1000 MB are fewer than 2000
    hass.states.async_set(FORECAST, STATE_OFF)
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError, match="1000 MB"):
        await _turn_on(hass)
    # Without a usable forecast the share counts again
    hass.states.async_set(FORECAST, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError, match="90 %"):
        await _turn_on(hass)
    # The console's own limit counts by share, whatever the forecast says
    hass.states.async_set(FORECAST, STATE_OFF)
    hass.states.async_set(USED, "1", GB)
    console.devices[2] = lte_device(rx=6_500_000_000, tx=0)
    await admin_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError, match="81 %"):
        await _turn_on(hass)
    assert console.writes == []
    console.devices[2] = lte_device()
    await admin_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    await _turn_on(hass)
    assert console.writes == [("net-wan", "disabled")]


async def test_forecast_without_usage_entities(
    hass: HomeAssistant,
    console: FakeConsole,
    admin_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Without the plan's usage the console's count and limit give the data left."""
    hass.states.async_set(FORECAST, STATE_OFF)
    await _setup(
        hass,
        admin_entry,
        freezer,
        {CONF_LTE_FORECAST_ENTITY: FORECAST, CONF_AUTO_OFF_MINUTES: 15},
    )
    lte = admin_entry.runtime_data.coordinator.data.lte[LTE_MAC]
    assert lte.plan_remaining == 8_000_000_000 - 1_500_000
    assert lte.forecast.short is False
    await _turn_on(hass)
    assert console.writes == [("net-wan", "disabled")]


async def test_page_shows_the_forecast(
    hass: HomeAssistant,
    console: FakeConsole,
    admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """The overview carries the forecast and the data left."""
    hass.states.async_set(FORECAST, STATE_ON)
    await _setup(
        hass,
        admin_entry,
        None,
        {
            CONF_LTE_USAGE_ENTITY: USED,
            CONF_LTE_TOTAL_ENTITY: TOTAL,
            CONF_LTE_FORECAST_ENTITY: FORECAST,
        },
    )
    reported = hass.states.get(FORECAST).last_reported  # type: ignore[union-attr]
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "network_plus/overview"})
    lte = (await client.receive_json())["result"]["console"]["lte"][0]
    assert lte["forecast"] == {
        "entity_id": FORECAST,
        "short": True,
        "reported_at": reported.isoformat(),
        "problem": None,
    }
    assert lte["remaining_bytes"] == 8_000_000_000


async def test_settings_take_the_forecast(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """The forecast takes a binary sensor, nothing else."""
    entry = setup_admin_entry
    save = {"type": "network_plus/save_settings", "entry_id": entry.entry_id}
    response = await _send(
        hass, hass_ws_client, {**save, "settings": {CONF_LTE_FORECAST_ENTITY: USED}}
    )
    assert response["error"]["code"] == "invalid_format"
    assert "binary_sensor" in response["error"]["message"]
    response = await _send(
        hass, hass_ws_client, {**save, "settings": {CONF_LTE_FORECAST_ENTITY: FORECAST}}
    )
    assert response["result"]["entities"][CONF_LTE_FORECAST_ENTITY] == FORECAST
    assert entry.options[CONF_LTE_FORECAST_ENTITY] == FORECAST
    response = await _send(
        hass, hass_ws_client, {**save, "settings": {CONF_LTE_TOTAL_ENTITY: FORECAST}}
    )
    assert response["error"]["code"] == "invalid_format"


async def test_read_forecast(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """On or off counts while recent; anything else, missing or old does not."""
    freezer.move_to(NOW)
    assert read_forecast(hass, FORECAST, DAY, NOW).problem == EXTERNAL_NOT_FOUND
    hass.states.async_set(FORECAST, STATE_ON)
    forecast = read_forecast(hass, FORECAST, DAY, NOW)
    assert (forecast.short, forecast.reported_at, forecast.problem) == (True, NOW, None)
    hass.states.async_set(FORECAST, STATE_OFF)
    assert read_forecast(hass, FORECAST, DAY, NOW).short is False
    hass.states.async_set(FORECAST, "unknown")
    forecast = read_forecast(hass, FORECAST, DAY, NOW)
    assert (forecast.short, forecast.problem) == (None, EXTERNAL_UNAVAILABLE)
    hass.states.async_set(FORECAST, STATE_ON)
    forecast = read_forecast(hass, FORECAST, DAY, NOW + timedelta(hours=26))
    assert (forecast.short, forecast.problem) == (None, EXTERNAL_STALE)
