"""Tests for the client, against a fake aiohttp session."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from http.cookies import SimpleCookie
import json
from typing import Any
from unittest.mock import MagicMock

from aiohttp import ClientError, WSMsgType, WSServerHandshakeError
import pytest

from custom_components.network_plus.api import (
    NetworkAuthError,
    NetworkClient,
    NetworkError,
    NetworkNotFoundError,
    NetworkPermissionError,
    NetworkServerError,
    NetworkWriteUnknownError,
    find_gateway,
    find_lte_devices,
    is_lte_device,
)

from .conftest import HOST, LTE_MAC, MAC, gateway, lte_device


class FakeResponse:
    """An aiohttp response with a status, a JSON body, headers and cookies."""

    def __init__(
        self,
        status: int,
        body: Any = None,
        path: str = "/",
        headers: dict[str, str] | None = None,
        cookies: dict[str, str] | None = None,
        gate: asyncio.Event | None = None,
    ) -> None:
        self.status = status
        self._body = body
        self.url = MagicMock(path=path)
        self.headers = headers or {}
        self.cookies: SimpleCookie | None = None
        if cookies is not None:
            self.cookies = SimpleCookie()
            for name, value in cookies.items():
                self.cookies[name] = value
        # The answer arrives only once the gate is open
        self.gate = gate

    async def json(self, content_type: str | None = None) -> Any:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeWebSocket:
    """A websocket that delivers a fixed list of messages."""

    def __init__(self, messages: list[tuple[WSMsgType, Any]]) -> None:
        self._messages = messages

    def __aiter__(self) -> AsyncIterator[Any]:
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[Any]:
        for kind, data in self._messages:
            yield MagicMock(type=kind, data=data)


class FakeSession:
    """Answers requests from queues; records what was asked."""

    def __init__(self) -> None:
        self.login: list[FakeResponse | Exception] = []
        self.gets: dict[str, list[FakeResponse | Exception]] = {}
        self.puts: dict[str, list[FakeResponse | Exception]] = {}
        self.writes: list[tuple[str, str, Any, dict[str, str]]] = []
        self.ws: FakeWebSocket | Exception = FakeWebSocket([])
        self.requests: list[tuple[str, str]] = []
        self.ws_urls: list[str] = []
        self.detached = False
        # The Cookie header of every request and websocket, in order
        self.sent_cookies: list[str | None] = []
        # The API keys sent
        self.sent_keys: list[str] = []
        # Opens once a request carries the token of the second login
        self.renewed = asyncio.Event()
        self._logins = 0

    def detach(self) -> None:
        self.detached = True

    @staticmethod
    @asynccontextmanager
    async def _answer(item: FakeResponse | Exception) -> AsyncIterator[FakeResponse]:
        await asyncio.sleep(0)  # a real request yields to the loop
        if isinstance(item, FakeResponse) and item.gate is not None:
            await item.gate.wait()
        if isinstance(item, Exception):
            raise item
        yield item

    def post(self, url: str, **kwargs: Any) -> Any:
        self.requests.append(("POST", url))
        assert kwargs["json"] == {"username": "user", "password": "pass"}
        assert "headers" not in kwargs  # a login carries no old token
        item = self.login.pop(0)
        if isinstance(item, FakeResponse) and item.status == 200 and item.cookies is None:
            # The console hands out a new token with every login
            self._logins += 1
            item.cookies = SimpleCookie({"TOKEN": f"token-{self._logins}"})
        return self._answer(item)

    def get(self, url: str, **kwargs: Any) -> Any:
        return self.request("GET", url, **kwargs)

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        self.requests.append((method, url))
        cookie = (kwargs.get("headers") or {}).get("Cookie")
        self.sent_cookies.append(cookie)
        if key := (kwargs.get("headers") or {}).get("X-API-KEY"):
            self.sent_keys.append(key)
        if cookie == "TOKEN=token-2":
            self.renewed.set()
        path = url.removeprefix(f"https://{HOST}")
        if method == "GET":
            return self._answer(self.gets[path].pop(0))
        self.writes.append((method, url, kwargs.get("json"), kwargs.get("headers") or {}))
        return self._answer(self.puts[path].pop(0))

    @asynccontextmanager
    async def ws_connect(self, url: str, **kwargs: Any) -> AsyncIterator[FakeWebSocket]:
        self.ws_urls.append(url)
        self.sent_cookies.append((kwargs.get("headers") or {}).get("Cookie"))
        if isinstance(self.ws, Exception):
            raise self.ws
        yield self.ws


DEVICES = "/proxy/network/api/s/default/stat/device"
WANS = "/proxy/network/v2/api/site/default/wan/enriched-configuration"
CLIENTS = "/proxy/network/v2/api/site/default/clients/active?includeTeleport=true"
NETWORKS = "/proxy/network/api/s/default/rest/networkconf"
LINKSTATIONS = "/proxy/protect/api/linkstations"
PROTECT_SENSORS = "/proxy/protect/api/sensors"
PROTECT_BOOTSTRAP = "/proxy/protect/api/bootstrap"
PROTECT_SENSOR = "/proxy/protect/api/sensors/air-1"
ROUTES = "/proxy/network/v2/api/site/default/trafficroutes"
HISTORY = (
    "/proxy/network/v2/api/site/default/clients/history"
    "?onlyNonBlocked=true&includeTrafficUsage=false&withinHours=0"
)


def _client(session: FakeSession) -> NetworkClient:
    return NetworkClient(session, HOST, "user", "pass")  # type: ignore[arg-type]


async def test_get_gateway_logs_in_once() -> None:
    """The first request logs in; later requests reuse the session."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    switch = {"mac": "02:00:00:00:00:02", "type": "usw"}
    body = {"data": [switch, gateway(), "junk"]}
    session.gets[DEVICES] = [FakeResponse(200, body), FakeResponse(200, body)]
    client = _client(session)
    assert (await client.get_gateway())["mac"] == MAC  # type: ignore[index]
    assert await client.get_gateway("02:00:00:00:00:99") is None
    assert [r[0] for r in session.requests] == ["POST", "GET", "GET"]
    assert session.requests[0][1] == f"https://{HOST}/api/auth/login"


