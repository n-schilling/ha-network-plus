"""The WebSocket commands of the page: the consoles, their uplinks now, their history, the settings.

For administrators only: the page shows public addresses and the names of
remote clients. The version for the line at the bottom of the page has a
command of its own, so the line stays when the overview fails.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import math
from typing import Any

import probatio

from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN
from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.components.websocket_api import (
    ActiveConnection,
    async_register_command,
    async_response,
    require_admin,
    websocket_command,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback, valid_entity_id
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .air import AirSensor
from .arming import ArmChange, ArmProfile, last_change, without_exit_delays
from .const import (
    ARM_CHANGES_SHOWN,
    CLEAR_GLASS_BREAK_PREFIX,
    CONF_AIR_CONTROLS,
    CONF_HISTORY_DAYS,
    CONF_LTE_REMAINING_ENTITY,
    CONF_LTE_TOTAL_ENTITY,
    CONF_LTE_USAGE_ENTITY,
    CONF_PROTECT_API_KEY,
    DOMAIN,
    ENTITY_SETTING_DOMAINS,
    ENTITY_SETTINGS,
    EXPECTED_SPEED_OPTIONS,
    MAX_EXPECTED_SPEED,
    SETTINGS,
    SETTINGS_ZERO_OFF,
    SWITCH_SETTINGS,
    setting,
)
from .coordinator import NetworkConfigEntry
from .entity import LAST_TEST, RUN_TEST, TEST_RESULT, expected_speed
from .model import LanNetwork, LteBackup, NetworkState, Uplink, iso_text
from .protect import AlarmGateway, GlassBreakSensor, ListedSensor, ProtectState
from .protect_coordinator import ProtectCoordinator
from .protect_device import ProtectDevice
from .sensor import AIR_READINGS

# The version of the integration, as manifest.json has it; the page shows it at the bottom
DATA_VERSION: HassKey[str] = HassKey(f"{DOMAIN}_version")


async def async_register_websocket(hass: HomeAssistant) -> None:
    """Register the command."""
    hass.data[DATA_VERSION] = str((await async_get_integration(hass, DOMAIN)).version)
    async_register_command(hass, websocket_overview)
    async_register_command(hass, websocket_about)
    async_register_command(hass, websocket_settings)
    async_register_command(hass, websocket_save_settings)
    async_register_command(hass, websocket_start_backup_speedtest)
    async_register_command(hass, websocket_test_gateway)


@require_admin
@websocket_command({probatio.Required("type"): "network_plus/about"})
@callback
def websocket_about(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Return the version of the integration as manifest.json has it."""
    connection.send_result(msg["id"], {"version": hass.data.get(DATA_VERSION)})


