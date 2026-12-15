"""Tests for reading the gateway and finding events."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.network_plus.model import (
    EVENT_FAILOVER,
    EVENT_PUBLIC_IP_CHANGED,
    EVENT_RESTORED,
    EVENT_UPLINK_DOWN,
    EVENT_UPLINK_UP,
    Drill,
    HeldCounters,
    LteReports,
    UplinkEvent,
    VpnClient,
    apply_billing,
    billing_period_start,
    brief_failover_candidate,
    client_key,
    detect_active_events,
    detect_address_events,
    detect_online_events,
    drill_progress,
    essentials,
    hold_lte_counters,
    lte_usage,
    normalize_mac,
    parse_clients,
    parse_lte,
    parse_lte_reports,
    parse_networks,
    parse_routes,
    parse_state,
    period_usage,
    stale_uplinks,
)

from .conftest import (
    IPV4,
    IPV6,
    LTE_MAC,
    MAC,
    SPEEDTEST_RUN,
    TRANSITION,
    gateway,
    kill_switch_route,
    lte_device,
    networks,
    teleport_client,
    wan_configs,
)


def test_parse_state() -> None:
    """Uplinks come in failover order, with names, latency and availability."""
    state = parse_state(gateway(), wan_configs())
    assert state.gateway.mac == MAC
    assert state.gateway.model == "UDMPRO"
    assert state.gateway.version == "4.0.0"
    # WAN2 is configured, but the gateway does not monitor it
    assert list(state.uplinks) == ["WAN", "WAN_LTE_FAILOVER"]
    wan = state.uplinks["WAN"]
    assert (wan.name, wan.online, wan.latency, wan.availability) == ("Cable", True, 14, 100.0)
    assert (wan.ipv4, wan.ipv6) == (IPV4, IPV6)
    assert state.uplinks["WAN_LTE_FAILOVER"].ipv4 is None
    assert state.latency == 14
    assert state.lte is None
    assert state.vpn_clients is None
    assert state.uplinks["WAN_LTE_FAILOVER"].name == "LTE"
    assert state.primary == "WAN"
    assert state.active == "WAN"
    assert state.backup_active is False
    assert state.last_transition == datetime.fromtimestamp(TRANSITION / 1000, UTC)


def test_failover_order_without_configuration() -> None:
    """Without configuration the key is the name and the order is alphabetical."""
    raw = gateway()
    raw["last_wan_status"] = {"WAN2": "online", "WAN": "online"}
    state = parse_state(raw, [])
    assert list(state.uplinks) == ["WAN", "WAN2"]
    assert state.uplinks["WAN2"].name == "WAN2"


def test_backup_active() -> None:
    """The backup is active while the gateway names it as uplink."""
    state = parse_state(gateway(wan="offline", active="WAN_LTE_FAILOVER"), wan_configs())
    assert state.uplinks["WAN"].online is False
    assert state.active == "WAN_LTE_FAILOVER"
    assert state.backup_active is True


def test_unknown_status_is_unknown() -> None:
    """A status the integration does not know is neither online nor offline."""
    state = parse_state(gateway(wan="degraded"), wan_configs())
    assert state.uplinks["WAN"].online is None


def test_active_falls_back_to_first_online() -> None:
    """Without a known uplink name the first online uplink carries the traffic."""
    state = parse_state(gateway(wan="offline", active="eth9"), wan_configs())
    assert state.active == "WAN_LTE_FAILOVER"
    # An uplink with unknown status before the first online one leaves it unknown
    state = parse_state(gateway(wan="degraded", active="eth9"), wan_configs())
    assert state.active is None
    assert state.backup_active is None
    raw = gateway(wan="offline", lte="offline")
    del raw["uplink"]
    state = parse_state(raw, wan_configs())
    assert state.active is None
    assert state.backup_active is None


def test_values_beyond_any_clock_or_number() -> None:
    """Infinity, NaN, huge timestamps and odd monitor fields give None, not an error."""
    raw = gateway()
    raw["last_lte_failover_transition_timestamp"] = float("inf")
    raw["uptime_stats"]["WAN"] = {"latency_average": float("nan"), "monitors": 5}
    raw["uplink"]["xput_down"] = float("inf")
    raw["uplink"]["speedtest_lastrun"] = 10**20
    raw["speedtest-status"]["xput_download"] = float("inf")
    raw["speedtest-status"]["rundate"] = 10**20
    state = parse_state(raw, wan_configs())
    assert state.last_transition is None
    wan = state.uplinks["WAN"]
    assert (wan.latency, wan.availability) == (None, None)
    assert state.speedtest is not None
    assert (state.speedtest.download, state.speedtest.last_run) == (None, None)
    assert parse_lte(lte_device(rx=float("inf"))).usage_bytes is None  # type: ignore[arg-type]


def test_missing_and_odd_fields() -> None:
    """Missing or malformed fields give None instead of an error."""
    raw = {
        "mac": "02:A1:B2:C3:D4:E5",
        "last_wan_status": {"WAN": "online"},
        "uptime_stats": {"WAN": {"latency_average": True, "availability": "n/a"}},
        "last_lte_failover_transition_timestamp": 0,
    }
    configs = [{"name": "No group"}, {"wan_networkgroup": "WAN", "wan_failover_priority": "x"}]
    state = parse_state(raw, configs)
    assert state.gateway.mac == "02:a1:b2:c3:d4:e5"
    assert state.gateway.name == "Gateway"
    assert state.gateway.model == "Gateway"
    assert state.gateway.version is None
    wan = state.uplinks["WAN"]
    assert (wan.name, wan.priority, wan.latency, wan.availability) == ("WAN", 0, None, None)
    assert state.last_transition is None
    raw["last_wan_status"] = "online"
    raw["uptime_stats"] = []
    assert parse_state(raw, []).uplinks == {}
    assert parse_state(raw, []).primary is None
    raw["uptime_stats"] = {"WAN": {"availability": True}}
    raw["last_wan_status"] = {"WAN": "online"}
    assert parse_state(raw, []).uplinks["WAN"].availability is None


def test_events_failover_and_restore() -> None:
    """Switching to the backup and back are two events, each naming both uplinks."""
    known: dict[str, str] = {}
    normal = parse_state(gateway(), wan_configs())
    assert detect_active_events(known, normal) == []  # the first state only seeds
    backup = parse_state(
        gateway(wan="offline", active="WAN_LTE_FAILOVER", transition=TRANSITION + 1000),
        wan_configs(),
    )
    events = detect_active_events(known, backup)
    assert [e.type for e in events] == [EVENT_FAILOVER]
    assert events[0].attributes == {
        "from_uplink": "WAN",
        "from_uplink_name": "Cable",
        "to_uplink": "WAN_LTE_FAILOVER",
        "to_uplink_name": "LTE",
    }
    assert detect_active_events(known, backup) == []
    back = parse_state(gateway(transition=TRANSITION + 2000), wan_configs())
    assert [e.type for e in detect_active_events(known, back)] == [EVENT_RESTORED]


def test_active_events_through_unknown() -> None:
    """A switch through a state with an unknown active uplink still fires."""
    known: dict[str, str] = {}
    detect_active_events(known, parse_state(gateway(), wan_configs()))
    unknown = parse_state(gateway(wan="degraded", active="eth9"), wan_configs())
    assert unknown.active is None
    assert detect_active_events(known, unknown) == []
    backup = parse_state(gateway(wan="offline", active="WAN_LTE_FAILOVER"), wan_configs())
    assert [e.type for e in detect_active_events(known, backup)] == [EVENT_FAILOVER]


def test_online_events_through_unknown() -> None:
    """Down and up are found against the last known status, also through an unknown one."""
    known: dict[str, bool] = {}
    assert detect_online_events(known, parse_state(gateway(), wan_configs())) == []
    assert known == {"WAN": True, "WAN_LTE_FAILOVER": True}
    assert detect_online_events(known, parse_state(gateway(wan="degraded"), wan_configs())) == []
    assert known["WAN"] is True
    events = detect_online_events(known, parse_state(gateway(wan="offline"), wan_configs()))
    assert [e.type for e in events] == [EVENT_UPLINK_DOWN]
    assert events[0].attributes == {"uplink": "WAN", "uplink_name": "Cable"}
    assert detect_online_events(known, parse_state(gateway(wan="offline"), wan_configs())) == []
    events = detect_online_events(known, parse_state(gateway(), wan_configs()))
    assert [e.type for e in events] == [EVENT_UPLINK_UP]


def test_brief_failover() -> None:
    """A newer switching time without a seen switch is a candidate for a brief failover."""
    before = parse_state(gateway(), wan_configs())
    after = parse_state(gateway(transition=TRANSITION + 5000), wan_configs())
    assert brief_failover_candidate(before, after, None) == after.last_transition
    # No candidate without timestamps, without a change, or off the preferred uplink
    assert brief_failover_candidate(after, after, None) is None
    assert brief_failover_candidate(after, before, None) is None
    none = parse_state(gateway(transition=0), wan_configs())
    assert brief_failover_candidate(none, after, None) is None
    assert brief_failover_candidate(before, none, None) is None
    on_lte = parse_state(
        gateway(active="WAN_LTE_FAILOVER", transition=TRANSITION + 1), wan_configs()
    )
    assert brief_failover_candidate(before, on_lte, None) is None


def test_no_events() -> None:
    """Nothing happens without a change, an unknown status or a missing uplink."""
    state = parse_state(gateway(), wan_configs())
    online: dict[str, bool] = {}
    active: dict[str, str] = {}
    detect_online_events(online, state)
    detect_active_events(active, state)
    assert detect_online_events(online, state) == []
    assert detect_active_events(active, state) == []
    unknown = parse_state(gateway(wan="degraded"), wan_configs())
    assert detect_online_events(online, unknown) == []
    raw = gateway()
    raw["last_wan_status"]["WAN2"] = "online"
    assert detect_online_events(online, parse_state(raw, wan_configs())) == []


def test_event_name_of_vanished_uplink() -> None:
    """An uplink the gateway no longer reports is named by its key."""
    known = {"active": "WAN2"}
    event = detect_active_events(known, parse_state(gateway(), wan_configs()))[0]
    assert event.type == EVENT_RESTORED
    assert event.attributes["from_uplink_name"] == "WAN2"


def test_normalize_mac() -> None:
    """MACs compare lower case; a missing one is empty."""
    assert normalize_mac("02:A1:B2:C3:D4:E5") == "02:a1:b2:c3:d4:e5"
    assert normalize_mac(None) == ""
    assert normalize_mac("") == ""


def test_availability_of_a_down_uplink() -> None:
    """Without summary values the monitors' average counts; without monitors nothing."""
    raw = gateway(wan="offline", active="WAN_LTE_FAILOVER")
    raw["uptime_stats"]["WAN"] = {
        "downtime": 45,
        "monitors": [
            {"availability": 0.0, "target": "a", "type": "icmp"},
            {"availability": 50.0, "target": "b", "type": "icmp"},
            {"target": "c"},
            "junk",
        ],
    }
    wan = parse_state(raw, wan_configs()).uplinks["WAN"]
    assert (wan.online, wan.latency, wan.availability) == (False, None, 25.0)
    raw["uptime_stats"]["WAN"] = {"monitors": "none"}
    assert parse_state(raw, wan_configs()).uplinks["WAN"].availability is None