async def test_session_expired_logs_in_again() -> None:
    """A 401 logs in again and repeats the request once."""
    session = FakeSession()
    session.login = [FakeResponse(200), FakeResponse(200)]
    session.gets[DEVICES] = [FakeResponse(401), FakeResponse(200, {"data": []})]
    assert await _client(session).get_devices() == []
    assert [r[0] for r in session.requests] == ["POST", "GET", "POST", "GET"]
    assert session.sent_cookies == ["TOKEN=token-1", "TOKEN=token-2"]


async def test_late_rejection_keeps_the_new_token() -> None:
    """A 401 that arrives after the new login does not cost the new token.

    The console deletes the token cookie with every 401. When the token
    expires, the poll's parallel requests come back one by one; the last one
    arrives after the first already logged in again. With the token in a
    cookie jar, that answer deleted the fresh token and the poll failed.
    """
    session = FakeSession()
    session.login = [FakeResponse(200), FakeResponse(200)]
    session.gets[DEVICES] = [FakeResponse(401), FakeResponse(200, {"data": []})]
    session.gets[WANS] = [
        FakeResponse(401, gate=session.renewed),
        FakeResponse(200, []),
    ]
    client = _client(session)
    await client.login()
    assert await asyncio.gather(client.get_devices(), client.get_wan_configs()) == [[], []]
    assert [r[0] for r in session.requests].count("POST") == 2
    # Both repeats carry the token of the second login
    assert session.sent_cookies[-2:] == ["TOKEN=token-2", "TOKEN=token-2"]