@require_admin
@websocket_command(
    {
        probatio.Required("type"): "network_plus/overview",
        probatio.Optional("entry_id"): str,
    }
)
@callback
def websocket_overview(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return the consoles, and for the one asked for (else the first) its state and history."""
    entries: list[NetworkConfigEntry] = hass.config_entries.async_entries(DOMAIN)
    consoles = [
        {
            "entry_id": entry.entry_id,
            "title": entry.title,
            "loaded": entry.state is ConfigEntryState.LOADED,
        }
        for entry in entries
    ]
    wanted = msg.get("entry_id")
    entry = next(
        (e for e in entries if e.entry_id == wanted) if wanted else iter(entries),
        None,
    )
    if wanted and entry is None:
        connection.send_error(msg["id"], "not_found", "No such console")
        return
    console: dict[str, Any] | None = None
    if entry is not None and entry.state is ConfigEntryState.LOADED:
        runtime = entry.runtime_data
        console = {
            "entry_id": entry.entry_id,
            "title": entry.title,
            **state_dict(entry, runtime.coordinator.data),
            # None without UniFi Protect, or while it cannot be read
            "protect": None
            if (protect := runtime.protect.data) is None
            else _protect(hass, runtime.protect, protect),
            "admin": runtime.admin_client is not None,
            "backup_enforced": runtime.coordinator.backup_enforced,
            # The speed test over the backup uplink the page started or shows:
            # running now, or the last one since Home Assistant started
            "backup_test": None
            if runtime.coordinator.backup_test is None
            else runtime.coordinator.backup_test.as_dict(runtime.coordinator.drill),
            "internet_lost_since": iso_text(runtime.stability.lost_since),
            "stable_after_minutes": int(runtime.stability.quiet.total_seconds() // 60),
            "history": runtime.history.as_dict(),
        }
    connection.send_result(msg["id"], {"consoles": consoles, "console": console})


def state_dict(entry: NetworkConfigEntry, state: NetworkState) -> dict[str, Any]:
    """Return the gateway's state as the page shows it."""
    speedtest = state.speedtest
    return {
        "gateway": {"model": state.gateway.model, "version": state.gateway.version},
        "active": state.active,
        "primary": state.primary,
        "latency": state.latency,
        "uplinks": [_uplink(entry, uplink) for uplink in state.uplinks.values()],
        "lte": [_lte(lte) for lte in (state.lte or {}).values()],
        "networks": None
        if state.networks is None
        else [_network(state, network) for network in state.networks.values()],
        "speedtest_running": speedtest.running if speedtest else None,
        "remote": None
        if state.vpn_clients is None
        else [
            {
                "name": c.name,
                "type": c.type,
                "since": iso_text(c.since),
                "down_bytes": c.down_bytes,
                "up_bytes": c.up_bytes,
                "network": _network_name(state, c.network_id),
            }
            for c in state.vpn_clients
        ],
        "known_remote": None
        if state.known_remote is None
        else [
            {
                "name": c.name,
                "type": c.type,
                "last_seen": iso_text(c.last_seen),
                "connected": c.connected,
                "network": _network_name(state, c.network_id),
            }
            for c in state.known_remote
        ],
    }


def _protect(
    hass: HomeAssistant, coordinator: ProtectCoordinator, protect: ProtectState
) -> dict[str, Any]:
    """Return the alarm's state, its gateways and every sensor."""
    return {
        "alarm": {
            "has_key": bool(coordinator.config_entry.data.get(CONF_PROTECT_API_KEY)),
            # None while the state is not known
            "profiles": None
            if coordinator.arm_profiles is None
            else [_arm_profile(coordinator, profile) for profile in coordinator.arm_profiles],
            # Who made the last changes; none while Protect's event log cannot be read
            "changes": [
                _arm_change(coordinator, change)
                for change in without_exit_delays(coordinator.arm_changes or [])[:ARM_CHANGES_SHOWN]
            ],
        },
        "gateways": [_alarm_gateway(hass, coordinator, g) for g in protect.gateways.values()],
        "sensors": [_sensor(coordinator, protect, sensor) for sensor in protect.listed.values()],
    }


def _arm_profile(coordinator: ProtectCoordinator, profile: ArmProfile) -> dict[str, Any]:
    change = last_change(profile, coordinator.arm_changes or [])
    return {
        "at": iso_text(profile.since),
        "state": profile.state,
        "profile": profile.name,
        **_by(coordinator, change),
    }


def _arm_change(coordinator: ProtectCoordinator, change: ArmChange) -> dict[str, Any]:
    return {
        "at": iso_text(change.at),
        "state": change.state,
        "profile": change.profile,
        **_by(coordinator, change),
    }


def _by(coordinator: ProtectCoordinator, change: ArmChange | None) -> dict[str, Any]:
    origin = coordinator.arm_origins.get(change.ident) if change else None
    return {
        "user": change.user if change else None,
        # Who in Home Assistant made the change; None: it did not, or it is not known
        "origin": origin.as_dict() if origin else None,
    }


def _protect_device(device: ProtectDevice) -> dict[str, Any]:
    return {
        "name": device.name,
        "model": device.model,
        "version": device.version,
        "online": device.online,
    }


def _alarm_gateway(
    hass: HomeAssistant, coordinator: ProtectCoordinator, gateway: AlarmGateway
) -> dict[str, Any]:
    test = coordinator.gateway_tests.get(gateway.mac)
    registry = er.async_get(hass)
    return {
        **_protect_device(gateway),
        "id": gateway.ident,
        "test": test.as_dict() if test else None,
        "testing": gateway.mac in coordinator.testing,
        # For the automation the page offers; None without the entity
        "entities": {
            key: registry.async_get_entity_id(platform, DOMAIN, f"{gateway.mac}_{key}")
            for platform, key in (
                (BUTTON_DOMAIN, RUN_TEST),
                (SENSOR_DOMAIN, TEST_RESULT),
                (SENSOR_DOMAIN, LAST_TEST),
                (SENSOR_DOMAIN, "battery"),
            )
        },
        "has_battery": gateway.has_battery,
        "has_lte": gateway.has_lte,
        "battery": gateway.battery,
        "charging": gateway.charging,
        "power_source": gateway.power_source,
        "signal": gateway.signal,
        "rsrp": gateway.rsrp,
    }


def _sensor(
    coordinator: ProtectCoordinator, protect: ProtectState, sensor: ListedSensor
) -> dict[str, Any]:
    glass_break = protect.glass_break.get(sensor.mac)
    air = protect.air.get(sensor.mac)
    return {
        **_protect_device(sensor),
        "id": sensor.ident,
        "kind": sensor.kind,
        "mount": sensor.mount,
        "battery": sensor.battery,
        "battery_low": sensor.battery_low,
        "opened": sensor.opened,
        "opened_at": iso_text(sensor.opened_at),
        "motion": sensor.motion,
        "motion_at": iso_text(sensor.motion_at),
        "leak_at": iso_text(sensor.leak_at),
        "tampered_at": iso_text(sensor.tampered_at),
        "alarm_at": iso_text(sensor.alarm_at),
        "glass_break": _glass_break(
            glass_break, coordinator.glass_breaks.get(sensor.mac, []), coordinator.glass_break_hold
        )
        if glass_break
        else None,
        "air": _air(air) if air else None,
    }


def _glass_break(
    sensor: GlassBreakSensor, breaks: list[datetime], hold: timedelta
) -> dict[str, Any]:
    return {
        # None while the detection is off in Protect
        "detected": sensor.detected(dt_util.utcnow(), hold),
        # The last ones, newest first
        "breaks": [iso_text(at) for at in reversed(breaks)],
    }


def _air(sensor: AirSensor) -> dict[str, Any]:
    return {
        "update_available": sensor.update_available,
        "vape_detected": sensor.vape_detected,
        "readings": [
            {
                "key": metric,
                "value": reading.value,
                "unit": AIR_READINGS[metric][1],
                "status": reading.status,
                "low": zone.low if (zone := sensor.zones.get(metric)) else None,
                "high": zone.high if zone else None,
                "outside": sensor.outside_safe_zone(metric),
            }
            for metric, reading in sensor.readings.items()
        ],
    }


def _uplink(entry: NetworkConfigEntry, uplink: Uplink) -> dict[str, Any]:
    return {
        "key": uplink.key,
        "name": uplink.name,
        "priority": uplink.priority,
        "online": uplink.online,
        "status_stale": uplink.key in entry.runtime_data.coordinator.stale,
        "unstable": _phase(entry, uplink.key),
        "latency": uplink.latency,
        "availability": uplink.availability,
        "ipv4": uplink.ipv4,
        "ipv6": uplink.ipv6,
        "wan_type": uplink.wan_type,
        "port": uplink.port,
        "link_speed": uplink.link_speed,
        "full_duplex": uplink.full_duplex,
        "expected_speed": expected_speed(entry, uplink.key),
    }


def _phase(entry: NetworkConfigEntry, key: str) -> dict[str, Any] | None:
    """Return since when and with how many outages the uplink is unstable; None if it is not."""
    phase = entry.runtime_data.stability.unstable.get(key)
    if phase is None:
        return None
    return {"since": phase.since.isoformat(), "outages": phase.outages}


def _network_name(state: NetworkState, ident: str | None) -> str | None:
    """Return the name of a local network; None if it is not known."""
    network = (state.networks or {}).get(ident or "")
    return network.name if network else None


def _network(state: NetworkState, network: LanNetwork) -> dict[str, Any]:
    return {
        "id": network.id,
        "name": network.name,
        "internet": state.network_internet(network),
        "clients": network.clients,
        # Per uplink, by key: whether it carries the network's traffic
        "uplinks": {key: state.uplink_serves(network, u) for key, u in state.uplinks.items()},
    }


def _lte(lte: LteBackup) -> dict[str, Any]:
    return {
        "name": lte.name,
        "model": lte.model,
        "connected": lte.connected,
        "in_use": lte.in_use,
        "state": lte.state,
        "used_bytes": lte.plan_bytes,
        "used_percent": lte.usage_percent,
        "limit_bytes": lte.plan_limit,
        "warning_bytes": lte.plan_warning,
        # Where the usage comes from, and with another entity set what the
        # console counts and whether the entity's value is taken
        "source": lte.source,
        "console_bytes": lte.console_plan_bytes,
        "external": {
            "entity_id": external.entity_id,
            "reported_at": iso_text(external.reported_at),
            "problem": external.problem,
            "total": lte.external_total is not None,
        }
        if (external := lte.external) is not None
        else None,
        # With a forecast entity set: whether the plan lasts, and the data left
        "forecast": {
            "entity_id": forecast.entity_id,
            "short": forecast.short,
            "reported_at": iso_text(forecast.reported_at),
            "problem": forecast.problem,
        }
        if (forecast := lte.forecast) is not None
        else None,
        "remaining_bytes": lte.plan_remaining,
        "period_start": iso_text(lte.period_start),
        "rssi": lte.rssi,
        "rsrp": lte.rsrp,
    }


def _loaded_entry(hass: HomeAssistant, entry_id: str) -> NetworkConfigEntry | None:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        return None
    return entry


def _speed_fields(entry: NetworkConfigEntry) -> list[dict[str, Any]]:
    """Return the expected link speed fields: one per WAN port the gateway reports."""
    uplinks = entry.runtime_data.coordinator.data.uplinks
    return [
        {"key": option, "uplink": key, "name": uplink.name}
        for key, option in EXPECTED_SPEED_OPTIONS.items()
        if (uplink := uplinks.get(key)) is not None and uplink.port
    ]


def _clear_fields(entry: NetworkConfigEntry) -> list[dict[str, Any]]:
    """Return the switches that acknowledge glass breaks: one per glass-break sensor."""
    protect = entry.runtime_data.protect.data
    return [
        {"key": f"{CLEAR_GLASS_BREAK_PREFIX}{mac}", "name": sensor.name}
        for mac, sensor in (protect.glass_break if protect else {}).items()
    ]


def settings_dict(entry: NetworkConfigEntry) -> dict[str, Any]:
    """Return the settings with their limits, and the expected link speed per WAN port."""
    options = entry.options
    return {
        "settings": {
            key: {
                "value": setting(options, key),
                "default": default,
                "min": minimum,
                "max": maximum,
                "zero_off": key in SETTINGS_ZERO_OFF,
            }
            for key, (default, minimum, maximum) in SETTINGS.items()
        },
        "entities": {key: options.get(key) for key in ENTITY_SETTINGS},
        "switches": {key: bool(options.get(key)) for key in SWITCH_SETTINGS},
        "speeds": [
            {**field, "value": options.get(field["key"]), "max": MAX_EXPECTED_SPEED}
            for field in _speed_fields(entry)
        ],
        # Without the key of Protect's API nothing tells whether the alarm is disarmed
        "protect_api_key": bool(entry.data.get(CONF_PROTECT_API_KEY)),
        "clear_glass_breaks": [
            {**field, "value": bool(options.get(field["key"]))} for field in _clear_fields(entry)
        ],
    }


@require_admin
@websocket_command(
    {
        probatio.Required("type"): "network_plus/settings",
        probatio.Required("entry_id"): str,
    }
)
@callback
def websocket_settings(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return the settings of a console."""
    entry = _loaded_entry(hass, msg["entry_id"])
    if entry is None:
        connection.send_error(msg["id"], "not_found", "No such console")
        return
    connection.send_result(msg["id"], settings_dict(entry))


@require_admin
@websocket_command(
    {
        probatio.Required("type"): "network_plus/save_settings",
        probatio.Required("entry_id"): str,
        probatio.Required("settings"): {str: probatio.Any(int, float, str, None)},
    }
)
@callback
def websocket_save_settings(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Check and keep the settings of a console.

    A setting missing from the message keeps its value. An expected link speed
    of 0 or none removes it; one for a port the gateway does not report now
    keeps its value. An entity setting takes a sensor's entity ID; none or an
    empty one removes it. Only a change of the expected speeds, of an entity
    or of the air controls loads the console anew (entities are added or removed or
    followed, the usage sensor's state class follows); every other setting is
    read where it is used and applies at once.
    """
    entry = _loaded_entry(hass, msg["entry_id"])
    if entry is None:
        connection.send_error(msg["id"], "not_found", "No such console")
        return
    # Every field with its limits; a speed of 0 or none removes it, a setting
    # in SETTINGS_ZERO_OFF keeps 0 as "off"
    limits = {key: (minimum, maximum) for key, (_, minimum, maximum) in SETTINGS.items()}
    speeds = {field["key"] for field in _speed_fields(entry)}
    limits.update(dict.fromkeys(speeds, (1, MAX_EXPECTED_SPEED)))
    clears = {field["key"] for field in _clear_fields(entry)}
    options = dict(entry.options)
    for key, value in msg["settings"].items():
        if key in ENTITY_SETTINGS:
            if value in (None, ""):
                options.pop(key, None)
            elif (
                isinstance(value, str)
                and valid_entity_id(value)
                and value.startswith(f"{ENTITY_SETTING_DOMAINS.get(key, SENSOR_DOMAIN)}.")
            ):
                options[key] = value
            else:
                domain = ENTITY_SETTING_DOMAINS.get(key, SENSOR_DOMAIN)
                connection.send_error(msg["id"], "invalid_format", f"{key}: a {domain}'s entity ID")
                return
            continue
        if key in SWITCH_SETTINGS or key in clears:
            if not isinstance(value, bool):
                connection.send_error(msg["id"], "invalid_format", f"{key}: true or false")
                return
            options[key] = value
            continue
        if key not in limits:
            connection.send_error(msg["id"], "invalid_format", f"{key}: no such setting")
            return
        minimum, maximum = limits[key]
        if key in speeds and value in (None, 0):
            options.pop(key, None)
        elif _whole(value) and (
            minimum <= value <= maximum or (value == 0 and key in SETTINGS_ZERO_OFF)
        ):
            options[key] = int(value)
        else:
            connection.send_error(msg["id"], "invalid_format", f"{key}: {minimum} to {maximum}")
            return
    # The usage comes from one entity: the usage, or the remaining data beside the size
    if options.get(CONF_LTE_REMAINING_ENTITY) and (
        options.get(CONF_LTE_USAGE_ENTITY) or not options.get(CONF_LTE_TOTAL_ENTITY)
    ):
        connection.send_error(
            msg["id"],
            "invalid_format",
            f"{CONF_LTE_REMAINING_ENTITY}: with {CONF_LTE_TOTAL_ENTITY}, not with {CONF_LTE_USAGE_ENTITY}",
        )
        return
    if options != entry.options:
        reload = any(
            options.get(key) != entry.options.get(key)
            for key in (*speeds, *ENTITY_SETTINGS, CONF_AIR_CONTROLS)
        )
        before = entry.options
        hass.config_entries.async_update_entry(entry, options=options)
        if reload:
            hass.config_entries.async_schedule_reload(entry.entry_id)
        else:
            runtime = entry.runtime_data
            runtime.history.set_days(setting(options, CONF_HISTORY_DAYS))
            runtime.stability.apply_settings()
            # The billing day and the age of the other entity's value change the LTE usage
            runtime.coordinator.rebuild()
            # The time a glass break shows
            runtime.protect.async_update_listeners()
            # A notice that is still unread is marked now
            runtime.coordinator.clear_outage_notice()
            # A glass break that is still open is acknowledged now
            if any(options.get(key) and not before.get(key) for key in clears):
                runtime.protect.refresh_soon()
    connection.send_result(msg["id"], settings_dict(entry))


@require_admin
@websocket_command(
    {
        probatio.Required("type"): "network_plus/start_backup_speedtest",
        probatio.Required("entry_id"): str,
    }
)
@async_response
async def websocket_start_backup_speedtest(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Start the speed test over the backup uplink, as its button does.

    Refused like the button: without the admin features, while a test runs,
    while the backup already carries the traffic or the LTE data plan is used up.
    The page follows the steps through the overview.
    """
    entry = _loaded_entry(hass, msg["entry_id"])
    if entry is None:
        connection.send_error(msg["id"], "not_found", "No such console")
        return
    try:
        await entry.runtime_data.coordinator.async_start_backup_speedtest()
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "refused", str(err))
        return
    connection.send_result(msg["id"], None)


@require_admin
@websocket_command(
    {
        probatio.Required("type"): "network_plus/test_gateway",
        probatio.Required("entry_id"): str,
        probatio.Required("gateway"): str,
    }
)
@async_response
async def websocket_test_gateway(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Test an alarm gateway's battery and modem, as its button does; answers when it is done."""
    entry = _loaded_entry(hass, msg["entry_id"])
    if entry is None:
        connection.send_error(msg["id"], "not_found", "No such console")
        return
    try:
        await entry.runtime_data.protect.async_test_gateway(msg["gateway"])
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "refused", str(err))
        return
    connection.send_result(msg["id"], None)


def _whole(value: Any) -> bool:
    """Return whether ``value`` is a whole number (not a truth value)."""
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value == int(value)
    )