def test_speedtest() -> None:
    """The last speed test comes from the gateway's uplink object."""
    speedtest = parse_state(gateway(), wan_configs()).speedtest
    assert speedtest is not None
    assert (speedtest.download, speedtest.upload, speedtest.ping) == (949.0, 54.0, 18)
    assert speedtest.last_run == datetime.fromtimestamp(SPEEDTEST_RUN, UTC)
    assert speedtest.status == "Success"
    raw = gateway()
    raw["uplink"] = {"comment": "WAN", "latency": 15}
    assert parse_state(raw, wan_configs()).speedtest is None
    raw["uplink"] = {"xput_down": "fast", "speedtest_lastrun": 0, "speedtest_status": ""}
    del raw["speedtest-status"]
    speedtest = parse_state(raw, wan_configs()).speedtest
    assert speedtest is not None
    assert (speedtest.download, speedtest.last_run, speedtest.status) == (None, None, None)
    # Without the status block: no running flag, no uplink
    assert (speedtest.running, speedtest.uplink) == (None, None)


def test_speedtest_uplink() -> None:
    """The interface of the last test maps to a WAN port's uplink, anything else to the backup."""
    assert parse_state(gateway(), wan_configs()).speedtest.uplink == "WAN"  # type: ignore[union-attr]
    # The LTE backup routes over a tunnel, which is no WAN port
    over_lte = parse_state(gateway(interface="gre1"), wan_configs()).speedtest
    assert over_lte.uplink == "WAN_LTE_FAILOVER"  # type: ignore[union-attr]
    # Only source_interface, with the console's prefix
    raw = gateway()
    del raw["speedtest-status"]["interface_name"]
    assert parse_state(raw, wan_configs()).speedtest.uplink == "WAN"  # type: ignore[union-attr]
    # No interface: not reported (the coordinator fills that in)
    assert parse_state(gateway(interface=None), wan_configs()).speedtest.uplink is None  # type: ignore[union-attr]
    # An unknown interface without a backup uplink to blame
    raw = gateway(interface="eth9")
    raw["last_wan_status"] = {"WAN": "online"}
    assert parse_state(raw, wan_configs()).speedtest.uplink is None  # type: ignore[union-attr]