async def test_session_refused_twice() -> None:
    """A 401 right after a new login is an authentication error."""
    session = FakeSession()
    session.login = [FakeResponse(200), FakeResponse(200)]
    session.gets[DEVICES] = [FakeResponse(401), FakeResponse(401)]
    with pytest.raises(NetworkAuthError):
        await _client(session).get_devices()


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (401, None),
        (403, {"code": "AUTHENTICATION_FAILED_INVALID_CREDENTIALS", "message": "Invalid"}),
        (403, {"code": "AUTHENTICATION_FAILED_ACCOUNT_LOCKED"}),
    ],
)
async def test_login_rejected(status: int, body: Any) -> None:
    """A rejected login is an authentication error."""
    session = FakeSession()
    session.login = [FakeResponse(status, body)]
    with pytest.raises(NetworkAuthError):
        await _client(session).login()


async def test_login_locked_out_is_no_auth_error() -> None:
    """Too many attempts lock the console for a while; asking for the password would not help."""
    session = FakeSession()
    session.login = [FakeResponse(403, {"code": "AUTHENTICATION_FAILED_LIMIT_REACHED"})]
    with pytest.raises(NetworkError, match="for now") as err:
        await _client(session).login()
    assert not isinstance(err.value, NetworkAuthError)


@pytest.mark.parametrize("cookies", [{}, {"TOKEN": ""}, {"other": "x"}])
async def test_login_without_token(cookies: dict[str, str]) -> None:
    """A login answer without a session token is an error, not a session."""
    session = FakeSession()
    session.login = [FakeResponse(200, cookies=cookies)]
    client = _client(session)
    with pytest.raises(NetworkError, match="no session token") as err:
        await client.login()
    assert not isinstance(err.value, NetworkAuthError)


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (403, {"code": "API_ERROR"}),
        (400, None),
        (403, ValueError("no json")),
        (403, ["junk"]),
    ],
)
async def test_login_refused_for_other_reasons(status: int, body: Any) -> None:
    """A 400 or 403 without the credentials code is a network error, not wrong credentials."""
    session = FakeSession()
    session.login = [FakeResponse(status, body, path="/api/auth/login")]
    with pytest.raises(NetworkError, match="refused") as err:
        await _client(session).login()
    assert not isinstance(err.value, NetworkAuthError)


async def test_login_errors() -> None:
    """Server errors and connection errors are network errors."""
    session = FakeSession()
    session.login = [FakeResponse(500, path="/api/auth/login"), ClientError(), TimeoutError()]
    client = _client(session)
    with pytest.raises(NetworkError, match="HTTP 500"):
        await client.login()
    with pytest.raises(NetworkError, match="ClientError"):
        await client.login()
    with pytest.raises(NetworkError, match="TimeoutError"):
        await client.login()


async def test_get_errors() -> None:
    """HTTP errors, broken JSON, odd answers and lost connections are network errors."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[DEVICES] = [
        FakeResponse(502, path=DEVICES),
        FakeResponse(404, path=DEVICES),
        FakeResponse(400, path=DEVICES),
        FakeResponse(200, ValueError("no json")),
        FakeResponse(200, {"data": "x"}),
        FakeResponse(200, []),
        ClientError("gone"),
    ]
    session.gets[WANS] = [FakeResponse(200, {"data": []})]
    client = _client(session)
    # A server error has its own type: the poll keeps the last state for a while
    with pytest.raises(NetworkServerError, match="HTTP 502"):
        await client.get_devices()
    with pytest.raises(NetworkNotFoundError, match="HTTP 404") as err:
        await client.get_devices()
    assert not isinstance(err.value, NetworkServerError)
    with pytest.raises(NetworkError, match="HTTP 400") as err:
        await client.get_devices()
    assert not isinstance(err.value, NetworkNotFoundError)
    with pytest.raises(NetworkError, match="no JSON"):
        await client.get_devices()
    with pytest.raises(NetworkError, match="unexpected"):
        await client.get_devices()
    with pytest.raises(NetworkError, match="unexpected"):
        await client.get_devices()
    with pytest.raises(NetworkError, match="gone"):
        await client.get_devices()
    with pytest.raises(NetworkError, match="unexpected"):
        await client.get_wan_configs()


async def test_get_wan_configs() -> None:
    """The configuration part of every uplink is returned."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[WANS] = [
        FakeResponse(200, [{"configuration": {"name": "Cable"}}, {"details": {}}, "junk"])
    ]
    assert await _client(session).get_wan_configs() == [{"name": "Cable"}]


