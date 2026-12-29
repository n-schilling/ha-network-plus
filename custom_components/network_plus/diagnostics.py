"""Diagnostics for Network Plus.

People attach diagnostics to issues, so they hold only what helps to find a
problem: no address (neither the console's nor a public one), no user,
password or MAC, no uplink or client names (they can name the provider or a
person) and no times of failovers.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .const import (
    ARM_CHANGES_SHOWN,
    CLEAR_GLASS_BREAK_PREFIX,
    CONF_ADMIN_PASSWORD,
    CONF_ADMIN_USERNAME,
    CONF_ARM_ORIGINS,
    CONF_CERT_FINGERPRINT,
    CONF_DRILL,
    CONF_ENFORCED_AT,
    CONF_GATEWAY_TESTS,
    CONF_GLASS_BREAKS,
    CONF_PROTECT_API_KEY,
    CONF_SPEEDTEST_UPLINK,
)
from .coordinator import NetworkConfigEntry

UPLINK_FIELDS = (
    "key",
    "priority",
    "online",
    "latency",
    "availability",
    "port",
    "link_speed",
    "full_duplex",
)
LTE_FIELDS = (
    "connected",
    "in_use",
    "usage_bytes",
    "soft_limit",
    "hard_limit",
    "limit_enabled",
    "rssi",
    "rsrp",
    "state",
    "sim_pin_required",
    "sim_pin_verified",
    "sim_pin_tries_left",
    "billing_day",
    "period_bytes",
    "source",
)

ALARM_GATEWAY_FIELDS = (
    "model",
    "version",
    "online",
    "battery",
    "charging",
    "power_source",
    "signal",
    "rsrp",
)
GATEWAY_TEST_FIELDS = ("passed", "battery_reason", "lte_reason", "lte_state")
GLASS_BREAK_FIELDS = ("model", "version", "online", "enabled")


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: NetworkConfigEntry
) -> dict[str, Any]:
    """Return what helps to understand a problem, and nothing personal."""
    coordinator = entry.runtime_data.coordinator
    data = coordinator.data
    speedtest = asdict(data.speedtest) if data.speedtest else None
    if speedtest:
        speedtest["last_run"] = speedtest["last_run"] is not None
    return {
        "entry": async_redact_data(
            dict(entry.data),
            {
                CONF_HOST,
                CONF_PASSWORD,
                CONF_USERNAME,
                CONF_ADMIN_USERNAME,
                CONF_ADMIN_PASSWORD,
                CONF_PROTECT_API_KEY,
                # Identifies the console as well as its address
                CONF_CERT_FINGERPRINT,
                # Times
                CONF_ENFORCED_AT,
                CONF_DRILL,
                CONF_SPEEDTEST_UPLINK,
                CONF_ARM_ORIGINS,
                CONF_GATEWAY_TESTS,
                CONF_GLASS_BREAKS,
            },
        ),
        # A sensor's MAC is in the name of its switch; "glass_break" below has them
        "options": {
            key: value
            for key, value in entry.options.items()
            if not key.startswith(CLEAR_GLASS_BREAK_PREFIX)
        },
        "websocket_connected": coordinator.websocket_connected,
        "last_update_success": coordinator.last_update_success,
        "gateway": {"model": data.gateway.model, "version": data.gateway.version},
        "uplinks": [
            {
                **{field: getattr(u, field) for field in UPLINK_FIELDS},
                "has_ipv4": u.ipv4 is not None,
                "has_ipv6": u.ipv6 is not None,
            }
            for u in data.uplinks.values()
        ],
        "active": data.active,
        "backup_active": data.backup_active,
        "latency": data.latency,
        "has_last_transition": data.last_transition is not None,
        "speedtest": speedtest,
        "lte": [
            {
                "model": lte.model,
                "version": lte.version,
                **{field: getattr(lte, field) for field in LTE_FIELDS},
            }
            for lte in (data.lte or {}).values()
        ],
        "protect_connected": entry.runtime_data.protect.connected,
        # The devices in UniFi Protect; None: no Protect, or not readable
        "protect": {
            # The state of each profile of the alarm; None while it is not known.
            # Below the last changes, newest first, without who, when and the profile's name;
            # None while the event log cannot be read
            "alarm_state": None
            if (profiles := entry.runtime_data.protect.arm_profiles) is None
            else [
                {"state": profile.state, "has_time": profile.since is not None}
                for profile in profiles
            ],
            "alarm": None
            if (changes := entry.runtime_data.protect.arm_changes) is None
            else [
                {
                    "state": change.state,
                    "has_profile": change.profile is not None,
                    "has_user": change.user is not None,
                }
                for change in changes[:ARM_CHANGES_SHOWN]
            ],
            "gateways": [
                {
                    **{field: getattr(gateway, field) for field in ALARM_GATEWAY_FIELDS},
                    # Without its time
                    "test": {field: getattr(test, field) for field in GATEWAY_TEST_FIELDS}
                    if (test := entry.runtime_data.protect.gateway_tests.get(gateway.mac))
                    else None,
                }
                for gateway in protect.gateways.values()
            ],
            "glass_break": [
                {
                    **{field: getattr(sensor, field) for field in GLASS_BREAK_FIELDS},
                    "has_last_break": sensor.last_break is not None,
                    "clear": bool(entry.options.get(f"{CLEAR_GLASS_BREAK_PREFIX}{sensor.mac}")),
                }
                for sensor in protect.glass_break.values()
            ],
            "air": [
                {
                    "model": sensor.model,
                    "version": sensor.version,
                    "online": sensor.online,
                    # Without the values: they tell when somebody is at home
                    "readings": {
                        metric: {
                            "has_value": reading.value is not None,
                            "status": reading.status,
                            "safe_zone": metric in sensor.zones and sensor.zones[metric].is_set,
                        }
                        for metric, reading in sensor.readings.items()
                    },
                }
                for sensor in protect.air.values()
            ],
        }
        if (protect := entry.runtime_data.protect.data)
        else None,
        "vpn_clients": len(data.vpn_clients) if data.vpn_clients is not None else None,
        "known_remote": len(data.known_remote) if data.known_remote is not None else None,
        # Without names: what each local network reaches, in order of the names
        "networks": None
        if data.networks is None
        else [
            {
                "internet_access": network.internet_access,
                "cellular_backup": network.cellular_backup,
                "internet": data.network_internet(network),
                "uplinks": {
                    key: data.uplink_serves(network, uplink) for key, uplink in data.uplinks.items()
                },
            }
            for network in data.networks.values()
        ],
        "pinned_routes": len(data.routes) if data.routes is not None else None,
        # The last writes to the console, without names, times and messages
        "actions": [
            {
                "action": item.get("action"),
                "result": item.get("result"),
                "count": item.get("count", 1),
            }
            for item in entry.runtime_data.history.actions[-20:]
        ],
        "drill": {
            "completed": drill.completed,
            "failover_seconds": drill.failover_seconds,
            "restore_seconds": drill.restore_seconds,
            "data_used": drill.data_used,
        }
        if (drill := coordinator.drill)
        else None,
    }