def test_speedtest_running() -> None:
    """While a test runs, the status block has no result; the last result stays, without uplink."""
    assert parse_state(gateway(), wan_configs()).speedtest.running is False  # type: ignore[union-attr]
    running = parse_state(gateway(speedtest_summary=1), wan_configs()).speedtest
    assert running is not None
    assert (running.running, running.download, running.ping, running.uplink) == (
        True,
        949.0,
        18,
        None,
    )
    assert running.last_run == datetime.fromtimestamp(SPEEDTEST_RUN, UTC)
    raw = gateway()
    raw["speedtest-status"]["status_summary"] = "soon"
    assert parse_state(raw, wan_configs()).speedtest.running is None  # type: ignore[union-attr]


def test_speedtest_result_from_the_status_block() -> None:
    """A finished status block that is as new as the uplink object or newer carries the result."""
    # Right after a test the status block is ahead of the uplink object
    raw = gateway(speedtest_run=SPEEDTEST_RUN + 60, download=40.0)
    raw["uplink"]["speedtest_lastrun"] = SPEEDTEST_RUN
    raw["uplink"]["xput_down"] = 949.0
    speedtest = parse_state(raw, wan_configs()).speedtest
    assert speedtest is not None
    assert (speedtest.download, speedtest.upload, speedtest.ping) == (40.0, 54.0, 18)
    assert speedtest.last_run == datetime.fromtimestamp(SPEEDTEST_RUN + 60, UTC)
    # An uplink object without a run time still takes the status block
    raw["uplink"]["speedtest_lastrun"] = 0
    assert parse_state(raw, wan_configs()).speedtest.download == 40.0  # type: ignore[union-attr]
    # A status block older than the uplink object loses
    raw = gateway(download=10.0)
    raw["uplink"]["speedtest_lastrun"] = SPEEDTEST_RUN + 60
    raw["speedtest-status"]["xput_download"] = 20.0
    speedtest = parse_state(raw, wan_configs()).speedtest
    assert speedtest is not None
    assert (speedtest.download, speedtest.last_run) == (
        10.0,
        datetime.fromtimestamp(SPEEDTEST_RUN + 60, UTC),
    )


def test_latency_falls_back_to_uplink() -> None:
    """Without monitor values the gateway's uplink latency counts."""
    raw = gateway()
    del raw["uptime_stats"]
    assert parse_state(raw, wan_configs()).latency == 15
    assert parse_state(gateway(latency=0), wan_configs()).latency == 0  # 0 ms is a value
    raw = gateway(wan="offline", lte="offline", active="none")
    del raw["uplink"]
    assert parse_state(raw, wan_configs()).latency is None


def test_addresses() -> None:
    """Addresses come per uplink: IPv4 by network group, IPv6 from the matching port."""
    raw = gateway()
    raw["last_wan_status"]["WAN2"] = "online"
    raw["last_wan_interfaces"]["WAN2"] = {"ip": "not an address"}
    raw["wan2"] = {"ipv6": ["fe80::2", "::1", "ff02::1", "::", "junk", "2001:db8::9"]}
    state = parse_state(raw, wan_configs())
    assert (state.uplinks["WAN2"].ipv4, state.uplinks["WAN2"].ipv6) == (None, "2001:db8::9")
    raw["last_wan_interfaces"]["WAN2"] = {"ip": "0.0.0.0"}  # unspecified is no address
    assert parse_state(raw, wan_configs()).uplinks["WAN2"].ipv4 is None
    raw["last_wan_interfaces"]["WAN2"] = {"ip": "192.168.178.2"}  # private counts: double NAT
    raw["wan2"] = {"ipv6": ["fd00::2"]}  # a ULA counts as well
    wan2 = parse_state(raw, wan_configs()).uplinks["WAN2"]
    assert (wan2.ipv4, wan2.ipv6) == ("192.168.178.2", "fd00::2")
    raw["last_wan_interfaces"]["WAN"] = {"ip": "2001:db8::1"}  # an IPv6 is no IPv4
    raw["wan1"] = {"ipv6": "2001:db8::7"}  # a string is no list
    state = parse_state(raw, wan_configs())
    assert (state.uplinks["WAN"].ipv4, state.uplinks["WAN"].ipv6) == (None, None)
    raw["wan1"] = {"ipv6": ["fe80::1"]}
    assert parse_state(raw, wan_configs()).uplinks["WAN"].ipv6 is None


def test_parse_lte() -> None:
    """The LTE device gives usage, limits and signal; secrets are not taken over."""
    lte = parse_lte(lte_device())
    assert (lte.mac, lte.name, lte.model, lte.version) == (
        LTE_MAC,
        "LTE backup",
        "ULTEPRO",
        "6.0.0",
    )
    assert (lte.connected, lte.in_use) == (True, False)
    assert (lte.usage_bytes, lte.soft_limit, lte.hard_limit) == (
        1_500_000,
        6_000_000_000,
        8_000_000_000,
    )
    assert lte.limit_enabled is True
    assert (lte.rssi, lte.rsrp) == (-77, -112)
    assert lte.usage_percent == 0.01875
    assert "9876" not in repr(lte)
    assert "Carrier" not in repr(lte)


def test_parse_lte_odd_values() -> None:
    """Missing or odd fields give None, not an error."""
    lte = parse_lte(lte_device(connected=True, in_use="yes", hard=None, soft=None, limit=False))
    assert (lte.connected, lte.in_use, lte.hard_limit, lte.limit_enabled) == (
        True,
        None,
        None,
        False,
    )
    assert lte.usage_percent is None
    # A limit the console keeps but does not enforce gives no share either
    assert parse_lte(lte_device(limit=False)).usage_percent is None
    assert parse_lte(lte_device(connected="no")).connected is False
    assert parse_lte(lte_device(connected="maybe")).connected is None
    raw = lte_device(hard=0)
    del raw["rx_bytes"]
    del raw["name"]
    del raw["version"]
    lte = parse_lte(raw)
    assert (lte.usage_bytes, lte.usage_percent, lte.name, lte.version) == (
        None,
        None,
        "ULTEPRO",
        None,
    )
    raw = {"lte_state": "ready"}
    lte = parse_lte(raw)
    assert (lte.mac, lte.name, lte.model) == ("", "LTE backup", "LTE backup")