async def test_listen_passes_messages() -> None:
    """Text messages with a JSON object reach the callback; others are skipped."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    message = {"meta": {"message": "device:sync"}, "data": []}
    session.ws = FakeWebSocket(
        [
            (WSMsgType.TEXT, json.dumps(message)),
            (WSMsgType.TEXT, "not json"),
            (WSMsgType.TEXT, "[1]"),
            (WSMsgType.BINARY, "x"),
        ]
    )
    received: list[dict[str, Any]] = []
    connected: list[bool] = []
    await _client(session).listen(received.append, lambda: connected.append(True))
    assert received == [message]
    assert connected == [True]
    assert session.ws_urls == [f"wss://{HOST}/proxy/network/wss/s/default/events?clients=v2"]


async def test_listen_refused() -> None:
    """A refused websocket is a network error; 401 makes the next call log in."""
    session = FakeSession()
    session.login = [FakeResponse(200), FakeResponse(200)]
    session.ws = WSServerHandshakeError(MagicMock(), (), status=401)
    client = _client(session)
    connected: list[bool] = []
    with pytest.raises(NetworkError, match="HTTP 401"):
        await client.listen(lambda _m: None, lambda: connected.append(True))
    assert connected == []
    session.ws = ClientError("reset")
    with pytest.raises(NetworkError, match="reset"):
        await client.listen(lambda _m: None)
    assert [r[0] for r in session.requests] == ["POST", "POST"]


def test_find_gateway() -> None:
    """Only gateways count; the MAC is compared without case."""
    devices = [{"type": "usw", "mac": MAC}, gateway()]
    assert find_gateway(devices) is devices[1]
    assert find_gateway(devices, MAC.upper()) is devices[1]
    assert find_gateway([{"type": "usw"}]) is None


async def test_get_active_clients() -> None:
    """The clients come as a list; anything else is an error."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[CLIENTS] = [FakeResponse(200, [{"type": "WIRED"}, "junk"]), FakeResponse(200, {})]
    client = _client(session)
    assert await client.get_active_clients() == [{"type": "WIRED"}]
    with pytest.raises(NetworkError, match="unexpected"):
        await client.get_active_clients()


async def test_get_networks() -> None:
    """The networks come in the data list; anything else is an error."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[NETWORKS] = [
        FakeResponse(200, {"data": [{"_id": "net-lan"}, "junk"]}),
        FakeResponse(200, {"data": "x"}),
    ]
    client = _client(session)
    assert await client.get_networks() == [{"_id": "net-lan"}]
    with pytest.raises(NetworkError, match="unexpected"):
        await client.get_networks()


async def test_get_protect_devices() -> None:
    """Protect's gateways and sensors come as lists; without Protect the console answers 404."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[LINKSTATIONS] = [
        FakeResponse(200, [{"mac": "a"}, "junk"]),
        FakeResponse(200, {}),
        FakeResponse(404, path=LINKSTATIONS),
    ]
    session.gets[PROTECT_SENSORS] = [FakeResponse(200, [{"mac": "b"}])]
    client = _client(session)
    assert await client.get_linkstations() == [{"mac": "a"}]
    assert await client.get_protect_sensors() == [{"mac": "b"}]
    with pytest.raises(NetworkError, match="unexpected"):
        await client.get_linkstations()
    with pytest.raises(NetworkNotFoundError):
        await client.get_linkstations()


async def test_protect_401_keeps_the_session() -> None:
    """A user without access to Protect costs neither a login nor UniFi Network's session."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[LINKSTATIONS] = [FakeResponse(401)]
    session.gets[NETWORKS] = [FakeResponse(200, {"data": []})]
    client = _client(session)
    with pytest.raises(NetworkAuthError):
        await client.get_linkstations()
    # A second login would find no answer left
    assert await client.get_networks() == []
    assert session.login == []


async def test_get_client_history() -> None:
    """The client history comes as a list; anything else is an error."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[HISTORY] = [
        FakeResponse(200, [{"type": "TELEPORT"}, "junk"]),
        FakeResponse(200, {}),
    ]
    client = _client(session)
    assert await client.get_client_history() == [{"type": "TELEPORT"}]
    with pytest.raises(NetworkError, match="unexpected"):
        await client.get_client_history()


