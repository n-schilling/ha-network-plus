"""Local client for the UniFi Network application on a UniFi OS console.

The endpoints are the ones the console's own web interface uses; they are not
a published API. Every request goes through ``_request`` so a changed
interface fails in one place with a clear error.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
import json
from typing import Any
from urllib.parse import quote

from aiohttp import (
    ClientConnectorCertificateError,
    ClientError,
    ClientResponse,
    ClientSession,
    ClientTimeout,
    Fingerprint,
    ServerFingerprintMismatch,
    WSMsgType,
    WSServerHandshakeError,
)

from .arming import ARM_EVENTS
from .const import ARM_CHANGES_KEPT, SITE
from .model import normalize_mac

TIMEOUT = ClientTimeout(total=15)
# Protect answers the test of a gateway only when it is finished
GATEWAY_TEST_TIMEOUT = ClientTimeout(total=60)
# Seconds between websocket pings; a silent connection is noticed after twice that.
HEARTBEAT = 30
# The console protects writes with a token it hands out at login and with answers
CSRF_HEADER = "x-csrf-token"
# The known categories of UniFi Network's log
NOTICE_CATEGORIES = [
    "CLIENT_DEVICES",
    "INTERNET_AND_WAN",
    "POWER",
    "SECURITY",
    "UNIFI_DEVICES",
    "SOFTWARE_UPDATES",
    "UNIFI_ETHERNET_PORTS",
    "VPN",
]
NOTICES_PAGE = 100
# UniFi Protect's official API takes a key instead of a login
API_KEY_HEADER = "X-API-KEY"
# The API keys of the user who is logged in, as Home Assistant's UniFi Protect
# integration creates its own
API_KEYS = "/proxy/users/api/v2/user/self/keys"
# The session cookie; its token lives two hours (seen live), then the console answers 401
# and deletes the cookie with that answer
TOKEN_COOKIE = "TOKEN"
# The console's answer to too many login attempts: a lockout, not wrong credentials
LOGIN_LIMIT_REACHED = "AUTHENTICATION_FAILED_LIMIT_REACHED"
# The permission a user needs to change the network configuration
NETWORK_ADMIN = ("network.management", "admin")

# Device types of gateways in the UniFi Network application
GATEWAY_TYPES = frozenset({"udm", "ugw", "uxg"})


class NetworkError(Exception):
    """The console could not be reached or answered with an error."""


class NetworkServerError(NetworkError):
    """The console answered with a server error (5xx), for example while an application restarts."""


class NetworkNotFoundError(NetworkError):
    """The console does not know the address (HTTP 404), for example an endpoint of another version."""


class NetworkAuthError(NetworkError):
    """The console rejected the user name or password."""


class NetworkPermissionError(NetworkError):
    """The console refused a write: the user may not change the configuration."""


class NetworkCertificateError(NetworkError):
    """The console's certificate is not trusted: no valid chain, or not the pinned one.

    ``fingerprint`` is the SHA-256 fingerprint of the certificate the console
    presented, as lowercase hex, when it is known.
    """

    def __init__(self, message: str, fingerprint: str | None = None) -> None:
        """Initialize the error."""
        super().__init__(message)
        self.fingerprint = fingerprint


def refused(err: BaseException) -> bool:
    """Return whether ``err`` was raised because the console refused the user: login or rights."""
    return isinstance(err.__cause__, NetworkAuthError | NetworkPermissionError)


class NetworkWriteUnknownError(NetworkError):
    """A write went out, but whether the console took it is not known.

    The request timed out or the answer, or the check after it, failed: the
    console may have changed the configuration all the same.
    """


def normalize_fingerprint(value: str) -> str:
    """Return a SHA-256 fingerprint as lowercase hex without separators; "" if it is none."""
    digits = "".join(value.split()).replace(":", "").lower()
    if len(digits) != 64 or any(c not in "0123456789abcdef" for c in digits):
        return ""
    return digits


def format_fingerprint(value: str) -> str:
    """Return a fingerprint the way browsers show it: uppercase byte pairs with colons."""
    return ":".join(value[i : i + 2] for i in range(0, len(value), 2)).upper()


class NetworkClient:
    """Read the gateway and its uplinks; one login session per client."""

    def __init__(
        self,
        session: ClientSession,
        host: str,
        username: str,
        password: str,
        site: str = SITE,
        fingerprint: str | None = None,
    ) -> None:
        """Initialize the client; ``session`` should keep no cookies, the client sends the token.

        With ``fingerprint`` (SHA-256, hex) the console's certificate must be
        exactly that one; without, the session's certificate check applies.
        """
        self._session = session
        self._ssl: Fingerprint | bool = (
            Fingerprint(bytes.fromhex(fingerprint)) if fingerprint else True
        )
        self._host = host
        self._username = username
        self._password = password
        self._site = site
        self._logged_in = False
        self._login_lock = asyncio.Lock()
        # Counts successful logins, so concurrent callers log in only once
        self._login_generation = 0
        self._csrf = ""
        # The login UniFi Protect last accepted (-1: none)
        self._protect_generation = -1
        # Kept here, not in a cookie jar: a request still in flight with the old
        # token comes back with a 401 that deletes the cookie, also a fresh one
        self._token = ""

    @property
    def _base(self) -> str:
        return f"https://{self._host}"

    async def login(self, seen_generation: int | None = None) -> None:
        """Log in; the console keeps the session in a cookie.

        A caller that found the session rejected passes the login generation
        it saw; if another caller logged in meanwhile, nothing is done.
        """
        async with self._login_lock:
            if seen_generation is not None and seen_generation != self._login_generation:
                return
            try:
                async with self._session.post(
                    f"{self._base}/api/auth/login",
                    json={"username": self._username, "password": self._password},
                    timeout=TIMEOUT,
                    ssl=self._ssl,
                ) as resp:
                    if resp.status in (400, 401, 403):
                        # The console answers wrong credentials with 403 and an
                        # error code; 400 and 403 without it mean something else,
                        # for example a console that is still starting
                        code = await _error_code(resp)
                        if code == LOGIN_LIMIT_REACHED:
                            # Too many attempts: the console refuses for a while, whatever
                            # the password; asking for it would not help
                            raise NetworkError(f"login refused for now ({code})")
                        if resp.status == 401 or code.startswith("AUTHENTICATION_FAILED"):
                            raise NetworkAuthError(f"login rejected ({code or resp.status})")
                        detail = f" {code}" if code else ""
                        raise NetworkError(f"login refused (HTTP {resp.status}{detail})")
                    _raise_for_status(resp)
                    cookie = resp.cookies.get(TOKEN_COOKIE)
                    if cookie is None or not cookie.value:
                        raise NetworkError("login: no session token in the answer")
                    self._token = cookie.value
                    self._remember_csrf(resp)
            except (ClientError, TimeoutError) as err:
                raise _network_error(err) from err
            self._logged_in = True
            self._login_generation += 1

    def _session_rejected(self, generation: int) -> None:
        """Note an expired session, unless another caller renewed it meanwhile."""
        if self._login_generation == generation:
            self._logged_in = False

    def _auth_headers(self) -> dict[str, str]:
        return {"Cookie": f"{TOKEN_COOKIE}={self._token}"}

    def _remember_csrf(self, resp: ClientResponse) -> None:
        if token := resp.headers.get(CSRF_HEADER):
            self._csrf = token

    async def _request(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        renew: bool = True,
        limit: ClientTimeout = TIMEOUT,
    ) -> Any:
        """Send a request for a JSON document; log in first and once more when the session expired.

        Without ``renew`` a 401 only fails this request and leaves the session as it is.
        """
        for attempt in range(2):
            if not self._logged_in:
                await self.login(self._login_generation)
            generation = self._login_generation
            headers = self._auth_headers()
            if method != "GET":
                headers[CSRF_HEADER] = self._csrf
            try:
                async with self._session.request(
                    method,
                    f"{self._base}{path}",
                    json=body,
                    headers=headers,
                    timeout=limit,
                    ssl=self._ssl,
                ) as resp:
                    if resp.status == 401 and not renew:
                        raise NetworkAuthError(f"{path}: not accepted (HTTP 401)")
                    if resp.status == 401:
                        self._session_rejected(generation)
                        if attempt == 0:
                            continue
                        raise NetworkAuthError("session not accepted after a new login")
                    if resp.status == 403 and method != "GET":
                        raise NetworkPermissionError(f"{path}: the user may not write (HTTP 403)")
                    _raise_for_status(resp)
                    self._remember_csrf(resp)
                    return await _json(resp, path)
            except (ClientError, TimeoutError) as err:
                raise _network_error(err) from err
        raise NetworkError("unreachable")  # pragma: no cover

    async def _get(self, path: str) -> Any:
        return await self._request("GET", path)

    async def get_devices(self) -> list[dict[str, Any]]:
        """Return the runtime objects of all devices of the site."""
        body = await self._get(f"/proxy/network/api/s/{self._site}/stat/device")
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list):
            raise NetworkError("stat/device: unexpected answer")
        return [d for d in data if isinstance(d, dict)]

    async def get_gateway(self, mac: str | None = None) -> dict[str, Any] | None:
        """Return the gateway's runtime object, the one with ``mac`` if given."""
        return find_gateway(await self.get_devices(), mac)

    async def get_wan_configs(self) -> list[dict[str, Any]]:
        """Return the configured uplinks (name, network group, failover priority, WAN type)."""
        body = await self._get(
            f"/proxy/network/v2/api/site/{self._site}/wan/enriched-configuration"
        )
        if not isinstance(body, list):
            raise NetworkError("wan/enriched-configuration: unexpected answer")
        configs = (w.get("configuration") for w in body if isinstance(w, dict))
        return [c for c in configs if isinstance(c, dict)]

    async def get_networks(self) -> list[dict[str, Any]]:
        """Return the configured networks: local ones, uplinks and VPNs.

        The objects of uplinks and VPNs hold secrets; the model takes over
        only named fields of the local networks.
        """
        body = await self._get(f"/proxy/network/api/s/{self._site}/rest/networkconf")
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list):
            raise NetworkError("networkconf: unexpected answer")
        return [n for n in data if isinstance(n, dict)]

    async def get_traffic_routes(self) -> list[dict[str, Any]]:
        """Return the traffic routes (policy-based routing)."""
        body = await self._get(f"/proxy/network/v2/api/site/{self._site}/trafficroutes")
        if not isinstance(body, list):
            raise NetworkError("trafficroutes: unexpected answer")
        return [r for r in body if isinstance(r, dict)]

    async def get_client_history(self) -> list[dict[str, Any]]:
        """Return every client the console saw, remote ones included, without traffic."""
        body = await self._get(
            f"/proxy/network/v2/api/site/{self._site}/clients/history"
            "?onlyNonBlocked=true&includeTrafficUsage=false&withinHours=0"
        )
        if not isinstance(body, list):
            raise NetworkError("clients/history: unexpected answer")
        return [c for c in body if isinstance(c, dict)]

    async def get_active_clients(self) -> list[dict[str, Any]]:
        """Return the active clients, Teleport and VPN clients included."""
        body = await self._get(
            f"/proxy/network/v2/api/site/{self._site}/clients/active?includeTeleport=true"
        )
        if not isinstance(body, list):
            raise NetworkError("clients/active: unexpected answer")
        return [c for c in body if isinstance(c, dict)]

    async def get_linkstations(self) -> list[dict[str, Any]]:
        """Return UniFi Protect's gateways for alarm sensors (SuperLink).

        The objects hold the modem's IMEI and SIM card numbers; only named
        fields are taken over from them.
        """
        return await self._get_protect("linkstations")

    async def get_protect_sensors(self) -> list[dict[str, Any]]:
        """Return UniFi Protect's sensors."""
        return await self._get_protect("sensors")

    async def get_sensor_alarms(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        """Return the alarms of sensors in Protect's event log, the newest first."""
        return await self._get_protect(
            "events?types=sensorAlarm&orderDirection=DESC&withoutDescriptions=false&limit=500"
            f"&start={int(start.timestamp() * 1000)}&end={int(end.timestamp() * 1000)}"
        )

    async def get_arm_events(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        """Return when Protect's alarm was armed and disarmed from its event log, newest first."""
        types = "&".join(f"types={kind}" for kind in ARM_EVENTS)
        return await self._get_protect(
            f"events?{types}&orderDirection=DESC&withoutDescriptions=false&limit={ARM_CHANGES_KEPT}"
            f"&start={int(start.timestamp() * 1000)}&end={int(end.timestamp() * 1000)}"
        )

    async def _get_protect(self, collection: str) -> list[dict[str, Any]]:
        body = await self._read_protect(collection)
        if not isinstance(body, list):
            raise NetworkError(f"protect {collection}: unexpected answer")
        return [d for d in body if isinstance(d, dict)]

    async def _read_protect(self, path: str) -> Any:
        """Read from Protect; a 401 costs a login only if Protect accepted the present one before.

        Otherwise the user may have no access to Protect, and the session
        UniFi Network accepts stays as it is.
        """
        body = await self._request(
            "GET",
            f"/proxy/protect/api/{path}",
            renew=self._protect_generation == self._login_generation,
        )
        self._protect_generation = self._login_generation
        return body

    async def change_protect_sensor(self, ident: str, changes: dict[str, Any]) -> None:
        """Write changed settings of one of Protect's sensors; it takes the changed fields alone."""
        await self._request("PATCH", f"/proxy/protect/api/sensors/{ident}", changes)

    async def clear_glass_break(self, ident: str) -> None:
        """Acknowledge the glass break of one of Protect's sensors, as "Clear Event" there."""
        await self._request("POST", f"/proxy/protect/api/sensors/{ident}/glass-break/clear")

    async def get_arm_profiles(self, api_key: str) -> list[dict[str, Any]]:
        """Return the profiles of Protect's alarm with their state, from its official API.

        The only request with an API key: it carries no session and needs no login.
        """
        path = "/proxy/protect/integration/v1/external/arm-profiles"
        try:
            async with self._session.get(
                f"{self._base}{path}",
                headers={API_KEY_HEADER: api_key},
                timeout=TIMEOUT,
                ssl=self._ssl,
            ) as resp:
                if resp.status in (401, 403):
                    raise NetworkAuthError(f"{path}: API key not accepted (HTTP {resp.status})")
                _raise_for_status(resp)
                body = await _json(resp, path)
        except (ClientError, TimeoutError) as err:
            raise _network_error(err) from err
        if not isinstance(body, list) or not all(isinstance(profile, dict) for profile in body):
            raise NetworkError(f"{path}: unexpected answer")
        return body

    async def create_api_key(self, name: str) -> str:
        """Create an API key for the user and return it; the console shows it this once.

        Only for the config flow, when an administrator chose it there.
        """
        try:
            body = await self._request("POST", API_KEYS, {"name": name})
        except (
            NetworkAuthError,
            NetworkPermissionError,
            NetworkNotFoundError,
            NetworkCertificateError,
        ):
            raise
        except NetworkError as err:
            raise NetworkWriteUnknownError(f"{API_KEYS}: {err}") from err
        data = body.get("data") if isinstance(body, dict) else None
        api_key = data.get("full_api_key") if isinstance(data, dict) else None
        if not isinstance(api_key, str) or not api_key:
            raise NetworkWriteUnknownError(f"{API_KEYS}: no key in the answer")
        return api_key

    async def test_linkstation(self, ident: str) -> Any:
        """Test the battery and the modem of one of Protect's gateways; return its answer.

        The same test as "Run Test" in Protect. It takes some seconds.
        """
        return await self._request(
            "POST",
            f"/proxy/protect/api/linkstations/{ident}/backup-test",
            limit=GATEWAY_TEST_TIMEOUT,
        )

    async def get_timezone(self) -> str | None:
        """Return the console's time zone, for example "Europe/Berlin"; None if not set."""
        body = await self._get(f"/proxy/network/api/s/{self._site}/stat/sysinfo")
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            raise NetworkError("stat/sysinfo: unexpected answer")
        return str(data[0].get("timezone") or "") or None

    async def get_lte_report(
        self, interval: str, macs: list[str], start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        """Return the LTE traffic of the devices with ``macs`` per ``interval`` (daily, monthly).

        Every row carries the device's MAC (``ap``), the start of its interval
        in ms (``time``, midnight in the console's time zone) and the bytes
        received and sent over LTE in it. The console keeps daily rows for 90
        days and monthly rows for a year by default.
        """
        body = await self._request(
            "POST",
            f"/proxy/network/api/s/{self._site}/stat/report/{interval}.ap",
            {
                "attrs": ["lte_rxbytes", "lte_txbytes", "time"],
                "macs": macs,
                "start": int(start.timestamp() * 1000),
                "end": int(end.timestamp() * 1000),
            },
        )
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list):
            raise NetworkError(f"stat/report/{interval}.ap: unexpected answer")
        return [row for row in data if isinstance(row, dict)]

    async def can_manage_network(self) -> bool:
        """Return whether the user may change the network configuration."""
        body = await self._get("/api/users/self")
        permissions = body.get("permissions") if isinstance(body, dict) else None
        if not isinstance(permissions, dict):
            raise NetworkError("users/self: unexpected answer")
        area, level = NETWORK_ADMIN
        granted = permissions.get(area)
        return isinstance(granted, list) and level in granted

    async def set_wan_type(self, network_id: str, wan_type: str) -> str:
        """Set the WAN type of an uplink network and return the type the console kept.

        The console wants the whole network object back, so it is read first;
        its answer to the write carries only ``meta.rc``, so the network is
        read once more to see what it kept.
        """
        path = f"/proxy/network/api/s/{self._site}/rest/networkconf/{network_id}"
        network = await self._get_network(path, network_id)
        try:
            answer = await self._request("PUT", path, {**network, "wan_type": wan_type})
        except NetworkAuthError, NetworkPermissionError, NetworkCertificateError:
            # Refused before the console looked at the change
            raise
        except NetworkError as err:
            # A timeout or a server error: the console may have taken it all the same
            raise NetworkWriteUnknownError(f"networkconf {network_id}: {err}") from err
        _check_accepted(answer, f"networkconf {network_id}: write refused")
        try:
            return str((await self._get_network(path, network_id)).get("wan_type") or "")
        except NetworkError as err:
            raise NetworkWriteUnknownError(
                f"networkconf {network_id}: written, not read back ({err})"
            ) from err

    async def start_speedtest(self, mac: str) -> None:
        """Start a speed test on the gateway with ``mac``; it runs over the active uplink.

        The console's device manager answers at once with ``meta.rc``; the
        progress and the result show up in the gateway's runtime object
        (``speedtest-status``, ``uplink.speedtest_lastrun``).
        """
        answer = await self._request(
            "POST",
            f"/proxy/network/api/s/{self._site}/cmd/devmgr",
            {"mac": mac, "cmd": "speedtest"},
        )
        _check_accepted(answer, "speedtest: not started")

    async def get_critical_notices(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        """Return the unread critical notices of UniFi Network's log.

        A full page may leave some out, which the caller must not take for all.
        """
        path = f"/proxy/network/v2/api/site/{self._site}/system-log/critical"
        body = await self._request(
            "POST",
            path,
            {
                "timestampFrom": int(start.timestamp() * 1000),
                "timestampTo": int(end.timestamp() * 1000),
                "severities": ["LOW", "MEDIUM", "HIGH", "VERY_HIGH"],
                "categories": NOTICE_CATEGORIES,
                "type": "GENERAL",
                "pageNumber": 0,
                "pageSize": NOTICES_PAGE,
                "searchText": "",
            },
        )
        rows = body.get("data") if isinstance(body, dict) else body
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise NetworkError("system-log/critical: unexpected answer")
        return rows

    async def mark_critical_notices_read(self) -> None:
        """Mark all critical notices as read, as opening the log in UniFi Network does."""
        await self._request(
            "PUT",
            f"/proxy/network/v2/api/site/{self._site}/system-log/critical/mark-all-as-read",
        )

    async def _get_network(self, path: str, network_id: str) -> dict[str, Any]:
        body = await self._get(path)
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            raise NetworkError(f"networkconf {network_id}: unexpected answer")
        return data[0]

    async def get_fingerprint(self) -> str:
        """Return the SHA-256 fingerprint of the certificate the console presents, as hex.

        The connection is made with a fingerprint that cannot match, so it
        fails right after the handshake and nothing is sent; the error carries
        the certificate's fingerprint.
        """
        try:
            async with self._session.get(
                f"{self._base}/", timeout=TIMEOUT, ssl=Fingerprint(bytes(32))
            ):
                pass  # pragma: no cover
        except ServerFingerprintMismatch as err:
            return err.got.hex()
        except (ClientError, TimeoutError) as err:
            raise NetworkError(_describe(err)) from err
        # Unreachable: no certificate matches a fingerprint of zeros
        raise NetworkError("the console presented no certificate")  # pragma: no cover

    def detach(self) -> None:
        """Give the session's connector back; for a client that is no longer needed."""
        self._session.detach()

    async def listen(
        self,
        on_message: Callable[[dict[str, Any]], None],
        on_connect: Callable[[], None] | None = None,
    ) -> None:
        """Pass every websocket message to ``on_message`` until the connection ends.

        ``on_connect`` is called once the connection stands. Returns normally
        when an established connection closes; raises ``NetworkError`` when no
        connection could be made.
        """

        def _on_text(data: str) -> None:
            try:
                message = json.loads(data)
            except ValueError:
                return
            if isinstance(message, dict):
                on_message(message)

        if not self._logged_in:
            await self.login(self._login_generation)
        await self._listen(
            f"/proxy/network/wss/s/{self._site}/events?clients=v2",
            WSMsgType.TEXT,
            _on_text,
            on_connect,
        )

    async def listen_protect(
        self, on_packet: Callable[[bytes], None], on_connect: Callable[[], None]
    ) -> None:
        """Pass every update of UniFi Protect to ``on_packet``, like ``listen``.

        Protect starts after the update its bootstrap names. The bootstrap also
        holds secrets of the console; nothing else is taken from it.
        """
        bootstrap = await self._read_protect("bootstrap")
        last = bootstrap.get("lastUpdateId") if isinstance(bootstrap, dict) else None
        if not isinstance(last, str):
            raise NetworkError("protect bootstrap: unexpected answer")
        await self._listen(
            f"/proxy/protect/ws/updates?lastUpdateId={quote(last, safe='')}",
            WSMsgType.BINARY,
            on_packet,
            on_connect,
        )

    async def _listen(
        self,
        path: str,
        kind: WSMsgType,
        on_data: Callable[[Any], None],
        on_connect: Callable[[], None] | None,
    ) -> None:
        generation = self._login_generation
        try:
            async with self._session.ws_connect(
                f"wss://{self._host}{path}",
                heartbeat=HEARTBEAT,
                headers=self._auth_headers(),
                ssl=self._ssl,
            ) as ws:
                if on_connect is not None:
                    on_connect()
                async for msg in ws:
                    if msg.type is kind:
                        on_data(msg.data)
        except WSServerHandshakeError as err:
            if err.status == 401:
                self._session_rejected(generation)
            raise NetworkError(f"websocket refused (HTTP {err.status})") from err
        except (ClientError, TimeoutError) as err:
            raise _network_error(err) from err


def find_gateway(devices: list[dict[str, Any]], mac: str | None = None) -> dict[str, Any] | None:
    """Return the gateway among the devices, the one with ``mac`` if given."""
    for device in devices:
        if device.get("type") not in GATEWAY_TYPES:
            continue
        if mac is None or normalize_mac(device.get("mac")) == normalize_mac(mac):
            return device
    return None


def is_lte_device(device: dict[str, Any]) -> bool:
    """Return whether the runtime object is an LTE backup device."""
    return "lte_state" in device or "lte_connected" in device


def find_lte_devices(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the LTE backup devices among the devices."""
    return [d for d in devices if is_lte_device(d)]


async def _error_code(resp: ClientResponse) -> str:
    """Return the error code of the console's answer, "" if there is none."""
    try:
        body = await resp.json(content_type=None)
    except ValueError:
        return ""
    return str(body.get("code") or "") if isinstance(body, dict) else ""


def _check_accepted(answer: Any, what: str) -> None:
    """Raise unless the console's answer to a command carries ``meta.rc`` "ok"."""
    meta = answer.get("meta") if isinstance(answer, dict) else None
    if not isinstance(meta, dict) or meta.get("rc") != "ok":
        detail = meta.get("msg") if isinstance(meta, dict) else "unexpected answer"
        raise NetworkError(f"{what} ({detail})")


async def _json(resp: ClientResponse, path: str) -> Any:
    try:
        return await resp.json(content_type=None)
    except ValueError as err:
        raise NetworkError(f"{path}: no JSON in the answer") from err


def _raise_for_status(resp: ClientResponse) -> None:
    if resp.status >= 500:
        raise NetworkServerError(f"{resp.url.path}: HTTP {resp.status}")
    if resp.status == 404:
        raise NetworkNotFoundError(f"{resp.url.path}: HTTP 404")
    if resp.status >= 400:
        raise NetworkError(f"{resp.url.path}: HTTP {resp.status}")


def _describe(err: BaseException) -> str:
    return str(err) or type(err).__name__


def _network_error(err: BaseException) -> NetworkError:
    """Return the error for a failed connection; a distrusted certificate gets its own."""
    if isinstance(err, ServerFingerprintMismatch):
        return NetworkCertificateError(
            "the console presented another certificate than the pinned one", err.got.hex()
        )
    if isinstance(err, ClientConnectorCertificateError):
        return NetworkCertificateError(f"the console's certificate is not trusted ({err})")
    return NetworkError(_describe(err))