def test_parse_clients() -> None:
    """Only remote clients count, sorted by kind and name, named as well as possible."""
    clients = [
        {"type": "WIRED", "display_name": "Desk"},
        {"type": "WIRELESS", "display_name": "Laptop"},
        teleport_client("Zed"),
        teleport_client("Amy"),
        {"type": "VPN", "name": "Office", "assoc_time": "soon"},
        {"type": "vpn", "hostname": "road-warrior"},
        {"type": "VPN"},
        {"type": "TELEPORT", "display_name": "Gone", "status": "offline"},
        {"display_name": "No type"},
        "junk",
    ]
    parsed = parse_clients(clients)
    assert [(c.name, c.type, c.since) for c in parsed] == [
        ("Amy", "TELEPORT", datetime.fromtimestamp(1_700_000_000, UTC)),
        ("Zed", "TELEPORT", datetime.fromtimestamp(1_700_000_000, UTC)),
        ("Office", "VPN", None),
        ("VPN", "VPN", None),
        ("road-warrior", "VPN", None),
    ]
    assert len({c.key for c in parsed}) == 5
    assert parse_clients([]) == ()


def test_client_keys() -> None:
    """Two clients of the same name stay apart by their ID; the key is no ID itself."""
    first, second = parse_clients(
        [teleport_client("Phone", client_id="c1"), teleport_client("Phone", client_id="c2")]
    )
    assert first.key != second.key
    assert "c1" not in first.key
    # The same client keeps its key, also under another name
    assert parse_clients([teleport_client("Renamed", client_id="c1")])[0].key == first.key
    assert first.key == client_key("TELEPORT", "c1", "Phone")
    # Without an ID the name has to do
    assert client_key("VPN", None, "Laptop") == client_key("VPN", None, "Laptop")
    assert client_key("VPN", None, "Laptop") != client_key("VPN", None, "Desk")


def test_state_with_lte_and_clients() -> None:
    """LTE device and clients become part of the state."""
    state = parse_state(gateway(), wan_configs(), [lte_device()], [teleport_client()])
    assert state.lte is not None and state.lte[LTE_MAC].usage_bytes == 1_500_000
    assert parse_state(gateway(), wan_configs(), []).lte == {}
    assert state.vpn_clients == (
        VpnClient(
            "Phone",
            "TELEPORT",
            datetime.fromtimestamp(1_700_000_000, UTC),
            client_key("TELEPORT", None, "Phone"),
            down_bytes=3_000_000,
            up_bytes=200_000,
            network_id="net-lan",
        ),
    )
    # No counters or a broken one: unknown
    broken = parse_clients([{**teleport_client(down=None), "rx_bytes": -1}])
    assert (broken[0].down_bytes, broken[0].up_bytes, broken[0].network_id) == (
        None,
        None,
        "net-lan",
    )
    assert parse_clients([{**teleport_client(), "network_id": None}])[0].network_id is None
    assert state.known_remote is None


def test_known_remote() -> None:
    """Every remote client the console knows: connected ones first, then by when last seen."""
    history = [
        {"type": "TELEPORT", "display_name": "Old", "id": "a", "last_seen": 1_600_000_000},
        {"type": "TELEPORT", "name": "Newer", "id": "b", "last_seen": 1_650_000_000},
        {
            "type": "TELEPORT",
            "display_name": "Phone",
            "last_seen": 1_690_000_000,
            "status": "offline",
            "network_id": "net-lan",
        },
        {"type": "WIRED", "display_name": "Desk"},
        {"type": "VPN", "status": "online"},
        "junk",
    ]
    clients = [teleport_client(), {**teleport_client("Gone"), "status": "offline"}, "junk"]
    known = parse_state(gateway(), wan_configs(), None, clients, None, None, history).known_remote
    assert known is not None
    assert [(k.name, k.connected) for k in known] == [
        ("Phone", True),
        ("Newer", False),
        ("Old", False),
        ("VPN", False),
    ]
    phone = known[0]
    assert phone.last_seen == datetime.fromtimestamp(1_700_000_600, UTC)
    assert phone.network_id == "net-lan"
    assert known[3].last_seen is None
    # Without the active clients the history's status decides
    alone = parse_state(gateway(), wan_configs(), None, None, None, None, history).known_remote
    assert alone is not None
    assert [(k.name, k.connected) for k in alone][:2] == [("VPN", True), ("Phone", False)]


def test_essentials() -> None:
    """A push counts for uplinks, addresses, the active uplink, the LTE state and a speed test.

    Numbers alone (latency, a changed result with the same run time) do not count.
    """
    base = parse_state(gateway(), wan_configs(), [lte_device()])
    same = parse_state(gateway(latency=99, download=1.0), wan_configs(), [lte_device(rx=5)])
    assert essentials(base) == essentials(same)
    for other in (
        parse_state(gateway(speedtest_summary=1), wan_configs(), [lte_device()]),
        parse_state(gateway(speedtest_run=SPEEDTEST_RUN + 60), wan_configs(), [lte_device()]),
        parse_state(gateway(wan="offline"), wan_configs(), [lte_device()]),
        parse_state(gateway(ipv4="198.51.100.8"), wan_configs(), [lte_device()]),
        parse_state(gateway(ipv6="2001:db8::8"), wan_configs(), [lte_device()]),
        parse_state(gateway(active="WAN_LTE_FAILOVER"), wan_configs(), [lte_device()]),
        parse_state(gateway(transition=TRANSITION + 1), wan_configs(), [lte_device()]),
        parse_state(gateway(), wan_configs(), [lte_device(connected="no")]),
        parse_state(gateway(), wan_configs(), [lte_device(in_use=True)]),
        parse_state(gateway(), wan_configs(), [lte_device(), lte_device(mac="02:a1:b2:c3:d4:e7")]),
        parse_state(gateway(), wan_configs()),
    ):
        assert essentials(base) != essentials(other)


def test_address_events_across_an_outage() -> None:
    """Address changes count against the last known address, also through a gap."""
    known: dict[tuple[str, str], str] = {}
    before = parse_state(gateway(), wan_configs())
    assert detect_address_events(known, before) == []  # the first state only seeds
    assert known == {("WAN", "ipv4"): IPV4, ("WAN", "ipv6"): IPV6}
    raw = gateway()
    del raw["last_wan_interfaces"]
    del raw["wan1"]
    assert detect_address_events(known, parse_state(raw, wan_configs())) == []
    assert known[("WAN", "ipv4")] == IPV4  # a vanished address is kept
    after = parse_state(gateway(ipv4="198.51.100.8", ipv6="2001:db8::8"), wan_configs())
    events = detect_address_events(known, after)
    assert [e.type for e in events] == [EVENT_PUBLIC_IP_CHANGED, EVENT_PUBLIC_IP_CHANGED]
    assert events[0].attributes == {
        "uplink": "WAN",
        "uplink_name": "Cable",
        "family": "ipv4",
        "address": "198.51.100.8",
        "previous": IPV4,
    }
    assert events[1].attributes["family"] == "ipv6"
    assert events[1].attributes["address"] == "2001:db8::8"
    assert detect_address_events(known, after) == []