async def test_get_traffic_routes() -> None:
    """The routes come as a list; a console without them answers 404."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[ROUTES] = [
        FakeResponse(200, [{"_id": "route-1"}, "junk"]),
        FakeResponse(200, {}),
        FakeResponse(404, path=ROUTES),
    ]
    client = _client(session)
    assert await client.get_traffic_routes() == [{"_id": "route-1"}]
    with pytest.raises(NetworkError, match="unexpected"):
        await client.get_traffic_routes()
    with pytest.raises(NetworkNotFoundError):
        await client.get_traffic_routes()


def test_find_lte_devices() -> None:
    """The LTE devices are the ones with LTE fields."""
    devices = [{"type": "usw"}, gateway(), lte_device(), lte_device(mac="02:a1:b2:c3:d4:e7")]
    assert find_lte_devices(devices) == devices[2:]
    assert find_lte_devices(devices[:2]) == []
    assert is_lte_device({"lte_connected": True})
    assert not is_lte_device(gateway())


async def test_concurrent_callers_log_in_once() -> None:
    """Two requests that find the session rejected share one new login."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[DEVICES] = [FakeResponse(200, {"data": []}), FakeResponse(200, {"data": []})]
    client = _client(session)
    assert await asyncio.gather(client.get_devices(), client.get_devices()) == [[], []]
    assert [r[0] for r in session.requests] == ["POST", "GET", "GET"]


def test_detach() -> None:
    """Detaching gives the session's connector back."""
    session = FakeSession()
    _client(session).detach()
    assert session.detached is True


async def test_late_rejection_does_not_log_in_again() -> None:
    """Two requests whose sessions are both rejected share one renewal."""
    session = FakeSession()
    session.login = [FakeResponse(200), FakeResponse(200)]
    session.gets[DEVICES] = [
        FakeResponse(401),
        FakeResponse(401),
        FakeResponse(200, {"data": []}),
        FakeResponse(200, {"data": []}),
    ]
    client = _client(session)
    assert await asyncio.gather(client.get_devices(), client.get_devices()) == [[], []]
    assert [r[0] for r in session.requests].count("POST") == 2


NETCONF = "/proxy/network/api/s/default/rest/networkconf/net-wan"
SELF = "/api/users/self"
DEVMGR = "/proxy/network/api/s/default/cmd/devmgr"


