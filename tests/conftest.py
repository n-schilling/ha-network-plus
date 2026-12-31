"""Fixtures: a UniFi OS console simulated in memory."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Generator
import copy
from datetime import datetime
import json
import struct
from typing import Any
from unittest.mock import patch
import zlib

import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant

from custom_components.network_plus.api import NetworkError, NetworkNotFoundError, find_gateway
from custom_components.network_plus.const import (
    CONF_ADMIN_PASSWORD,
    CONF_ADMIN_USERNAME,
    CONF_USE_ADMIN,
    DOMAIN,
)

MAC = "02:a1:b2:c3:d4:e5"
LTE_MAC = "02:a1:b2:c3:d4:e6"
# UniFi Protect sends a MAC in capitals without separators
PROTECT_GATEWAY_RAW = "02A1B2C3D4E7"
PROTECT_GATEWAY_MAC = "02:a1:b2:c3:d4:e7"
GLASS_BREAK_RAW = "02A1B2C3D4E8"
GLASS_BREAK_MAC = "02:a1:b2:c3:d4:e8"
AIR_RAW = "02A1B2C3D4F1"
AIR_MAC = "02:a1:b2:c3:d4:f1"
HOST = "192.0.2.1"
IPV4 = "198.51.100.7"
IPV6 = "2001:db8::7"
SPEEDTEST_RUN = 1_700_000_000  # s
USERNAME = "homeassistant"
PASSWORD = "secret"
ENTRY_DATA = {
    CONF_HOST: HOST,
    CONF_USERNAME: USERNAME,
    CONF_PASSWORD: PASSWORD,
    CONF_VERIFY_SSL: True,
}
# The SHA-256 fingerprint of a made-up self-signed certificate of the console
FINGERPRINT = "ab" * 32
TRANSITION = 1_700_000_000_000  # ms
ADMIN_DATA = {
    CONF_USE_ADMIN: True,
    CONF_ADMIN_USERNAME: "netadmin",
    CONF_ADMIN_PASSWORD: "admin-secret",
}

CLOSE = object()


def wan_configs() -> list[dict[str, Any]]:
    """The uplink configuration of a console with cable, an unused WAN2 and LTE."""
    return [
        {
            "_id": "net-wan",
            "name": "Cable",
            "wan_networkgroup": "WAN",
            "wan_failover_priority": 1,
            "wan_type": "dhcp",
        },
        {
            "_id": "net-wan2",
            "name": "Internet 2",
            "wan_networkgroup": "WAN2",
            "wan_failover_priority": 2,
            "wan_type": "dhcp",
        },
        {
            "_id": "net-lte",
            "name": "LTE",
            "wan_networkgroup": "WAN_LTE_FAILOVER",
            "wan_failover_priority": -1,
            "wan_type": "static",
        },
    ]


def networks() -> list[dict[str, Any]]:
    """The network configuration: two local networks, a VLAN without gateway, uplinks, a VPN.

    The guest network is not assigned to the cellular backup. The uplink and
    the VPN carry secrets as the console sends them.
    """
    return [
        {
            "_id": "net-lan",
            "name": "Default",
            "purpose": "corporate",
            "enabled": True,
            "internet_access_enabled": True,
            "lte_lan_enabled": True,
            "ip_subnet": "192.0.2.1/24",
        },
        {
            "_id": "net-guest",
            "name": "Guest",
            "purpose": "guest",
            "enabled": True,
            "internet_access_enabled": True,
            "lte_lan_enabled": False,
        },
        {"_id": "net-vlan", "name": "Cameras", "purpose": "vlan-only", "enabled": True},
        {"_id": "net-off", "name": "Lab", "purpose": "corporate", "enabled": False},
        {
            "_id": "net-wan",
            "name": "Cable",
            "purpose": "wan",
            "wan_networkgroup": "WAN",
            "x_password": "pppoe-secret",
        },
        {
            "_id": "net-vpn",
            "name": "VPN",
            "purpose": "vpn-client",
            "x_wireguard_private_key": "vpn-secret",
        },
    ]


def kill_switch_route(target: str = "net-wan", network: str | None = "net-guest") -> dict[str, Any]:
    """Return an enabled traffic route with kill switch for all internet traffic of a network."""
    devices = (
        [{"type": "NETWORK", "network_id": network}]
        if network is not None
        else [{"type": "ALL_CLIENTS"}]
    )
    return {
        "_id": "route-1",
        "enabled": True,
        "kill_switch_enabled": True,
        "matching_target": "INTERNET",
        "network_id": target,
        "target_devices": devices,
        "description": "Guest over cable only",
    }


def gateway(
    *,
    wan: str = "online",
    lte: str = "online",
    active: str = "WAN",
    transition: int = TRANSITION,
    mac: str = MAC,
    latency: int = 14,
    ipv4: str = IPV4,
    ipv6: str = IPV6,
    download: float = 949.0,
    speed: int = 2500,
    duplex: bool = True,
    up: bool = True,
    interface: str | None = "eth8",
    speedtest_summary: int = 2,
    speedtest_run: int = SPEEDTEST_RUN,
) -> dict[str, Any]:
    """Return the gateway's runtime object as stat/device and the websocket send it.

    ``speedtest-status`` is the status block of the speed test: ``interface``
    the one it ran over (the gateway names it only for a while after the
    test), ``speedtest_summary`` its status, 2 for finished, 1 for running
    (then without a result and an interface, as seen live).
    """
    if speedtest_summary == 1:
        progress: dict[str, Any] = {
            "interface_name": None,
            "source_interface": "",
            "rundate": 0,
            "runtime": 0,
            "status_download": 1,
            "status_ping": 2,
            "status_summary": 1,
            "status_upload": 0,
            "xput_download": 0.0,
            "xput_upload": 0.0,
            "latency": 18,
        }
    else:
        progress = {
            "interface_name": interface,
            "source_interface": f"if!{interface}" if interface else "",
            "rundate": speedtest_run,
            "runtime": 26,
            "status_download": speedtest_summary,
            "status_ping": speedtest_summary,
            "status_summary": speedtest_summary,
            "status_upload": speedtest_summary,
            "xput_download": download,
            "xput_upload": 54.0,
            "latency": 18,
        }
    return {
        "mac": mac,
        "type": "udm",
        "model": "UDMPRO",
        "name": "Gateway",
        "version": "4.0.0",
        "last_wan_status": {"WAN": wan, "WAN_LTE_FAILOVER": lte},
        "last_wan_interfaces": {"WAN": {"ip": ipv4, "alive": wan == "online"}},
        "wan1": {
            "ifname": "eth8",
            "ipv6": ["fe80::1", ipv6],
            "ip": ipv4,
            "speed": speed,
            "full_duplex": duplex,
            "up": up,
            "max_speed": 10000,
        },
        "uplink": {
            "comment": active,
            "name": "eth8",
            "latency": 15,
            "speedtest_lastrun": speedtest_run,
            "speedtest_ping": 18,
            "speedtest_status": "Success",
            "xput_down": download,
            "xput_up": 54.0,
        },
        "uptime_stats": {
            "WAN": {"availability": 100.0, "latency_average": latency},
            "WAN_LTE_FAILOVER": {"availability": 99.5, "latency_average": 158},
        },
        "speedtest-status": progress,
        "last_lte_failover_transition_timestamp": transition,
    }


def lte_device(
    *,
    mac: str = LTE_MAC,
    name: str = "LTE backup",
    rx: int = 1_000_000,
    tx: int = 500_000,
    connected: Any = "yes",
    in_use: Any = False,
    hard: int | None = 8_000_000_000,
    soft: int | None = 6_000_000_000,
    limit: bool = True,
    rssi: str = "-77",
    pin_required: Any = True,
    pin_verified: Any = True,
    pin_tries: Any = 3,
) -> dict[str, Any]:
    """Return the LTE device's runtime object, secrets included as the console sends them."""
    return {
        "mac": mac,
        "type": "uap",
        "model": "ULTEPRO",
        "name": name,
        "version": "6.0.0",
        "lte_state": "ready",
        "lte_connected": connected,
        "lte_failover": in_use,
        "rx_bytes": rx,
        "tx_bytes": tx,
        "lte_hard_limit": hard,
        "lte_soft_limit": soft,
        "lte_data_limit_enabled": limit,
        "lte_rssi": rssi,
        "lte_rsrp": "-112",
        "lte_sim_pin": "9876",
        "lte_imei": "123456789012345",
        "lte_networkoperator": "Carrier",
        "lte_is_sim_pin_required": pin_required,
        "lte_is_sim_pin_verified": pin_verified,
        "lte_sim_pin_tries_left": pin_tries,
    }