def test_brief_failover_not_for_a_seen_switch() -> None:
    """A transition timestamp within the tolerance after the last seen switch is no candidate."""
    before = parse_state(gateway(), wan_configs())
    after = parse_state(gateway(transition=TRANSITION + 5000), wan_configs())
    assert after.last_transition is not None
    seen = after.last_transition
    assert brief_failover_candidate(before, after, seen + timedelta(seconds=1)) is None
    assert brief_failover_candidate(before, after, seen - timedelta(seconds=29)) is None
    assert brief_failover_candidate(before, after, seen - timedelta(seconds=31)) == seen


def test_link_speed_of_the_port() -> None:
    """The WAN port's negotiated speed and duplex; nothing while the link is down."""
    state = parse_state(gateway(), wan_configs())
    wan = state.uplinks["WAN"]
    assert (wan.port, wan.link_speed, wan.full_duplex) == ("wan1", 2500, True)
    lte = state.uplinks["WAN_LTE_FAILOVER"]
    assert (lte.port, lte.link_speed, lte.full_duplex) == (None, None, None)
    down = parse_state(gateway(up=False), wan_configs()).uplinks["WAN"]
    assert (down.link_speed, down.full_duplex) == (None, None)
    zero = parse_state(gateway(speed=0), wan_configs()).uplinks["WAN"]
    assert zero.link_speed is None
    raw = gateway(duplex=True)
    raw["wan1"]["full_duplex"] = "yes"
    assert parse_state(raw, wan_configs()).uplinks["WAN"].full_duplex is None
    # A changed link speed is essential: a push with it updates the state
    assert essentials(state) != essentials(parse_state(gateway(speed=1000), wan_configs()))


@pytest.mark.parametrize(
    ("required", "verified", "tries", "expected"),
    [
        (True, True, 3, False),
        (True, False, 2, True),
        (True, True, 0, True),
        (False, None, None, False),
        (None, None, None, None),
        (True, None, 3, None),
        ("yes", "no", "1", True),
    ],
)
def test_sim_problem(
    required: object, verified: object, tries: object, expected: bool | None
) -> None:
    """A PIN the device could not verify, or no tries left, is a SIM problem."""
    lte = parse_lte(lte_device(pin_required=required, pin_verified=verified, pin_tries=tries))
    assert lte.sim_problem is expected
    assert lte.state == "ready"


def test_drill_results() -> None:
    """Durations and data of a drill, and what stays unknown."""
    start = datetime(2024, 1, 1, 12, 0, tzinfo=UTC)
    drill = Drill(started_at=start, usage_start=1000)
    assert (drill.completed, drill.failover_seconds, drill.restore_seconds, drill.data_used) == (
        False,
        None,
        None,
        None,
    )
    done = Drill(
        started_at=start,
        usage_start=1000,
        failover_at=start + timedelta(seconds=14),
        ended_at=start + timedelta(minutes=2),
        restored_at=start + timedelta(minutes=2, seconds=16),
        usage_end=61_000,
    )
    assert done.completed is True
    assert (done.failover_seconds, done.restore_seconds, done.data_used) == (14.0, 16.0, 60_000)
    # Came back before the switch-back (by hand in the console): no restore time
    manual = Drill(started_at=start, restored_at=start + timedelta(seconds=30))
    assert manual.completed is True and manual.restore_seconds is None
    early = Drill(
        started_at=start,
        ended_at=start + timedelta(seconds=40),
        restored_at=start + timedelta(seconds=30),
    )
    assert early.restore_seconds is None
    # A monthly reset in between makes the data unknown, a clock step the failover time 0
    reset = Drill(started_at=start, usage_start=5000, usage_end=100, restored_at=start)
    assert reset.data_used is None
    assert Drill(started_at=start, failover_at=start - timedelta(seconds=5)).failover_seconds == 0.0


def test_drill_stored_and_read_back() -> None:
    """The entry stores the drill as strings and numbers; unreadable data gives no drill."""
    start = datetime(2024, 1, 1, 12, 0, tzinfo=UTC)
    drill = Drill(started_at=start, usage_start=7, failover_at=start + timedelta(seconds=9))
    assert Drill.from_dict(drill.as_dict()) == drill
    assert drill.event_attributes() == {
        "started_at": "2024-01-01T12:00:00+00:00",
        "failover_seconds": 9.0,
        "restore_seconds": None,
        "data_used_bytes": None,
        "on_backup_at": "2024-01-01T12:00:09+00:00",
        "switched_back_at": None,
        "back_at": None,
        "speedtest": False,
        "result_at": None,
        "download": None,
        "upload": None,
        "ping": None,
        "error": None,
    }
    # A speed test over the backup keeps its result, read back as stored
    tested = Drill(
        started_at=start,
        speedtest=True,
        result_at=start + timedelta(seconds=40),
        download=42.5,
        upload=8.0,
        ping=31,
        error="no_return",
    )
    assert Drill.from_dict(tested.as_dict()) == tested
    odd = Drill.from_dict({"started_at": start.isoformat(), "speedtest": "yes", "error": 3})
    assert odd is not None and odd.speedtest is False and odd.error is None
    assert Drill.from_dict(None) is None
    assert Drill.from_dict({"usage_start": 1}) is None
    assert Drill.from_dict({"started_at": "yesterday"}) is None
    naive = Drill.from_dict({"started_at": "2024-01-01T12:00:00", "ended_at": 5})
    assert naive is not None and naive.started_at == start and naive.ended_at is None


def test_drill_progress() -> None:
    """The first failover and the return advance the drill; anything else leaves it."""
    start = datetime(2024, 1, 1, 12, 0, tzinfo=UTC)
    drill = Drill(started_at=start, usage_start=100)
    failover = UplinkEvent(EVENT_FAILOVER, {})
    restored = UplinkEvent(EVENT_RESTORED, {})
    at = start + timedelta(seconds=20)
    stepped = drill_progress(drill, [failover], at, 150)
    assert stepped.failover_at == at and stepped.usage_end is None
    # A second failover (flapping) keeps the first time
    assert drill_progress(stepped, [failover], at + timedelta(seconds=5), 160) == stepped
    done = drill_progress(stepped, [restored], at + timedelta(seconds=60), 400)
    assert done.completed and done.usage_end == 400 and done.data_used == 300
    assert drill_progress(done, [restored], at + timedelta(seconds=90), 500) == done
    assert drill_progress(drill, [UplinkEvent(EVENT_UPLINK_DOWN, {})], at, 1) == drill