async def test_can_manage_network() -> None:
    """The admin role for the Network application allows writes; anything else does not."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[SELF] = [
        FakeResponse(200, {"permissions": {"network.management": ["admin"]}}),
        FakeResponse(200, {"permissions": {"network.management": ["readonly"]}}),
        FakeResponse(200, {"permissions": {}}),
        FakeResponse(200, {"role": "admin"}),
    ]
    client = _client(session)
    assert await client.can_manage_network() is True
    assert await client.can_manage_network() is False
    assert await client.can_manage_network() is False
    with pytest.raises(NetworkError, match="unexpected"):
        await client.can_manage_network()


async def test_set_wan_type_sends_the_whole_network_with_the_token() -> None:
    """The network is read, changed and written back with the CSRF token of the login."""
    session = FakeSession()
    session.login = [FakeResponse(200, headers={"x-csrf-token": "tok-1"})]
    session.gets[NETCONF] = [
        FakeResponse(200, {"data": [{"_id": "net-wan", "name": "Cable", "wan_type": "dhcp"}]}),
        FakeResponse(200, {"data": [{"_id": "net-wan", "name": "Cable", "wan_type": "disabled"}]}),
    ]
    # The console answers a write with meta only; the network is read again
    session.puts[NETCONF] = [FakeResponse(200, {"meta": {"rc": "ok"}, "data": []})]
    client = _client(session)
    assert await client.set_wan_type("net-wan", "disabled") == "disabled"
    method, url, body, headers = session.writes[0]
    assert (method, url.endswith(NETCONF)) == ("PUT", True)
    assert body == {"_id": "net-wan", "name": "Cable", "wan_type": "disabled"}
    assert headers["x-csrf-token"] == "tok-1"


async def test_set_wan_type_errors() -> None:
    """Odd answers and a refused write are errors; a 403 names the missing rights."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[NETCONF] = [
        FakeResponse(200, {"data": []}),
        FakeResponse(200, {"data": [{"_id": "net-wan"}]}),
        FakeResponse(200, {"data": [{"_id": "net-wan"}]}),
        FakeResponse(200, {"data": [{"_id": "net-wan"}]}),
    ]
    session.puts[NETCONF] = [
        FakeResponse(200, {"meta": {"rc": "error", "msg": "api.err.Invalid"}}),
        FakeResponse(200, ["junk"]),
        FakeResponse(403, path=NETCONF),
    ]
    client = _client(session)
    with pytest.raises(NetworkError, match="unexpected answer"):
        await client.set_wan_type("net-wan", "disabled")
    with pytest.raises(NetworkError, match=r"write refused \(api.err.Invalid\)"):
        await client.set_wan_type("net-wan", "disabled")
    with pytest.raises(NetworkError, match=r"write refused \(unexpected answer\)"):
        await client.set_wan_type("net-wan", "disabled")
    with pytest.raises(NetworkPermissionError):
        await client.set_wan_type("net-wan", "disabled")


async def test_set_wan_type_outcome_unknown() -> None:
    """A write that may have reached the console is reported as such, not as refused."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    network = FakeResponse(200, {"data": [{"_id": "net-wan", "wan_type": "dhcp"}]})
    session.gets[NETCONF] = [
        network,
        FakeResponse(200, {"data": [{"_id": "net-wan", "wan_type": "dhcp"}]}),
        FakeResponse(502, path=NETCONF),
        FakeResponse(200, {"data": [{"_id": "net-wan", "wan_type": "dhcp"}]}),
    ]
    session.puts[NETCONF] = [
        ClientError("timeout"),
        FakeResponse(200, {"meta": {"rc": "ok"}}),
        FakeResponse(503, path=NETCONF),
    ]
    client = _client(session)
    with pytest.raises(NetworkWriteUnknownError, match="timeout"):
        await client.set_wan_type("net-wan", "disabled")
    with pytest.raises(NetworkWriteUnknownError, match="written, not read back"):
        await client.set_wan_type("net-wan", "disabled")
    with pytest.raises(NetworkWriteUnknownError, match="HTTP 503"):
        await client.set_wan_type("net-wan", "disabled")


async def test_start_speedtest() -> None:
    """The device manager gets the command with the gateway's MAC and the CSRF token."""
    session = FakeSession()
    session.login = [FakeResponse(200, headers={"x-csrf-token": "tok-2"})]
    session.puts[DEVMGR] = [
        FakeResponse(200, {"meta": {"rc": "ok"}, "data": []}),
        FakeResponse(200, {"meta": {"rc": "error", "msg": "api.err.SpeedtestInProgress"}}),
        FakeResponse(200, "junk"),
        FakeResponse(403, path=DEVMGR),
    ]
    client = _client(session)
    await client.start_speedtest(MAC)
    method, url, body, headers = session.writes[0]
    assert (method, url.endswith(DEVMGR)) == ("POST", True)
    assert body == {"mac": MAC, "cmd": "speedtest"}
    assert headers["x-csrf-token"] == "tok-2"
    with pytest.raises(NetworkError, match=r"not started \(api.err.SpeedtestInProgress\)"):
        await client.start_speedtest(MAC)
    with pytest.raises(NetworkError, match=r"not started \(unexpected answer\)"):
        await client.start_speedtest(MAC)
    with pytest.raises(NetworkPermissionError):
        await client.start_speedtest(MAC)


