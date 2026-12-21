"""Tests for the discovery of a console over SSDP."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.ssdp import (
    ATTR_UPNP_FRIENDLY_NAME,
    ATTR_UPNP_MANUFACTURER,
    ATTR_UPNP_MODEL_DESCRIPTION,
    ATTR_UPNP_SERIAL,
    SsdpServiceInfo,
)

from custom_components.network_plus.api import (
    NetworkAuthError,
    NetworkCertificateError,
    NetworkError,
)
from custom_components.network_plus.const import CONF_CERT_FINGERPRINT, CONF_USE_ADMIN, DOMAIN

from .conftest import ENTRY_DATA, FINGERPRINT, HOST, MAC, FakeConsole, gateway

NEW_HOST = "192.0.2.9"
MANIFEST = Path(__file__).parents[1] / "custom_components" / DOMAIN / "manifest.json"


def _ssdp(
    host: str | None = HOST,
    serial: str | None = MAC.replace(":", "").upper(),
    name: str | None = "Dream Machine",
) -> SsdpServiceInfo:
    upnp = {
        ATTR_UPNP_MANUFACTURER: "Ubiquiti Networks",
        ATTR_UPNP_MODEL_DESCRIPTION: "UniFi Dream Machine SE",
    }
    if serial is not None:
        upnp[ATTR_UPNP_SERIAL] = serial
    if name is not None:
        upnp[ATTR_UPNP_FRIENDLY_NAME] = name
    return SsdpServiceInfo(
        ssdp_usn="uuid:console",
        ssdp_st="upnp:rootdevice",
        ssdp_location=f"http://{host}:10001/rootDesc.xml" if host else None,
        upnp=upnp,
    )


async def _discover(hass: HomeAssistant, info: SsdpServiceInfo) -> dict:
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_SSDP}, data=info
    )


def test_manifest_matches_the_dream_machines() -> None:
    """Home Assistant hands over the gateways UniFi OS announces, not every Ubiquiti device."""
    matchers = json.loads(MANIFEST.read_text(encoding="utf-8"))["ssdp"]
    assert all(m["manufacturer"] == "Ubiquiti Networks" for m in matchers)
    assert {m["modelDescription"] for m in matchers} == {
        "UniFi Dream Machine",
        "UniFi Dream Machine Pro",
        "UniFi Dream Machine SE",
        "UniFi Dream Machine Pro Max",
    }


async def test_discovered_console_is_added(hass: HomeAssistant, console: FakeConsole) -> None:
    """The form comes with the announced address; the entry is keyed by the MAC as before."""
    result = await _discover(hass, _ssdp())
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    schema = result["data_schema"].schema
    suggested = {str(k): k.description.get("suggested_value") for k in schema if k.description}
    assert suggested[CONF_HOST] == HOST
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["context"]["title_placeholders"] == {"name": "Dream Machine", "host": HOST}
    assert flow["context"]["unique_id"] == MAC

    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {**ENTRY_DATA, CONF_USE_ADMIN: False}
    assert result["result"].unique_id == MAC


async def test_discovered_console_without_name(hass: HomeAssistant, console: FakeConsole) -> None:
    """Without a friendly name the model names the console."""
    await _discover(hass, _ssdp(name=None))
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["context"]["title_placeholders"]["name"] == "UniFi Dream Machine SE"


async def test_discovered_console_already_set_up(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry
) -> None:
    """A console set up at the announced address is not offered again, nor contacted."""
    config_entry.add_to_hass(hass)
    result = await _discover(hass, _ssdp())
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert config_entry.data[CONF_HOST] == HOST
    assert console.created_with == []


async def test_changed_address_updates_the_entry(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry
) -> None:
    """A checked console at a new IP address updates the entry instead of a second offer."""
    config_entry.add_to_hass(hass)
    result = await _discover(hass, _ssdp(host=NEW_HOST))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert config_entry.data == {**ENTRY_DATA, CONF_HOST: NEW_HOST}
    # Checked at the new address, with the certificate check of the entry
    assert console.created_with == [
        (NEW_HOST, ENTRY_DATA[CONF_USERNAME], ENTRY_DATA[CONF_PASSWORD])
    ]
    assert console.pinned == [None]


async def test_changed_address_with_a_pinned_certificate(
    hass: HomeAssistant, console: FakeConsole
) -> None:
    """A pinned certificate is the check: only that certificate is taken at the new address."""
    data = {**ENTRY_DATA, CONF_VERIFY_SSL: False, CONF_CERT_FINGERPRINT: FINGERPRINT}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC, data=data)
    entry.add_to_hass(hass)
    await _discover(hass, _ssdp(host=NEW_HOST))
    assert entry.data == {**data, CONF_HOST: NEW_HOST}
    assert console.pinned == [FINGERPRINT]


async def test_no_address_change_without_a_certificate_check(
    hass: HomeAssistant, console: FakeConsole
) -> None:
    """Without a certificate check the passwords never go to an announced address."""
    data = {**ENTRY_DATA, CONF_VERIFY_SSL: False}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC, data=data)
    entry.add_to_hass(hass)
    result = await _discover(hass, _ssdp(host=NEW_HOST))
    assert result["reason"] == "already_configured"
    assert entry.data == data
    assert console.created_with == []


@pytest.mark.parametrize(
    "error",
    [
        NetworkError("down"),
        NetworkAuthError("no"),
        NetworkCertificateError("not trusted"),
    ],
)
async def test_no_address_change_when_the_check_fails(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry, error: Exception
) -> None:
    """Another device at the announced address (unreachable, other login, other certificate)."""
    config_entry.add_to_hass(hass)
    console.error = error
    result = await _discover(hass, _ssdp(host=NEW_HOST))
    assert result["reason"] == "already_configured"
    assert config_entry.data[CONF_HOST] == HOST


@pytest.mark.parametrize("devices", [[], [gateway(mac="02:00:00:00:00:01")]])
async def test_no_address_change_for_another_gateway(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry, devices: list
) -> None:
    """A console at the announced address without the entry's gateway changes nothing."""
    config_entry.add_to_hass(hass)
    console.devices = devices
    await _discover(hass, _ssdp(host=NEW_HOST))
    assert config_entry.data[CONF_HOST] == HOST


async def test_host_name_is_kept(hass: HomeAssistant, console: FakeConsole) -> None:
    """A host name stays: the certificate is for it."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=MAC,
        data={**ENTRY_DATA, CONF_HOST: "console.example.org"},
    )
    entry.add_to_hass(hass)
    result = await _discover(hass, _ssdp(host=NEW_HOST))
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "console.example.org"
    assert console.created_with == []


async def test_ignored_console_stays_ignored(hass: HomeAssistant) -> None:
    """A console the user ignored is not offered again."""
    MockConfigEntry(
        domain=DOMAIN, unique_id=MAC, source=config_entries.SOURCE_IGNORE, data={}
    ).add_to_hass(hass)
    result = await _discover(hass, _ssdp(host=NEW_HOST))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_incomplete_announcement(hass: HomeAssistant) -> None:
    """Without address or serial number nothing can be offered."""
    for info in (_ssdp(host=None), _ssdp(serial=None)):
        result = await _discover(hass, info)
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "incomplete_discovery"


async def test_discovered_form_shows_errors(hass: HomeAssistant, console: FakeConsole) -> None:
    """Credentials that fail keep the discovered flow at the form, which can be abandoned."""
    result = await _discover(hass, _ssdp())
    console.devices = []
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_gateway"}
    hass.config_entries.flow.async_abort(result["flow_id"])
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)