def test_lte_usage_over_all_devices() -> None:
    """The usage of all LTE devices counts; none reporting gives None."""
    state = parse_state(
        gateway(), wan_configs(), [lte_device(), lte_device(mac="02:00:00:00:00:09", rx=10, tx=5)]
    )
    assert lte_usage(state) == 1_500_015
    assert lte_usage(parse_state(gateway(), wan_configs())) is None
    raw = lte_device()
    del raw["rx_bytes"]
    assert lte_usage(parse_state(gateway(), wan_configs(), [raw])) is None


ZONE = ZoneInfo("Europe/Berlin")


def _at(day: date, hour: int = 12) -> datetime:
    """Return a time on ``day`` in the console's time zone."""
    return datetime(day.year, day.month, day.day, hour, tzinfo=ZONE)


def _days(first: date, last: date, used: float) -> dict[date, float]:
    """Return the same usage for every day from ``first`` to ``last``."""
    return {first + timedelta(days=n): used for n in range((last - first).days + 1)}


def test_billing_period_start() -> None:
    """The period starts on the billing day of this month, or of the previous one before it."""
    assert billing_period_start(date(2026, 10, 18), 15) == date(2026, 10, 15)
    assert billing_period_start(date(2026, 10, 15), 15) == date(2026, 10, 15)
    assert billing_period_start(date(2026, 10, 14), 15) == date(2026, 9, 15)
    assert billing_period_start(date(2026, 1, 3), 28) == date(2025, 12, 28)


def test_period_usage_within_the_month() -> None:
    """Once the billing day has passed, the month's days before it come off the counter."""
    daily = _days(date(2026, 10, 1), date(2026, 10, 18), 100.0)
    # 14 days before the 15th; today's running bytes come from the counter
    assert period_usage(2_000, _at(date(2026, 10, 18)), 15, daily, None) == 600
    # The counter never goes below zero, whatever the reports say
    assert period_usage(1_000, _at(date(2026, 10, 18)), 15, daily, None) == 0
    assert period_usage(None, _at(date(2026, 10, 18)), 15, daily, None) is None


def test_period_usage_across_the_month() -> None:
    """Before the billing day, the previous month since the billing day adds to the counter."""
    daily = _days(date(2026, 9, 1), date(2026, 10, 3), 10.0)
    now = _at(date(2026, 10, 3))
    # September: 3_000 in all, 14 days before the 15th
    assert period_usage(500, now, 15, daily, 3_000.0) == 500 + 3_000 - 140
    # Without the month's total, its days since the billing day count: 16 days
    assert period_usage(500, now, 15, daily, None) == 500 + 160


def test_period_usage_counts_a_missing_day_as_used() -> None:
    """A gap in the reports before the billing day raises the usage, never lowers it."""
    daily = _days(date(2026, 9, 1), date(2026, 9, 30), 10.0)
    del daily[date(2026, 9, 3)]
    now = _at(date(2026, 10, 3))
    assert period_usage(500, now, 15, daily, 3_000.0) == 500 + 3_000 - 130
    # A total smaller than its days (a late roll-up) gives no negative tail
    assert period_usage(500, now, 15, daily, 50.0) == 500


def test_period_usage_before_the_console_resets() -> None:
    """Right after midnight on the 1st, a counter that still holds last month is not added twice."""
    daily = _days(date(2026, 9, 1), date(2026, 9, 30), 10.0)
    first = date(2026, 10, 1)
    assert period_usage(3_000, _at(first, 0), 15, daily, 3_000.0) == 3_000 - 140
    # Reset: the new month's bytes add to the previous month's tail
    assert period_usage(20, _at(first, 0), 15, daily, 3_000.0) == 20 + 3_000 - 140
    # Later on the 1st the counter belongs to the new month, however high
    assert period_usage(3_000, _at(first, 1), 15, daily, 3_000.0) == 3_000 + 3_000 - 140


def test_parse_lte_reports() -> None:
    """Rows become bytes per device and day in the console's time zone; odd rows are left out."""
    now = _at(date(2026, 10, 18))

    def row(day: date, rx: object, tx: object = 0.5, mac: str = LTE_MAC.upper()) -> dict:
        midnight = datetime(day.year, day.month, day.day, tzinfo=ZONE)
        return {
            "ap": mac,
            "time": int(midnight.timestamp() * 1000),
            "lte_rxbytes": rx,
            "lte_txbytes": tx,
        }

    daily = [
        row(date(2026, 9, 30), 10.0),
        row(date(2026, 10, 1), 20.0),
        row(date(2026, 10, 1), 1.0),  # the same day twice adds up
        row(date(2026, 10, 2), "junk"),
        {"ap": LTE_MAC, "lte_rxbytes": 1, "lte_txbytes": 1},
    ]
    monthly = [row(date(2026, 9, 1), 900.0), row(date(2026, 10, 1), 50.0)]
    reports = parse_lte_reports(daily, monthly, ZONE, now)
    assert reports.day == date(2026, 10, 18)
    # Midnight in Berlin is the evening before in UTC; the day is the console's
    assert reports.daily == {LTE_MAC: {date(2026, 9, 30): 10.5, date(2026, 10, 1): 22.0}}
    assert reports.previous_month == {LTE_MAC: 900.5}


def test_apply_billing() -> None:
    """The billing period's bytes and start go to every LTE device; old reports give unknown."""
    state = parse_state(gateway(), wan_configs(), [lte_device(rx=1_000_000_000, tx=0)])
    now = _at(date(2026, 10, 18))
    reports = LteReports(
        day=now.date(),
        read_at=now,
        daily={LTE_MAC: _days(date(2026, 10, 1), date(2026, 10, 14), 50_000_000.0)},
        previous_month={},
    )
    assert apply_billing(state, reports, now, 1) is state
    lte = apply_billing(state, reports, now, 15).lte[LTE_MAC]  # type: ignore[index]
    assert (lte.billing_day, lte.period_bytes) == (15, 300_000_000)
    assert lte.period_start == datetime(2026, 10, 15, tzinfo=ZONE)
    assert lte.plan_bytes == 300_000_000
    assert lte.usage_percent == 3.75
    assert lte.month_percent == 12.5
    assert lte.highest_percent == 12.5
    stale = replace(reports, day=date(2026, 10, 17))
    lte = apply_billing(state, stale, now, 15).lte[LTE_MAC]  # type: ignore[index]
    assert (lte.period_bytes, lte.usage_percent, lte.highest_percent) == (None, None, 12.5)
    assert apply_billing(state, None, now, 15).lte[LTE_MAC].period_bytes is None  # type: ignore[index]
    no_lte = parse_state(gateway(), wan_configs(), [])
    assert apply_billing(no_lte, reports, now, 15) is no_lte