SYSINFO = "/proxy/network/api/s/default/stat/sysinfo"
DAILY = "/proxy/network/api/s/default/stat/report/daily.ap"


async def test_get_timezone() -> None:
    """The console's time zone comes from its system info; none set is None."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[SYSINFO] = [
        FakeResponse(200, {"data": [{"timezone": "Europe/Berlin"}]}),
        FakeResponse(200, {"data": [{"timezone": ""}]}),
        FakeResponse(200, {"data": []}),
    ]
    client = _client(session)
    assert await client.get_timezone() == "Europe/Berlin"
    assert await client.get_timezone() is None
    with pytest.raises(NetworkError, match="unexpected answer"):
        await client.get_timezone()


async def test_get_lte_report() -> None:
    """The report is asked for the LTE bytes of the devices, in ms, with the CSRF token."""
    session = FakeSession()
    session.login = [FakeResponse(200, headers={"x-csrf-token": "tok-3"})]
    row = {"ap": LTE_MAC, "time": 1_790_805_600_000, "lte_rxbytes": 10.5, "lte_txbytes": 2.0}
    session.puts[DAILY] = [
        FakeResponse(200, {"meta": {"rc": "ok"}, "data": [row, "junk"]}),
        FakeResponse(200, {"meta": {"rc": "ok"}}),
    ]
    client = _client(session)
    start = datetime(2026, 9, 1, tzinfo=UTC)
    end = datetime(2026, 10, 18, 12, tzinfo=UTC)
    assert await client.get_lte_report("daily", [LTE_MAC], start, end) == [row]
    method, url, body, headers = session.writes[0]
    assert (method, url.endswith(DAILY)) == ("POST", True)
    assert body == {
        "attrs": ["lte_rxbytes", "lte_txbytes", "time"],
        "macs": [LTE_MAC],
        "start": 1_788_220_800_000,
        "end": 1_792_324_800_000,
    }
    assert headers["x-csrf-token"] == "tok-3"
    with pytest.raises(NetworkError, match="unexpected answer"):
        await client.get_lte_report("daily", [LTE_MAC], start, end)


async def test_protect_401_after_it_was_readable_logs_in_again() -> None:
    """A session Protect accepted before has expired: that costs a new login."""
    session = FakeSession()
    session.login = [FakeResponse(200), FakeResponse(200)]
    session.gets[PROTECT_SENSORS] = [
        FakeResponse(200, []),
        FakeResponse(401),
        FakeResponse(200, [{"mac": "a"}]),
    ]
    client = _client(session)
    assert await client.get_protect_sensors() == []
    assert await client.get_protect_sensors() == [{"mac": "a"}]
    assert [r[0] for r in session.requests].count("POST") == 2


async def test_change_protect_sensor() -> None:
    """Only the changed fields go to Protect."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.puts[PROTECT_SENSOR] = [FakeResponse(200, {}), FakeResponse(403)]
    client = _client(session)
    changes = {"ledSettings": {"isEnabled": False}}
    await client.change_protect_sensor("air-1", changes)
    assert session.writes[0][0] == "PATCH"
    assert session.writes[0][2] == changes
    with pytest.raises(NetworkPermissionError):
        await client.change_protect_sensor("air-1", changes)


async def test_clear_glass_break() -> None:
    """The acknowledgement goes out without a body; Protect's empty answer is fine."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.puts["/proxy/protect/api/sensors/s-1/glass-break/clear"] = [FakeResponse(200, None)]
    await _client(session).clear_glass_break("s-1")
    assert session.writes[0][0] == "POST"
    assert session.writes[0][2] is None


async def test_create_api_key() -> None:
    """The key is read from the answer; without a clear one it may exist all the same."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    path = "/proxy/users/api/v2/user/self/keys"
    session.puts[path] = [
        FakeResponse(200, {"data": {"full_api_key": "new"}}),
        FakeResponse(403),
        FakeResponse(404),
        FakeResponse(500),
        TimeoutError(),
        FakeResponse(200, {"data": {}}),
        FakeResponse(200, []),
    ]
    client = _client(session)
    assert await client.create_api_key("Home") == "new"
    assert session.writes[0][0] == "POST"
    assert session.writes[0][2] == {"name": "Home"}
    for error in (NetworkPermissionError, NetworkNotFoundError, *[NetworkWriteUnknownError] * 4):
        with pytest.raises(error):
            await client.create_api_key("Home")