def linkstation(*, online: bool = True, battery: Any = 80, rsrp: Any = -95) -> dict[str, Any]:
    """Return UniFi Protect's object of an alarm gateway, the modem's identifiers included."""
    return {
        "id": "ls-1",
        "mac": PROTECT_GATEWAY_RAW,
        "name": "Alarm gateway",
        "type": "USL-Gateway",
        "marketName": "SuperLink Gateway",
        "firmwareVersion": "1.0.0",
        "state": "CONNECTED" if online else "DISCONNECTED",
        "featureFlags": {"hasBattery": True, "hasLte": True},
        "power": {
            "battery": {"percentage": battery, "charging": "charging", "state": "normal"},
            "powerSource": {"activeSource": "poe", "poe": True},
        },
        "cellular": {
            "networkState": "ready",
            "signalPercent": 60,
            "signalRsrp": rsrp,
            "imei": "123456789012345",
            "sims": [{"slot": 1, "iccid": "8900000000000000001", "operatorName": "Carrier"}],
        },
    }


def glass_break_sensor(
    *, online: bool = True, enabled: bool = True, last_break: datetime | None = None
) -> dict[str, Any]:
    """Return UniFi Protect's object of a glass-break sensor."""
    return {
        "id": "s-1",
        "mac": GLASS_BREAK_RAW,
        "name": "Window",
        "type": "USL-GlassBreak",
        "marketName": "SuperLink Glass Break",
        "firmwareVersion": "1.0.0",
        "state": "CONNECTED" if online else "DISCONNECTED",
        "featureFlags": {"alarmTypes": ["glassBreak"]},
        "glassBreakSettings": {"isEnabled": enabled},
        "glassBreakTriggeredAt": int(last_break.timestamp() * 1000) if last_break else None,
    }