def test_highest_percent_without_a_limit() -> None:
    """Without a data plan limit there is no share at all."""
    assert parse_lte(lte_device(limit=False)).highest_percent is None


LOCAL = [
    {"type": "WIRED", "network_id": "net-lan"},
    {"type": "WIRELESS", "network_id": "net-lan"},
    {"type": "WIRELESS", "network_id": "net-guest"},
    teleport_client(),
    "junk",
]


def _two_wans(wan: str = "offline", wan2: str = "online", active: str = "WAN2") -> dict[str, Any]:
    """Return a gateway with two wired uplinks and no cellular backup."""
    raw = gateway(wan=wan, active=active)
    raw["last_wan_status"] = {"WAN": wan, "WAN2": wan2}
    raw["wan2"] = {"ifname": "eth9", "speed": 1000, "full_duplex": True, "up": wan2 == "online"}
    return raw


def _networked(raw: dict[str, Any], routes: list[Any] | None = None, **kwargs: Any) -> Any:
    return parse_state(
        raw, wan_configs(), None, LOCAL, networks(), [] if routes is None else routes, **kwargs
    )


def test_parse_networks() -> None:
    """Only enabled local networks count; secrets of uplinks and VPNs stay behind."""
    found = parse_networks([*networks(), "junk", {"purpose": "guest"}], LOCAL)
    assert list(found) == ["net-lan", "net-guest"]  # by name: Default, Guest
    lan, guest = found.values()
    assert (lan.name, lan.internet_access, lan.cellular_backup, lan.clients) == (
        "Default",
        True,
        True,
        2,
    )
    assert (guest.cellular_backup, guest.clients) == (False, 1)
    assert "secret" not in repr(found)


def test_parse_networks_details() -> None:
    """A missing flag is unknown, internet access off counts, clients without a network are not counted."""
    raw = [
        {"_id": "a", "purpose": "corporate", "internet_access_enabled": False},
        {"_id": "b", "name": "B", "purpose": "corporate", "lte_lan_enabled": "yes"},
    ]
    found = parse_networks(raw, [{"type": "WIRED"}])
    assert found["a"].name == "a"
    assert found["a"].internet_access is False
    assert found["b"].cellular_backup is None
    assert found["a"].clients is None
    assert parse_networks(raw, None)["a"].clients is None
    # No local client at all: every network has none
    assert parse_networks(raw, [teleport_client()])["a"].clients == 0


def test_parse_routes() -> None:
    """Only enabled routes with kill switch for all internet traffic of networks or all clients bind."""
    route = kill_switch_route()
    routes = parse_routes(
        [
            route,
            kill_switch_route(target="net-vpn", network=None),
            {**route, "enabled": False},
            {**route, "kill_switch_enabled": False},
            {**route, "matching_target": "DOMAIN"},
            {**route, "network_id": None},
            {**route, "target_devices": None},
            {**route, "target_devices": [{"type": "CLIENT", "client_mac": "02:00:00:00:00:09"}]},
            {**route, "target_devices": [{"type": "NETWORK"}, "junk"]},
            "junk",
        ]
    )
    assert [(r.target, r.networks) for r in routes] == [
        ("net-wan", frozenset({"net-guest"})),
        ("net-vpn", None),
    ]


def test_network_internet_on_the_preferred_uplink() -> None:
    """A wired uplink carries every network; the cellular backup only the assigned ones."""
    state = _networked(gateway())
    lan, guest = state.networks.values()
    assert state.network_internet(lan) is True
    assert state.network_internet(guest) is True
    wan, lte = state.uplinks.values()
    assert state.uplink_serves(guest, wan) is True
    assert state.uplink_serves(guest, lte) is False
    assert state.uplink_serves(lan, lte) is True


def test_network_internet_on_the_cellular_backup() -> None:
    """Over the cellular backup a network not assigned to it has no internet."""
    state = _networked(gateway(wan="offline", active="WAN_LTE_FAILOVER"))
    lan, guest = state.networks.values()
    assert state.network_internet(lan) is True
    assert state.network_internet(guest) is False
    unknown = replace(lan, cellular_backup=None)
    assert state.network_internet(unknown) is None


def test_network_internet_on_a_second_wired_uplink() -> None:
    """Two wired uplinks, no cellular backup: the second one carries every network."""
    state = _networked(_two_wans())
    assert state.active == "WAN2"
    for network in state.networks.values():
        assert state.network_internet(network) is True


def test_network_internet_without_uplink() -> None:
    """Every uplink down: no network has internet; an unknown uplink leaves it unknown."""
    down = _networked(_two_wans(wan2="offline", active="eth9"))
    assert down.active is None
    assert [down.network_internet(n) for n in down.networks.values()] == [False, False]
    unknown = _networked(_two_wans(wan="degraded", wan2="offline", active="eth9"))
    assert [unknown.network_internet(n) for n in unknown.networks.values()] == [None, None]


def test_network_without_internet_access() -> None:
    """A network without internet access never reaches it, over no uplink."""
    state = _networked(gateway())
    lan = replace(next(iter(state.networks.values())), internet_access=False)
    assert state.network_internet(lan) is False
    assert state.uplink_serves(lan, state.uplinks["WAN"]) is False


def test_network_internet_without_known_routes() -> None:
    """Unread traffic routes may bind a network anywhere: unknown."""
    state = parse_state(gateway(), wan_configs(), None, LOCAL, networks(), None)
    assert state.routes is None
    lan = next(iter(state.networks.values()))
    assert state.network_internet(lan) is None
    assert state.uplink_serves(lan, state.uplinks["WAN"]) is None


def test_kill_switch_route_binds_a_network() -> None:
    """A network bound to a wired uplink by a kill switch has internet only while that uplink does."""
    routes = [kill_switch_route(target="net-wan")]
    up = _networked(gateway(), routes)
    lan, guest = up.networks.values()
    assert up.network_internet(guest) is True
    assert up.uplink_serves(guest, up.uplinks["WAN_LTE_FAILOVER"]) is False
    down = _networked(gateway(wan="offline", active="WAN_LTE_FAILOVER"), routes)
    assert down.network_internet(guest) is False
    assert down.network_internet(lan) is True
    unknown = _networked(gateway(wan="degraded"), routes)
    assert unknown.network_internet(guest) is None


def test_kill_switch_route_to_a_vpn() -> None:
    """A network bound to a VPN client: whether that VPN is up is not known here."""
    state = _networked(gateway(), [kill_switch_route(target="net-vpn", network=None)])
    lan, guest = state.networks.values()
    assert state.network_internet(lan) is None
    assert state.network_internet(guest) is None
    assert state.uplink_serves(lan, state.uplinks["WAN"]) is False