async def test_get_arm_profiles() -> None:
    """The official API gets the key and nothing of the session; no login is made for it."""
    session = FakeSession()
    path = "/proxy/protect/integration/v1/external/arm-profiles"
    profiles = [{"id": "p", "state": "disarmed"}]
    session.gets[path] = [
        FakeResponse(200, profiles),
        FakeResponse(401),
        FakeResponse(403),
        FakeResponse(404),
        FakeResponse(200, {"error": "x"}),
        FakeResponse(200, ["x"]),
        FakeResponse(200, ValueError("no JSON")),
        ClientError("gone"),
    ]
    client = _client(session)
    assert await client.get_arm_profiles("key") == profiles
    for error in (NetworkAuthError, NetworkAuthError, NetworkNotFoundError):
        with pytest.raises(error):
            await client.get_arm_profiles("key")
    for _ in range(4):
        with pytest.raises(NetworkError):
            await client.get_arm_profiles("key")
    assert session.sent_cookies == [None] * 8
    assert session.sent_keys == ["key"] * 8
    assert not any(method == "POST" for method, _ in session.requests)


async def test_get_sensor_alarms() -> None:
    """The event log is asked for the alarms of sensors in a period."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    path = (
        "/proxy/protect/api/events?types=sensorAlarm&orderDirection=DESC"
        "&withoutDescriptions=false&limit=500&start=1000&end=2000"
    )
    session.gets[path] = [FakeResponse(200, [{"id": "e"}])]
    start, end = (datetime.fromtimestamp(at, UTC) for at in (1, 2))
    assert await _client(session).get_sensor_alarms(start, end) == [{"id": "e"}]


async def test_get_arm_events() -> None:
    """The event log is asked for every change of the alarm in a period."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    path = (
        "/proxy/protect/api/events?types=arming&types=armed&types=disarmed&orderDirection=DESC"
        "&withoutDescriptions=false&limit=500&start=1000&end=2000"
    )
    session.gets[path] = [FakeResponse(200, [{"id": "e"}])]
    start, end = (datetime.fromtimestamp(at, UTC) for at in (1, 2))
    assert await _client(session).get_arm_events(start, end) == [{"id": "e"}]


async def test_linkstation() -> None:
    """The test of a gateway goes out without a body and hands Protect's answer back."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    path = "/proxy/protect/api/linkstations/ls-1/backup-test"
    session.puts[path] = [FakeResponse(200, {"passed": True})]
    assert await _client(session).test_linkstation("ls-1") == {"passed": True}
    assert session.writes[0][0] == "POST"
    assert session.writes[0][2] is None


async def test_listen_protect() -> None:
    """The updates start after the one the bootstrap names; only binary messages are passed on."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[PROTECT_BOOTSTRAP] = [FakeResponse(200, {"lastUpdateId": "a/b"})]
    session.ws = FakeWebSocket([(WSMsgType.TEXT, "x"), (WSMsgType.BINARY, b"y")])
    packets: list[bytes] = []
    connected: list[bool] = []
    await _client(session).listen_protect(packets.append, lambda: connected.append(True))
    assert packets == [b"y"]
    assert connected == [True]
    assert session.ws_urls == [f"wss://{HOST}/proxy/protect/ws/updates?lastUpdateId=a%2Fb"]


@pytest.mark.parametrize("body", [[], {}, {"lastUpdateId": 5}])
async def test_listen_protect_without_a_start(body: Any) -> None:
    """A bootstrap that names no update is an error, not an endless stream of old ones."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.gets[PROTECT_BOOTSTRAP] = [FakeResponse(200, body)]
    with pytest.raises(NetworkError):
        await _client(session).listen_protect(lambda _: None, lambda: None)