def air_sensor(**changes: Any) -> dict[str, Any]:
    """Return UniFi Protect's object of an UP-AirQuality sensor."""
    return {
        "id": "air-1",
        "mac": AIR_RAW,
        "name": "Study",
        "type": "UP-AirQuality",
        "marketName": "UP AirQuality",
        "firmwareVersion": "1.0.0",
        "latestFirmwareVersion": "1.0.0",
        "fwUpdateState": "upToDate",
        "isConnected": True,
        "state": "CONNECTED",
        "airQuality": {
            "co2": {"value": 655, "status": "good"},
            "pm2p5": {"value": 4.59, "status": "good"},
            "vape": {"value": 0, "status": "safe"},
        },
        "airQualitySettings": {
            "ringLedBrightness": 40,
            "ringLedMetric": 1,
            "nightModeEnabled": False,
            "nightModeBrightness": 10,
            "vapeSensitivitySettings": {"sensitivity": 50},
            "co2Settings": {"isEnabled": True, "lowThreshold": None, "highThreshold": 1000},
            "pm2p5Settings": {"isEnabled": True, "lowThreshold": None, "highThreshold": None},
        },
        "ledSettings": {"isEnabled": True},
        **changes,
    }


def protect_packet(
    changes: Any, *, action: str = "update", ident: str = "air-1", model: str = "sensor"
) -> bytes:
    """Return an update as UniFi Protect pushes it."""

    def frame(kind: int, content: Any) -> bytes:
        payload = zlib.compress(json.dumps(content).encode())
        return struct.pack(">BBBxI", kind, 1, 1, len(payload)) + payload

    return frame(1, {"action": action, "modelKey": model, "id": ident}) + frame(2, changes)


def lte_report_row(day: datetime, used: float, mac: str = LTE_MAC) -> dict[str, Any]:
    """Return a report row of the LTE device for the interval that starts at ``day``."""
    return {
        "ap": mac,
        "o": "ap",
        "time": int(day.timestamp() * 1000),
        "lte_rxbytes": used * 0.9,
        "lte_txbytes": used * 0.1,
    }


def teleport_client(
    name: str = "Phone",
    since: int = 1_700_000_000,
    client_id: str | None = None,
    down: int | None = 3_000_000,
    up: int | None = 200_000,
) -> dict[str, Any]:
    """Return a connected Teleport client as the console lists it.

    The console counts from its own side: ``tx_bytes`` is what it sent the
    client (the client's download), ``rx_bytes`` what it received (upload).
    """
    client: dict[str, Any] = {
        "type": "TELEPORT",
        "display_name": name,
        "assoc_time": since,
        "last_seen": since + 600,
        "status": "online",
        "ip": "192.0.2.200",
        "network_id": "net-lan",
    }
    if down is not None:
        client["tx_bytes"] = down
    if up is not None:
        client["rx_bytes"] = up
    if client_id is not None:
        client["id"] = client_id
    return client


