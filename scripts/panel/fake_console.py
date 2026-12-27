"""A made-up UniFi OS console for the page checks: HTTPS on 127.0.0.1, its own certificate.

It answers the requests Network Plus makes (login, devices, uplink
configuration, clients, rights, writes, websocket) with made-up data in the
shape the console sends. Nothing in it comes from a real console.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import hashlib
import ipaddress
from pathlib import Path
import ssl
import time
from typing import Any

from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

USERNAME = "homeassistant"
PASSWORD = "panel-check-console"
ADMIN_USERNAME = "netadmin"
ADMIN_PASSWORD = "panel-check-console-admin"
SITE = "/proxy/network/api/s/default"
SITE_V2 = "/proxy/network/v2/api/site/default"
PROTECT = "/proxy/protect/api"
ARM_PROFILES = "/proxy/protect/integration/v1/external/arm-profiles"
PROTECT_API_KEY = "fake-api-key"


def certificate(directory: Path, name: str) -> tuple[ssl.SSLContext, str]:
    """A self-signed certificate for 127.0.0.1, as a console makes one; context and fingerprint."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "UniFi OS")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_file = directory / f"{name}.pem"
    key_file = directory / f"{name}.key"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(cert_file, key_file)
    return context, hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


class FakeConsole:
    """One console with a gateway, a cable uplink and an LTE backup, all made up."""

    def __init__(self, name: str, mac: str, lte_mac: str, ipv4: str, ipv6: str) -> None:
        self.name = name
        self.mac = mac
        self.lte_mac = lte_mac
        self.ipv4 = ipv4
        self.ipv6 = ipv6
        self.wan_type = "dhcp"
        # A check pulls the cable (False), or lets an uplink switched off in the
        # configuration move the traffic to the cellular backup, as a real gateway does
        self.cable = True
        self.fails_over = False
        # A check lets the gateway report the cellular backup offline although it
        # works, as a real one does after the data limit was reached
        self.lte_stuck = False
        # Whether the console runs UniFi Protect, and whether Protect reaches its gateway
        self.protect = False
        self.alarm_armed = False
        # A state only the official API knows, for example "breached"; and that API failing
        self.alarm_triggered = ""
        self.alarm_state_fails = False
        self.keys_created = 0
        self.event_log_fails = False
        self.alarm_gateway_online = True
        self.gateway_test_passes = True
        # An unread notice about repeated outages
        self.outage_notice = False
        # When glass broke in the kitchen, as Protect keeps it (seconds)
        self.glass_broke_at: int | None = None
        # The same of the garage's sensor, which Protect does not reach
        self.garage_broke_at: int | None = None
        self.switched_at: int | None = None
        self.port = 0
        self.fingerprint = ""
        # Fixed when the console starts: a run time that moves looks like a new test
        self.started = int(time.time())
        self._runner: web.AppRunner | None = None
        # The websockets of the integration: a switch is pushed at once, as the
        # gateway sends its state about once a second
        self._sockets: set[web.WebSocketResponse] = set()
        self._pushes: set[asyncio.Task[None]] = set()
        # The last speed test: run time, interface, download, upload, ping. A
        # speed test asked for finishes a moment later over the active uplink
        self.speedtest = (self.started - 3 * 3600, "eth8", 912.4, 48.7, 9)

    # The runtime objects, in the shape stat/device and the websocket send

    @property
    def on_backup(self) -> bool:
        """Whether the cellular backup carries the traffic."""
        return not self.cable or (self.fails_over and self.wan_type == "disabled")

    def switch(self) -> None:
        """Note the moment the traffic moved, as the gateway reports it, and push the gateway."""
        self.switched_at = int(time.time())
        self.push()

    def push(self) -> None:
        """Send the gateway over every websocket, as the gateway does with every change."""
        message = {"meta": {"message": "device:sync"}, "data": [self.gateway()]}
        loop = asyncio.get_running_loop()
        for ws in list(self._sockets):
            task = loop.create_task(ws.send_json(message))
            self._pushes.add(task)
            task.add_done_callback(self._pushes.discard)

    def gateway(self) -> dict[str, Any]:
        now = self.started
        backup = self.on_backup
        wan = "disabled" if self.wan_type == "disabled" else "online" if self.cable else "offline"
        run, iface, down, up, ping = self.speedtest
        return {
            "mac": self.mac,
            "type": "udm",
            "model": "UDMPRO",
            "name": self.name,
            "version": "4.0.0",
            "last_wan_status": {
                "WAN": wan,
                "WAN_LTE_FAILOVER": "offline" if self.lte_stuck else "online",
            },
            "last_wan_interfaces": {"WAN": {"ip": self.ipv4, "alive": True}},
            "wan1": {
                "ifname": "eth8",
                "ipv6": ["fe80::1", self.ipv6],
                "ip": self.ipv4,
                "speed": 2500,
                "full_duplex": True,
                "up": True,
                "max_speed": 10000,
            },
            "uplink": {
                "comment": "WAN_LTE_FAILOVER" if backup else "WAN",
                "name": "gre1" if backup else "eth8",
                "latency": 48 if backup else 12,
                "speedtest_lastrun": run,
                "speedtest_ping": ping,
                "speedtest_status": "Success",
                "xput_down": down,
                "xput_up": up,
            },
            "uptime_stats": {
                "WAN": {"availability": 99.97, "latency_average": 12},
                "WAN_LTE_FAILOVER": {"availability": 99.8, "latency_average": 48},
            },
            "speedtest-status": {
                "interface_name": iface,
                "source_interface": f"if!{iface}",
                "rundate": run,
                "runtime": 26,
                "status_download": 2,
                "status_ping": 2,
                "status_summary": 2,
                "status_upload": 2,
                "xput_download": down,
                "xput_upload": up,
                "latency": ping,
            },
            "last_lte_failover_transition_timestamp": (self.switched_at or now - 6 * 86400) * 1000,
        }

    def lte(self) -> dict[str, Any]:
        return {
            "mac": self.lte_mac,
            "type": "uap",
            "model": "ULTEPRO",
            "name": "LTE backup",
            "version": "6.0.0",
            "lte_state": "ready",
            "lte_connected": "yes",
            "lte_failover": self.on_backup,
            "rx_bytes": 1_610_000_000,
            "tx_bytes": 230_000_000,
            "lte_hard_limit": 10_000_000_000,
            "lte_soft_limit": 8_000_000_000,
            "lte_data_limit_enabled": True,
            "lte_rssi": "-71",
            "lte_rsrp": "-98",
            "lte_is_sim_pin_required": False,
            "lte_is_sim_pin_verified": True,
            "lte_sim_pin_tries_left": 3,
        }

    def linkstations(self) -> list[dict[str, Any]]:
        """UniFi Protect's gateway of the alarm's sensors."""
        return [
            {
                "id": "ls-1",
                "mac": "02000000A001",
                "name": "Alarm gateway",
                "marketName": "SuperLink Gateway",
                "firmwareVersion": "1.0.0",
                "state": "CONNECTED" if self.alarm_gateway_online else "DISCONNECTED",
                "featureFlags": {"hasBattery": True, "hasLte": True},
                "power": {
                    "battery": {"percentage": 80, "charging": "charging"},
                    "powerSource": {"activeSource": "poe"},
                },
                "cellular": {"signalPercent": 60, "signalRsrp": -95},
            }
        ]

    @staticmethod
    def other_sensors() -> list[dict[str, Any]]:
        """A door sensor, whose entities are in Home Assistant's own integration."""
        return [
            {
                "id": "entry-1",
                "mac": "02000000D001",
                "name": "Front door",
                "type": "USL-Entry",
                "marketName": "SuperLink Entry",
                "firmwareVersion": "1.0.0",
                "state": "CONNECTED",
                "mountType": "door",
                "isOpened": False,
                "openStatusChangedAt": int(time.time() - 3 * 3600) * 1000,
                "batteryStatus": {"percentage": 96, "isLow": False},
            }
        ]

    def alarm_sensors(self) -> list[dict[str, Any]]:
        """Glass-break sensors: one a check breaks, a break long ago, off, out of reach."""
        return [
            {
                "id": f"glass-{number}",
                "mac": f"02000000B00{number}",
                "name": name,
                "marketName": "SuperLink Glass Break",
                "state": state,
                "featureFlags": {"alarmTypes": ["glassBreak"]},
                "glassBreakSettings": {"isEnabled": enabled},
                "glassBreakTriggeredAt": None if at is None else at * 1000,
            }
            for number, (name, state, enabled, at) in enumerate(
                (
                    ("Kitchen", "CONNECTED", True, self.glass_broke_at),
                    ("Living room", "CONNECTED", True, self.started - 40 * 86400),
                    ("Workshop", "CONNECTED", False, None),
                    ("Garage", "DISCONNECTED", True, self.garage_broke_at),
                )
            )
        ]

    @staticmethod
    def air_sensors() -> list[dict[str, Any]]:
        """Two air quality sensors: one with a safe zone and a poor reading, one out of reach."""

        def air(number: int, name: str, connected: bool, co2: int) -> dict[str, Any]:
            return {
                "id": f"air-{number}",
                "mac": f"02000000C00{number}",
                "name": name,
                "type": "UP-AirQuality",
                "marketName": "UP AirQuality",
                "firmwareVersion": "1.0.0",
                "isConnected": connected,
                "airQuality": {
                    "aqi": {"value": 22, "status": "good"},
                    "co2": {"value": co2, "status": "moderate"},
                    "pm2p5": {"value": 4.6, "status": "good"},
                    "voc": {"value": 210, "status": "poor"},
                    "vape": {"value": 0, "status": "safe"},
                    "temperature": {"value": 21.4, "status": "neutral"},
                    "humidity": {"value": None, "status": "unknown"},
                },
                "airQualitySettings": {
                    "ringLedBrightness": 40,
                    "co2Settings": {"isEnabled": True, "lowThreshold": None, "highThreshold": 1000},
                },
            }

        return [air(0, "Study", True, 1240), air(1, "Hallway", False, 600)]

    def configs(self) -> list[dict[str, Any]]:
        return [
            {
                "_id": "net-wan",
                "name": "WAN",
                "wan_networkgroup": "WAN",
                "wan_failover_priority": 1,
                "wan_type": self.wan_type,
            },
            {
                "_id": "net-lte",
                "name": "LTE Failover WAN",
                "wan_networkgroup": "WAN_LTE_FAILOVER",
                "wan_failover_priority": -1,
                "wan_type": "static",
            },
        ]

    def networks(self) -> list[dict[str, Any]]:
        """The local networks, the guest network not on the cellular backup, and the uplinks."""
        return [
            {
                "_id": "net-lan",
                "name": "Default",
                "purpose": "corporate",
                "enabled": True,
                "lte_lan_enabled": True,
            },
            {
                "_id": "net-guest",
                "name": "Guest",
                "purpose": "guest",
                "enabled": True,
                "lte_lan_enabled": False,
            },
            *({**c, "purpose": "wan"} for c in self.configs()),
        ]

    @staticmethod
    def clients() -> list[dict[str, Any]]:
        return [
            {"type": "WIRED", "display_name": "Desk", "id": "c-desk", "network_id": "net-lan"},
            {
                "type": "TELEPORT",
                "id": "c-tablet",
                "display_name": "Travel tablet",
                "assoc_time": int(time.time()) - 42 * 60,
                "last_seen": int(time.time()) - 20,
                "status": "online",
                "network_id": "net-lan",
                "tx_bytes": 1_840_000_000,
                "rx_bytes": 96_000_000,
            },
        ]

    @staticmethod
    def client_history() -> list[dict[str, Any]]:
        """Every client the console saw: an old Teleport phone, a local client."""
        return [
            {
                "type": "TELEPORT",
                "id": "c-phone",
                "display_name": "Old phone",
                "last_seen": int(time.time()) - 40 * 86400,
                "status": "offline",
                "network_id": "net-lan",
            },
            {"type": "WIRED", "display_name": "Desk", "id": "c-desk"},
        ]

    # The server

    async def start(self, directory: Path) -> None:
        context, self.fingerprint = certificate(directory, self.name.lower())
        app = web.Application()
        app.router.add_get("/", self._root)
        app.router.add_post("/api/auth/login", self._login)
        app.router.add_get("/api/users/self", self._self)
        app.router.add_get(f"{SITE}/stat/device", self._devices)
        app.router.add_get(f"{SITE}/stat/sysinfo", self._sysinfo)
        app.router.add_get(f"{SITE}/rest/networkconf", self._networks)
        app.router.add_get(f"{SITE}/rest/networkconf/{{id}}", self._network)
        app.router.add_put(f"{SITE}/rest/networkconf/{{id}}", self._write_network)
        app.router.add_post(f"{SITE}/cmd/devmgr", self._command)
        app.router.add_get(f"{SITE_V2}/wan/enriched-configuration", self._wans)
        app.router.add_get(f"{SITE_V2}/clients/active", self._clients)
        app.router.add_get(f"{SITE_V2}/trafficroutes", self._routes)
        app.router.add_post(f"{SITE_V2}/system-log/critical", self._critical)
        app.router.add_put(f"{SITE_V2}/system-log/critical/mark-all-as-read", self._mark_read)
        app.router.add_get(f"{SITE_V2}/clients/history", self._client_history)
        app.router.add_get(f"{PROTECT}/linkstations", self._linkstations)
        app.router.add_post(f"{PROTECT}/linkstations/{{id}}/backup-test", self._gateway_test)
        app.router.add_post(f"{PROTECT}/sensors/{{id}}/glass-break/clear", self._clear_glass_break)
        app.router.add_get(ARM_PROFILES, self._arm_profiles)
        app.router.add_post("/proxy/users/api/v2/user/self/keys", self._create_key)
        app.router.add_get(f"{PROTECT}/events", self._events)
        app.router.add_get(f"{PROTECT}/sensors", self._alarm_sensors)
        app.router.add_get(f"{PROTECT}/bootstrap", self._bootstrap)
        app.router.add_get("/proxy/protect/ws/updates", self._protect_websocket)
        app.router.add_get("/proxy/network/wss/s/default/events", self._websocket)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0, ssl_context=context)
        await site.start()
        self.port = int(self._runner.addresses[0][1])

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()

    @property
    def host(self) -> str:
        return f"127.0.0.1:{self.port}"

    @staticmethod
    def _authorized(request: web.Request) -> bool:
        return request.cookies.get("TOKEN", "").startswith("token-")

    async def _root(self, request: web.Request) -> web.Response:
        return web.Response(text="UniFi OS")

    async def _login(self, request: web.Request) -> web.Response:
        body = await request.json()
        user = (body.get("username"), body.get("password"))
        if user not in ((USERNAME, PASSWORD), (ADMIN_USERNAME, ADMIN_PASSWORD)):
            return web.json_response(
                {"code": "AUTHENTICATION_FAILED_INVALID_CREDENTIALS"}, status=403
            )
        response = web.json_response({}, headers={"x-csrf-token": "csrf"})
        response.set_cookie("TOKEN", f"token-{user[0]}")
        return response

    async def _self(self, request: web.Request) -> web.Response:
        admin = request.cookies.get("TOKEN") == f"token-{ADMIN_USERNAME}"
        level = "admin" if admin else "readonly"
        return web.json_response({"permissions": {"network.management": [level]}})

    async def _devices(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return web.Response(status=401)
        return web.json_response({"data": [self.gateway(), self.lte()]})

    async def _sysinfo(self, request: web.Request) -> web.Response:
        return web.json_response({"data": [{"timezone": "Europe/Berlin"}]})

    async def _networks(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return web.Response(status=401)
        return web.json_response({"data": self.networks()})

    async def _client_history(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return web.Response(status=401)
        return web.json_response(self.client_history())

    async def _routes(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return web.Response(status=401)
        return web.json_response([])

    async def _network(self, request: web.Request) -> web.Response:
        config = next(c for c in self.configs() if c["_id"] == request.match_info["id"])
        return web.json_response({"data": [config]})

    async def _write_network(self, request: web.Request) -> web.Response:
        if request.cookies.get("TOKEN") != f"token-{ADMIN_USERNAME}":
            return web.Response(status=403)
        if request.match_info["id"] == "net-wan":
            self.wan_type = str((await request.json()).get("wan_type"))
            if self.fails_over:
                self.switch()
        return web.json_response({"meta": {"rc": "ok"}, "data": []})

    async def _command(self, request: web.Request) -> web.Response:
        if request.cookies.get("TOKEN") != f"token-{ADMIN_USERNAME}":
            return web.Response(status=403)
        if (await request.json()).get("cmd") == "speedtest":
            # The result a moment later, over the uplink that carries the traffic
            asyncio.get_running_loop().call_later(1.5, self._speedtest_done)
        return web.json_response({"meta": {"rc": "ok"}, "data": []})

    def _speedtest_done(self) -> None:
        if self.on_backup:
            self.speedtest = (int(time.time()), "gre1", 42.6, 8.1, 31)
        else:
            self.speedtest = (int(time.time()), "eth8", 905.2, 47.9, 10)
        self.push()

    async def _wans(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return web.Response(status=401)
        return web.json_response([{"configuration": c} for c in self.configs()])

    async def _clients(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return web.Response(status=401)
        return web.json_response(self.clients())

    async def _linkstations(self, request: web.Request) -> web.Response:
        return self._protect_answer(request, self.linkstations())

    def arm_events(self) -> list[dict[str, Any]]:
        """The alarm armed and disarmed by two users; armed again while ``alarm_armed``."""
        changes = [
            ("disarmed", 2, "Admin"),
            ("armed", 9, "3rd Party"),
            ("arming", 9.02, "3rd Party"),
            ("disarmed", 26, "3rd Party"),
            ("armed", 34, "3rd Party"),
        ]
        if self.alarm_armed:
            changes.insert(0, ("armed", 0.5, "3rd Party"))
        return [
            {
                "id": f"{state}-{hours}",
                "type": state,
                "start": int((time.time() - hours * 3600) * 1000),
                "metadata": {"armProfileId": "p-1", "armProfileName": "Away", "userName": user},
            }
            for state, hours, user in changes
        ]

    async def _events(self, request: web.Request) -> web.Response:
        """Changes of the alarm, or two glass breaks of the first sensor, days ago."""
        if "armed" in request.query.getall("types"):
            if self.event_log_fails:
                return web.Response(status=500)
            return self._protect_answer(request, self.arm_events())
        return web.json_response(
            [
                {
                    "start": (self.started - days * 86400) * 1000,
                    "metadata": {
                        "sensorId": {"text": "glass-1"},
                        "alarmType": {"text": "glassBreak"},
                    },
                }
                for days in (2, 9)
            ]
        )

    async def _gateway_test(self, request: web.Request) -> web.Response:
        if request.cookies.get("TOKEN") != f"token-{ADMIN_USERNAME}":
            return web.Response(status=403)
        await asyncio.sleep(1)
        reason = None if self.gateway_test_passes else "NotReady"
        return web.json_response(
            {
                "passed": self.gateway_test_passes,
                "battery": {},
                "lte": {"reason": reason, "networkState": "ready"},
            }
        )

    async def _arm_profiles(self, request: web.Request) -> web.Response:
        """The alarm's profile in Protect's official API, which takes a key only."""
        if request.headers.get("X-API-KEY") != PROTECT_API_KEY:
            return web.Response(status=401)
        if self.alarm_state_fails:
            return web.Response(status=500)
        last = self.arm_events()[0]
        return web.json_response(
            [
                {
                    "id": last["metadata"]["armProfileId"],
                    "title": last["metadata"]["armProfileName"],
                    "state": self.alarm_triggered or last["type"],
                    "state_set_at": datetime.fromtimestamp(last["start"] / 1000, UTC).isoformat(),
                }
            ]
        )

    async def _create_key(self, request: web.Request) -> web.Response:
        """Create the API key for the user who is logged in, and count it."""
        if not self._authorized(request):
            return web.Response(status=401)
        self.keys_created += 1
        return web.json_response({"data": {"full_api_key": PROTECT_API_KEY}})

    async def _critical(self, request: web.Request) -> web.Response:
        """The unread critical notices: the one about repeated outages, if there is one."""
        if not self._authorized(request):
            return web.Response(status=401)
        notice = {"event": "NETWORK_WAN_FAILED_MULTIPLE_TIMES", "status": "NEW"}
        return web.json_response([notice] if self.outage_notice else [])

    async def _mark_read(self, request: web.Request) -> web.Response:
        if request.cookies.get("TOKEN") != f"token-{ADMIN_USERNAME}":
            return web.Response(status=403)
        self.outage_notice = False
        return web.Response(status=204)

    async def _clear_glass_break(self, request: web.Request) -> web.Response:
        if request.cookies.get("TOKEN") != f"token-{ADMIN_USERNAME}":
            return web.Response(status=403)
        if request.match_info["id"] == "glass-0":
            self.glass_broke_at = None
        return web.Response()

    async def _alarm_sensors(self, request: web.Request) -> web.Response:
        return self._protect_answer(
            request, [*self.alarm_sensors(), *self.other_sensors(), *self.air_sensors()]
        )

    def _protect_answer(self, request: web.Request, data: list[dict[str, Any]]) -> web.Response:
        if not self._authorized(request):
            return web.Response(status=401)
        return web.json_response(data) if self.protect else web.Response(status=404)

    async def _bootstrap(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return web.Response(status=401)
        return web.json_response({"lastUpdateId": "u-1"})

    async def _protect_websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        async for _ in ws:
            pass
        return ws

    async def _websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        self._sockets.add(ws)
        try:
            async for _ in ws:
                pass
        finally:
            self._sockets.discard(ws)
        return ws