def _lte(**changes: Any) -> dict[str, Any]:
    return {**lte_device(), **changes}


@pytest.mark.parametrize(
    ("raw", "lte", "expected"),
    [
        # Reported offline, the device registered, ready and within its limit
        (gateway(lte="offline"), [lte_device()], {"WAN_LTE_FAILOVER": "device"}),
        # The gateway routes over it: proof, whatever the device says
        (
            gateway(wan="offline", lte="offline", active="WAN_LTE_FAILOVER"),
            [lte_device(connected="no")],
            {"WAN_LTE_FAILOVER": "carried"},
        ),
        (gateway(lte="offline"), None, {}),
        # Reported online: nothing stuck
        (gateway(), [lte_device()], {}),
        # A wired uplink offline is no backup device's business, and its status
        # changes a few seconds before the active uplink does
        (gateway(wan="offline", active="WAN_LTE_FAILOVER"), [lte_device()], {}),
        (gateway(wan="offline"), [lte_device()], {}),
        # At its data limit the console is right
        (gateway(lte="offline"), [lte_device(rx=8_000_000_000)], {}),
        (gateway(lte="offline"), [_lte(rx_bytes=None)], {}),
        # Without a data limit the device decides alone
        (gateway(lte="offline"), [lte_device(limit=False)], {"WAN_LTE_FAILOVER": "device"}),
        (gateway(lte="offline"), [lte_device(hard=None)], {"WAN_LTE_FAILOVER": "device"}),
        (gateway(lte="offline"), [lte_device(connected="no")], {}),
        (gateway(lte="offline"), [_lte(lte_state="disconnected")], {}),
        (gateway(lte="offline"), [lte_device(pin_verified=False)], {}),
        (gateway(lte="offline"), [], {}),
    ],
)
def test_stale_uplinks(
    raw: dict[str, Any], lte: list[dict[str, Any]] | None, expected: dict[str, str]
) -> None:
    """An uplink reported offline counts as stuck only with evidence that it works."""
    assert stale_uplinks(parse_state(raw, wan_configs(), lte)) == expected


def _counted(used: int, period: int | None = None, start: datetime | None = None) -> Any:
    """Return a state whose LTE device counted ``used`` bytes this month."""
    state = parse_state(gateway(), wan_configs(), [lte_device(rx=used, tx=0)])
    device = replace(state.lte[LTE_MAC], period_bytes=period, period_start=start)  # type: ignore[index]
    return replace(state, lte={LTE_MAC: device})


HOLD_NOW = datetime(2026, 10, 18, 12, tzinfo=UTC)
GB = 1_000_000_000


def test_lte_counter_small_step_back_is_held() -> None:
    """A reading a few kilobytes behind the last one keeps the last value."""
    state, held = hold_lte_counters(_counted(12 * GB), {}, HOLD_NOW)
    assert held[LTE_MAC] == HeldCounters(month=date(2026, 10, 1), usage_bytes=12 * GB)
    state, held = hold_lte_counters(_counted(12 * GB - 4_000), held, HOLD_NOW)
    assert state.lte[LTE_MAC].usage_bytes == 12 * GB  # type: ignore[index]
    # Up to 1 % of the value, at least 1 MiB, is a stale reading
    state, held = hold_lte_counters(_counted(12 * GB - 120_000_000), held, HOLD_NOW)
    assert state.lte[LTE_MAC].usage_bytes == 12 * GB  # type: ignore[index]
    state, held = hold_lte_counters(_counted(1_048_576), {}, HOLD_NOW)
    state, held = hold_lte_counters(_counted(0), held, HOLD_NOW)
    assert state.lte[LTE_MAC].usage_bytes == 1_048_576  # type: ignore[index]
    # Growing again is taken as it is
    state, held = hold_lte_counters(_counted(12 * GB + 1), held, HOLD_NOW)
    assert state.lte[LTE_MAC].usage_bytes == 12 * GB + 1  # type: ignore[index]


def test_lte_counter_reset_is_taken() -> None:
    """A large drop is the console's reset, also before the new month in its zone."""
    _, held = hold_lte_counters(_counted(12 * GB), {}, HOLD_NOW)
    state, held = hold_lte_counters(_counted(2_000_000), held, HOLD_NOW)
    assert state.lte[LTE_MAC].usage_bytes == 2_000_000  # type: ignore[index]
    # In a new month a small step back is taken too: the console counts afresh
    _, held = hold_lte_counters(_counted(50_000), {}, HOLD_NOW)
    state, held = hold_lte_counters(_counted(40_000), held, HOLD_NOW + timedelta(days=14))
    assert state.lte[LTE_MAC].usage_bytes == 40_000  # type: ignore[index]
    assert held[LTE_MAC].month == date(2026, 11, 1)


def test_lte_counter_unknown_keeps_the_held_value() -> None:
    """An unknown counter stays unknown, and the next reading is held against the last."""
    _, held = hold_lte_counters(_counted(12 * GB), {}, HOLD_NOW)
    raw = lte_device()
    del raw["rx_bytes"]
    unknown = parse_state(gateway(), wan_configs(), [raw])
    state, held = hold_lte_counters(unknown, held, HOLD_NOW)
    assert state.lte[LTE_MAC].usage_bytes is None  # type: ignore[index]
    state, held = hold_lte_counters(_counted(12 * GB - 4_000), held, HOLD_NOW)
    assert state.lte[LTE_MAC].usage_bytes == 12 * GB  # type: ignore[index]
    # Without any LTE device nothing changes
    bare = parse_state(gateway(), wan_configs())
    assert hold_lte_counters(bare, held, HOLD_NOW) == (bare, held)


def test_lte_period_counter_is_held_within_its_period() -> None:
    """With a billing day the period's bytes do not step back either, until a new period."""
    start = datetime(2026, 10, 15, tzinfo=UTC)
    _, held = hold_lte_counters(_counted(GB, 300_000_000, start), {}, HOLD_NOW)
    state, held = hold_lte_counters(_counted(GB, 299_990_000, start), held, HOLD_NOW)
    assert state.lte[LTE_MAC].period_bytes == 300_000_000  # type: ignore[index]
    # Unknown while the reports are of an earlier day: the period's value is kept for later
    state, held = hold_lte_counters(_counted(GB, None, start), held, HOLD_NOW)
    assert state.lte[LTE_MAC].period_bytes is None  # type: ignore[index]
    assert held[LTE_MAC].period_bytes == 300_000_000
    # A new period starts from what the console reports
    later = datetime(2026, 11, 15, tzinfo=UTC)
    state, held = hold_lte_counters(_counted(GB, 299_990_000, later), held, HOLD_NOW)
    assert state.lte[LTE_MAC].period_bytes == 299_990_000  # type: ignore[index]