def sync(raw: dict[str, Any], message: str = "device:sync") -> dict[str, Any]:
    """Wrap a runtime object in a websocket message."""
    return {"meta": {"message": message}, "data": [raw]}


def arm_profile(state: str, at: str | None, name: str = "Away") -> dict[str, Any]:
    """Return a profile of the alarm as Protect's official API has it."""
    return {"id": name.lower(), "title": name, "state": state, "state_set_at": at}


class FakeConsole:
    """Behaves like NetworkClient, as far as the integration uses it."""

    def __init__(self) -> None:
        self.devices: list[dict[str, Any]] = [
            gateway(),
            {"mac": "02:00:00:00:00:02", "type": "usw"},
            lte_device(),
        ]
        self.configs = wan_configs()
        # The unread critical notices of UniFi Network
        self.notices: list[dict[str, Any]] = []
        self.notices_error: NetworkError | None = None
        self.notices_mark_error: NetworkError | None = None
        self.notice_reads = 0
        self.notices_until: datetime | None = None
        self.notice_marks = 0
        self.clients: list[dict[str, Any]] = [
            {"type": "WIRED", "display_name": "Desk", "network_id": "net-lan"},
            {"type": "WIRELESS", "display_name": "Laptop", "network_id": "net-guest"},
            teleport_client(),
        ]
        self.networks = networks()
        # Every client the console saw: an old remote one and the connected one
        self.client_history: list[dict[str, Any]] = [
            {
                "type": "TELEPORT",
                "display_name": "Old tablet",
                "id": "c-old",
                "last_seen": 1_690_000_000,
                "status": "offline",
                "network_id": "net-lan",
            },
            {"type": "WIRED", "display_name": "Desk", "last_seen": 1_700_000_000},
        ]
        self.client_history_error: Exception | None = None
        self.client_history_calls = 0
        self.routes: list[dict[str, Any]] = []
        self.networks_error: Exception | None = None
        self.routes_error: Exception | None = None
        self.error: Exception | None = None
        # UniFi Protect: not installed unless a test sets it up
        self.linkstations: list[Any] = []
        self.protect_sensors: list[Any] = []
        self.protect_error: Exception | None = NetworkNotFoundError("HTTP 404")
        self.protect_calls = 0
        # Set to hold a read of Protect's sensors until the test releases it
        self.protect_gate: asyncio.Event | None = None
        self.protect_packets: asyncio.Queue[bytes | Exception | None] = asyncio.Queue()
        self.protect_listen_error: Exception | None = None
        self.protect_listen_calls = 0
        self.protect_changes: list[tuple[str, dict[str, Any]]] = []
        self.protect_write_error: Exception | None = None
        # Protect takes the acknowledgement although the request ends in the error above
        self.clears_anyway = False
        self.glass_break_clears: list[str] = []
        self.sensor_alarms: list[dict[str, Any]] = []
        self.sensor_alarms_error: Exception | None = None
        self.arm_events: list[dict[str, Any]] = []
        self.arm_events_error: Exception | None = None
        # The alarm's profiles in Protect's official API, and the keys it was asked with
        self.arm_profiles: list[dict[str, Any]] = []
        self.arm_profiles_error: Exception | None = None
        self.arm_profile_keys: list[str] = []
        # API keys created for a user, by its login name
        self.keys_created: list[tuple[str, str]] = []
        self.create_key_error: Exception | None = None
        self.arm_event_starts: list[datetime] = []
        self.sensor_alarm_calls = 0
        # The test of an alarm gateway: its answer, and what holds it back
        self.gateway_test: Any = {"passed": True, "battery": {}, "lte": {"networkState": "ready"}}
        self.gateway_test_gate: asyncio.Event | None = None
        self.gateway_tests: list[str] = []
        self.clients_error: Exception | None = None
        # Admin features: what the console answers about the user's rights and writes
        self.permissions: dict[str, list[str]] = {"network.management": ["admin"]}
        self.admin_error: Exception | None = None
        self.write_error: Exception | None = None
        self.writes: list[tuple[str, str]] = []
        self.speedtests: list[str] = []
        self.close_with_error = False
        self.detached = 0
        # Set to hold a poll's device request until the test releases it
        self.devices_gate: asyncio.Event | None = None
        self.listen_error: Exception | None = None
        self.messages: asyncio.Queue[Any] = asyncio.Queue()
        self.listening = asyncio.Event()
        self.listen_calls = 0
        self.created_with: list[tuple[str, str, str]] = []
        # The pinned fingerprint each client was created with
        self.pinned: list[str | None] = []
        # The fingerprint of the certificate the console presents; None: FINGERPRINT
        self.presented: str | None = None
        self.certificate_error: Exception | None = None
        # A write the console takes, but whose answer or check fails
        self.write_unknown: Exception | None = None
        # The LTE reports a billing day other than the 1st needs, by interval
        self.timezone: str | None = "Europe/Berlin"
        self.reports: dict[str, list[dict[str, Any]]] = {"daily": [], "monthly": []}
        self.report_error: Exception | None = None
        self.report_calls: list[tuple[str, datetime, datetime]] = []

    def set_gateway(self, raw: dict[str, Any]) -> None:
        """Replace the gateway's runtime object."""
        self.devices[0] = raw

    async def get_devices(self) -> list[dict[str, Any]]:
        if self.devices_gate is not None:
            await self.devices_gate.wait()
        if self.error:
            raise self.error
        return copy.deepcopy(self.devices)

    async def get_gateway(self, mac: str | None = None) -> dict[str, Any] | None:
        found = find_gateway(await self.get_devices(), mac)
        return copy.deepcopy(found) if found else None

    async def get_active_clients(self) -> list[dict[str, Any]]:
        if self.clients_error:
            raise self.clients_error
        return copy.deepcopy(self.clients)

    async def get_client_history(self) -> list[dict[str, Any]]:
        self.client_history_calls += 1
        if self.client_history_error:
            raise self.client_history_error
        return copy.deepcopy(self.client_history)

    async def get_networks(self) -> list[dict[str, Any]]:
        if self.networks_error:
            raise self.networks_error
        return copy.deepcopy(self.networks)

    async def get_traffic_routes(self) -> list[dict[str, Any]]:
        if self.routes_error:
            raise self.routes_error
        return copy.deepcopy(self.routes)

    def add_protect(self) -> None:
        """Install UniFi Protect with an alarm gateway and a glass-break sensor."""
        self.linkstations = [linkstation()]
        self.protect_sensors = [glass_break_sensor()]
        self.protect_error = None

    async def get_linkstations(self) -> list[dict[str, Any]]:
        self.protect_calls += 1
        if self.protect_error:
            raise self.protect_error
        return copy.deepcopy(self.linkstations)

    async def get_protect_sensors(self) -> list[dict[str, Any]]:
        if self.protect_error:
            raise self.protect_error
        answer = copy.deepcopy(self.protect_sensors)
        if self.protect_gate is not None:
            await self.protect_gate.wait()
        return answer

    async def get_sensor_alarms(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        self.sensor_alarm_calls += 1
        if self.sensor_alarms_error:
            raise self.sensor_alarms_error
        return copy.deepcopy(self.sensor_alarms)

    async def get_arm_events(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        self.arm_event_starts.append(start)
        if self.arm_events_error:
            raise self.arm_events_error
        return copy.deepcopy(self.arm_events)

    async def get_arm_profiles(self, api_key: str) -> list[dict[str, Any]]:
        self.arm_profile_keys.append(api_key)
        if self.arm_profiles_error:
            raise self.arm_profiles_error
        return copy.deepcopy(self.arm_profiles)

    async def create_api_key(self, name: str) -> str:
        if self.create_key_error:
            raise self.create_key_error
        self.keys_created.append((self.created_with[-1][1], name))
        return "created-key"

    async def change_protect_sensor(self, ident: str, changes: dict[str, Any]) -> None:
        if self.protect_write_error:
            raise self.protect_write_error
        self.protect_changes.append((ident, changes))

    async def clear_glass_break(self, ident: str) -> None:
        self.glass_break_clears.append(ident)
        if self.protect_write_error and not self.clears_anyway:
            raise self.protect_write_error
        for sensor in self.protect_sensors:
            if sensor["id"] == ident:
                sensor["glassBreakTriggeredAt"] = None
        if self.protect_write_error:
            raise self.protect_write_error

    async def get_critical_notices(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        self.notice_reads += 1
        self.notices_until = end
        if self.notices_error:
            raise self.notices_error
        return copy.deepcopy(self.notices)

    async def mark_critical_notices_read(self) -> None:
        self.notice_marks += 1
        if self.notices_mark_error:
            raise self.notices_mark_error
        self.notices = []

    async def test_linkstation(self, ident: str) -> Any:
        self.gateway_tests.append(ident)
        if self.gateway_test_gate is not None:
            await self.gateway_test_gate.wait()
        if self.protect_write_error:
            raise self.protect_write_error
        return copy.deepcopy(self.gateway_test)

    async def listen_protect(
        self, on_packet: Callable[[bytes], None], on_connect: Callable[[], None]
    ) -> None:
        self.protect_listen_calls += 1
        if self.protect_listen_error:
            raise self.protect_listen_error
        on_connect()
        while (packet := await self.protect_packets.get()) is not None:
            if isinstance(packet, Exception):
                raise packet
            on_packet(packet)

    async def push_protect(self, hass: HomeAssistant, packet: bytes | Exception | None) -> None:
        """Send an update of UniFi Protect and let Home Assistant handle it."""
        self.protect_packets.put_nowait(packet)
        await hass.async_block_till_done()

    async def get_wan_configs(self) -> list[dict[str, Any]]:
        if self.error:
            raise self.error
        return copy.deepcopy(self.configs)

    def detach(self) -> None:
        self.detached += 1

    async def get_timezone(self) -> str | None:
        if self.report_error:
            raise self.report_error
        return self.timezone

    async def get_lte_report(
        self, interval: str, macs: list[str], start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        if self.report_error:
            raise self.report_error
        self.report_calls.append((interval, start, end))
        return [r for r in copy.deepcopy(self.reports[interval]) if r.get("ap") in macs]

    async def can_manage_network(self) -> bool:
        if self.admin_error:
            raise self.admin_error
        if self.error:
            raise self.error
        return "admin" in self.permissions.get("network.management", [])

    async def get_fingerprint(self) -> str:
        if self.certificate_error:
            raise self.certificate_error
        return self.presented or FINGERPRINT

    async def set_wan_type(self, network_id: str, wan_type: str) -> str:
        if self.write_error:
            raise self.write_error
        self.writes.append((network_id, wan_type))
        for config in self.configs:
            if config.get("_id") == network_id:
                config["wan_type"] = wan_type
                if self.write_unknown:
                    raise self.write_unknown
                return wan_type
        return ""

    async def start_speedtest(self, mac: str) -> None:
        if self.write_error:
            raise self.write_error
        self.speedtests.append(mac)

    async def listen(
        self,
        on_message: Callable[[dict[str, Any]], None],
        on_connect: Callable[[], None] | None = None,
    ) -> None:
        self.listen_calls += 1
        if self.listen_error:
            raise self.listen_error
        self.listening.set()
        try:
            if on_connect is not None:
                on_connect()
            while (message := await self.messages.get()) is not CLOSE:
                on_message(message)
        finally:
            self.listening.clear()
        if self.close_with_error:
            raise NetworkError("connection dropped")

    async def push(self, hass: HomeAssistant, message: Any) -> None:
        """Send a websocket message and let Home Assistant handle it."""
        await self.listening.wait()
        self.messages.put_nowait(message)
        await hass.async_block_till_done()


@pytest.fixture
def console() -> Generator[FakeConsole]:
    """Replace the client by the simulated console."""
    fake = FakeConsole()

    def factory(
        _session: Any, host: str, username: str, password: str, fingerprint: str | None = None
    ) -> FakeConsole:
        fake.created_with.append((host, username, password))
        fake.pinned.append(fingerprint)
        return fake

    with patch("custom_components.network_plus.NetworkClient", side_effect=factory):
        yield fake


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """A configured console."""
    return MockConfigEntry(domain=DOMAIN, title="Gateway", unique_id=MAC, data=dict(ENTRY_DATA))


@pytest.fixture
def admin_entry() -> MockConfigEntry:
    """A configured console with the admin opt-in."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Gateway",
        unique_id=MAC,
        data={**ENTRY_DATA, **ADMIN_DATA},
    )


@pytest.fixture
async def setup_admin_entry(
    hass: HomeAssistant, console: FakeConsole, admin_entry: MockConfigEntry
) -> MockConfigEntry:
    """Set up the integration with admin credentials."""
    admin_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(admin_entry.entry_id)
    await hass.async_block_till_done()
    return admin_entry


@pytest.fixture
async def setup_entry(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry
) -> MockConfigEntry:
    """Set up the integration with the simulated console."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry
