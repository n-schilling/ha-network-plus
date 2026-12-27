"""Tests for the config flow."""

from __future__ import annotations

from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData

from custom_components.network_plus.api import (
    NetworkAuthError,
    NetworkCertificateError,
    NetworkError,
    NetworkNotFoundError,
    NetworkPermissionError,
    NetworkWriteUnknownError,
)
from custom_components.network_plus.config_flow import CONF_ALARM_ACCESS
from custom_components.network_plus.const import (
    CONF_ADMIN_PASSWORD,
    CONF_ADMIN_USERNAME,
    CONF_CERT_FINGERPRINT,
    CONF_ENFORCED_AT,
    CONF_ENFORCED_WAN_TYPE,
    CONF_PIN_CERTIFICATE,
    CONF_PROTECT_API_KEY,
    CONF_PROTECT_KEY_ADMIN,
    CONF_USE_ADMIN,
    DOMAIN,
)

from .conftest import ENTRY_DATA, FINGERPRINT, HOST, MAC, FakeConsole, gateway


async def _start(hass: HomeAssistant, data: dict) -> dict:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.flow.async_configure(result["flow_id"], data)


async def test_user_creates_entry(hass: HomeAssistant, console: FakeConsole) -> None:
    """A reachable console is added under the gateway's name, keyed by its MAC."""
    result = await _start(hass, {**ENTRY_DATA, CONF_HOST: f" {HOST} "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Gateway"
    assert result["data"] == {**ENTRY_DATA, CONF_USE_ADMIN: False}
    assert result["result"].unique_id == MAC
    assert console.created_with[0] == (HOST, "homeassistant", "secret")
    # The flow's sessions are given back; the entry's own session was created after them
    assert console.detached == 2
    # Without asking for it nothing is pinned: the certificate check decides
    assert set(console.pinned) == {None}


async def test_verify_ssl_defaults_to_on(hass: HomeAssistant, console: FakeConsole) -> None:
    """Without the checkbox the certificate is checked."""
    data = {k: v for k, v in ENTRY_DATA.items() if k != CONF_VERIFY_SSL}
    result = await _start(hass, data)
    assert result["data"][CONF_VERIFY_SSL] is True
    assert CONF_CERT_FINGERPRINT not in result["data"]


async def test_untrusted_certificate_without_pin(hass: HomeAssistant, console: FakeConsole) -> None:
    """A certificate the check does not trust is its own error, with the way out in its text."""
    console.error = NetworkCertificateError("not trusted")
    result = await _start(hass, ENTRY_DATA)
    assert result["errors"] == {"base": "certificate_not_trusted"}


async def test_certificate_is_pinned_once_confirmed(
    hass: HomeAssistant, console: FakeConsole
) -> None:
    """Asked for, the certificate is pinned only after its fingerprint was entered."""
    console.presented = FINGERPRINT
    result = await _start(hass, {**ENTRY_DATA, CONF_PIN_CERTIFICATE: True})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "certificate"
    placeholders = result["description_placeholders"]
    assert placeholders["host"] == HOST
    assert placeholders["fingerprint"] == ":".join(["AB"] * 32)
    # Nothing logged in yet: the credentials go out only once the certificate is settled
    assert console.created_with == [(HOST, "homeassistant", "secret")]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CERT_FINGERPRINT: "cd" * 32}
    )
    assert result["errors"] == {"base": "fingerprint_mismatch"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CERT_FINGERPRINT: " " + ":".join(["AB"] * 32) + " "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        **ENTRY_DATA,
        CONF_CERT_FINGERPRINT: FINGERPRINT,
        CONF_USE_ADMIN: False,
    }
    assert console.pinned[1] == FINGERPRINT


async def test_login_error_after_the_certificate_returns_to_the_form(
    hass: HomeAssistant, console: FakeConsole
) -> None:
    """A wrong password after the certificate shows the first form; the certificate stays confirmed."""
    result = await _start(hass, {**ENTRY_DATA, CONF_PIN_CERTIFICATE: True})
    console.error = NetworkAuthError("no")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CERT_FINGERPRINT: FINGERPRINT}
    )
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "invalid_auth"}
    console.error = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ENTRY_DATA, CONF_PIN_CERTIFICATE: True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_CERT_FINGERPRINT] == FINGERPRINT


async def test_certificate_unreadable(hass: HomeAssistant, console: FakeConsole) -> None:
    """A console that cannot be reached for its certificate cannot be pinned."""
    console.certificate_error = NetworkError("down")
    result = await _start(hass, {**ENTRY_DATA, CONF_PIN_CERTIFICATE: True})
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (NetworkError("down"), "cannot_connect"),
        (NetworkAuthError("no"), "invalid_auth"),
    ],
)
async def test_user_errors(
    hass: HomeAssistant, console: FakeConsole, error: Exception, reason: str
) -> None:
    """Errors keep the form open; the password is not suggested again."""
    console.error = error
    result = await _start(hass, ENTRY_DATA)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": reason}
    console.error = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert console.detached == 3


async def test_user_no_gateway(hass: HomeAssistant, console: FakeConsole) -> None:
    """A console without gateway cannot be added."""
    console.devices = [{"type": "usw", "mac": "02:00:00:00:00:02"}]
    result = await _start(hass, ENTRY_DATA)
    assert result["errors"] == {"base": "no_gateway"}
    raw = gateway()
    del raw["mac"]
    console.devices = [raw]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["errors"] == {"base": "no_gateway"}


async def test_user_already_configured(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry
) -> None:
    """A gateway can be added once."""
    config_entry.add_to_hass(hass)
    result = await _start(hass, ENTRY_DATA)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure(
    hass: HomeAssistant, setup_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The address and user change; the gateway must stay the same."""
    result = await setup_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    console.error = NetworkError("down")
    new = {**ENTRY_DATA, CONF_HOST: "192.0.2.2", CONF_USERNAME: "other"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], new)
    assert result["errors"] == {"base": "cannot_connect"}
    console.error = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], new)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert setup_entry.data[CONF_HOST] == "192.0.2.2"
    assert setup_entry.data[CONF_USERNAME] == "other"
    # The flow reloads the entry in the background; let it finish before teardown
    await hass.async_block_till_done()


async def test_reconfigure_wrong_gateway(
    hass: HomeAssistant, setup_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Another console's gateway is refused."""
    result = await setup_entry.start_reconfigure_flow(hass)
    console.set_gateway(gateway(mac="02:00:00:00:00:99"))
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_gateway"


async def test_reauth(
    hass: HomeAssistant, setup_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """A new password is checked and stored."""
    result = await setup_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    placeholders = result["description_placeholders"]
    assert (placeholders["host"], placeholders["username"]) == (HOST, "homeassistant")
    console.error = NetworkAuthError("no")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    console.error = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert setup_entry.data[CONF_PASSWORD] == "new"
    assert console.created_with[-1][2] == "new"
    # The flow reloads the entry in the background; let it finish before teardown
    await hass.async_block_till_done()


async def test_reauth_for_a_changed_certificate(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry
) -> None:
    """A changed certificate is asked for first; the stored password logs in after it."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, data={**config_entry.data, CONF_CERT_FINGERPRINT: "cd" * 32}
    )
    console.presented = FINGERPRINT
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "certificate"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CERT_FINGERPRINT: FINGERPRINT}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_CERT_FINGERPRINT] == FINGERPRINT
    assert config_entry.data[CONF_PASSWORD] == ENTRY_DATA[CONF_PASSWORD]
    # The flow reloads the entry in the background; let it finish before teardown
    await hass.async_block_till_done()


async def test_reauth_certificate_then_password(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry
) -> None:
    """If the stored password fails after the certificate, the password is asked for."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, data={**config_entry.data, CONF_CERT_FINGERPRINT: "cd" * 32}
    )
    console.presented = FINGERPRINT
    console.error = NetworkAuthError("no")
    result = await config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CERT_FINGERPRINT: FINGERPRINT}
    )
    assert result["step_id"] == "reauth_confirm"
    assert result["errors"] == {"base": "invalid_auth"}
    console.error = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new"}
    )
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_PASSWORD] == "new"
    assert config_entry.data[CONF_CERT_FINGERPRINT] == FINGERPRINT
    # The flow reloads the entry in the background; let it finish before teardown
    await hass.async_block_till_done()


async def test_reauth_when_the_certificate_cannot_be_read(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry
) -> None:
    """Without a readable certificate the password form comes, and tells the console is away."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, data={**config_entry.data, CONF_CERT_FINGERPRINT: FINGERPRINT}
    )
    console.certificate_error = NetworkError("down")
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new"}
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_reconfigure_keeps_a_confirmed_certificate(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry
) -> None:
    """The pinned certificate of the same host is not asked for again; a new host asks."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, data={**config_entry.data, CONF_CERT_FINGERPRINT: FINGERPRINT}
    )
    console.presented = FINGERPRINT
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ENTRY_DATA, CONF_USERNAME: "other", CONF_PIN_CERTIFICATE: True}
    )
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_CERT_FINGERPRINT] == FINGERPRINT
    await hass.async_block_till_done()
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ENTRY_DATA, CONF_HOST: "192.0.2.2", CONF_PIN_CERTIFICATE: True}
    )
    assert result["step_id"] == "certificate"
    await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CERT_FINGERPRINT: FINGERPRINT}
    )
    await hass.async_block_till_done()
    # Pinning withdrawn: the fingerprint goes, the certificate check decides again
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["reason"] == "reconfigure_successful"
    assert CONF_CERT_FINGERPRINT not in config_entry.data
    # The flow reloads the entry in the background; let it finish before teardown
    await hass.async_block_till_done()


async def test_reconfigure_keeps_admin_while_the_backup_is_enforced(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Withdrawing the admin features is refused while the preferred uplink is off."""
    hass.config_entries.async_update_entry(
        setup_admin_entry,
        data={
            **setup_admin_entry.data,
            CONF_ENFORCED_WAN_TYPE: "dhcp",
            CONF_ENFORCED_AT: "2026-01-01T00:00:00+00:00",
        },
    )
    result = await setup_admin_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ENTRY_DATA, CONF_USE_ADMIN: False}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "backup_enforced"}
    assert setup_admin_entry.data[CONF_USE_ADMIN] is True
    # The flow reloads the entry in the background; let it finish before teardown
    await hass.async_block_till_done()


async def test_admin_opt_in(hass: HomeAssistant, console: FakeConsole) -> None:
    """With the opt-in a second dialog asks for admin credentials and checks their rights."""
    result = await _start(hass, {**ENTRY_DATA, CONF_USE_ADMIN: True})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "admin"
    admin = {CONF_ADMIN_USERNAME: "netadmin", CONF_ADMIN_PASSWORD: "admin-secret"}
    # Wrong admin password, then a user without the admin role, then the console away
    console.error = NetworkAuthError("no")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], admin)
    assert result["errors"] == {"base": "admin_invalid_auth"}
    console.error = None
    console.permissions = {"network.management": ["readonly"]}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], admin)
    assert result["errors"] == {"base": "not_admin"}
    console.permissions = {"network.management": ["admin"]}
    console.error = NetworkError("down")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], admin)
    assert result["errors"] == {"base": "cannot_connect"}
    console.error = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], admin)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {**ENTRY_DATA, CONF_USE_ADMIN: True, **admin}
    assert console.created_with[-1] == (HOST, "netadmin", "admin-secret")
    assert console.detached == 6  # every check gave its session back


ADMIN = {CONF_ADMIN_USERNAME: "netadmin", CONF_ADMIN_PASSWORD: "admin-secret"}


async def _answer(hass: HomeAssistant, result: dict, access: str, **data: str) -> dict:
    assert result["step_id"] == "alarm"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ALARM_ACCESS: access, **data}
    )


async def test_own_api_key(hass: HomeAssistant, console: FakeConsole) -> None:
    """A key of one's own is tried once before it is stored; none is created."""
    console.add_protect()
    result = await _start(hass, ENTRY_DATA)
    result = await _answer(hass, result, "own")
    assert result["errors"] == {CONF_PROTECT_API_KEY: "api_key_missing"}
    for error, shown in (
        (NetworkAuthError("401"), "invalid_api_key"),
        (NetworkNotFoundError("404"), "invalid_api_key"),
        (NetworkError("down"), "cannot_connect"),
    ):
        console.arm_profiles_error = error
        result = await _answer(hass, result, "own", protect_api_key="key-1")
        assert result["errors"] == {"base": shown}
        assert "key-1" not in str(result["data_schema"])
    console.arm_profiles_error = None
    result = await _answer(hass, result, "own", protect_api_key=" key-1 ")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        **ENTRY_DATA,
        CONF_USE_ADMIN: False,
        CONF_PROTECT_API_KEY: "key-1",
    }
    assert console.keys_created == []
    await hass.async_block_till_done()


async def test_without_api_key(hass: HomeAssistant, console: FakeConsole) -> None:
    """Going on without a key is always possible, and nothing is preselected."""
    console.add_protect()
    result = await _start(hass, ENTRY_DATA)
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(result["flow_id"], {})
    result = await _answer(hass, result, "none")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_PROTECT_API_KEY not in result["data"]
    await hass.async_block_till_done()
    assert console.keys_created == []


@pytest.mark.parametrize("admin", [False, True])
async def test_created_api_key(hass: HomeAssistant, console: FakeConsole, admin: bool) -> None:
    """Only when chosen, one key is created, as the read-only user the form names."""
    console.add_protect()
    result = await _start(hass, {**ENTRY_DATA, CONF_USE_ADMIN: admin})
    if admin:
        result = await hass.config_entries.flow.async_configure(result["flow_id"], ADMIN)
    assert result["description_placeholders"]["username"] == "homeassistant"
    with pytest.raises(InvalidData):
        await _answer(hass, result, "create_admin")
    assert console.keys_created == []
    result = await _answer(hass, result, "create")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PROTECT_API_KEY] == "created-key"
    assert CONF_PROTECT_KEY_ADMIN not in result["data"]
    await hass.async_block_till_done()
    name = f"Network Plus ({hass.config.location_name})"
    assert console.keys_created == [("homeassistant", name)]


async def test_api_key_of_the_admin_user(hass: HomeAssistant, console: FakeConsole) -> None:
    """Offered once the read-only user was refused; the key goes with the admin features."""
    console.add_protect()
    console.create_key_error = NetworkPermissionError("403")
    result = await _start(hass, {**ENTRY_DATA, CONF_USE_ADMIN: True})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ADMIN)
    result = await _answer(hass, result, "create")
    assert result["errors"] == {"base": "api_key_not_created"}
    console.create_key_error = None
    result = await _answer(hass, result, "create_admin")
    entry = result["result"]
    await hass.async_block_till_done()
    assert [user for user, _ in console.keys_created] == ["netadmin"]
    for use_admin in (True, False):
        assert entry.data[CONF_PROTECT_KEY_ADMIN] is True
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**ENTRY_DATA, CONF_USE_ADMIN: use_admin}
        )
        if use_admin:
            result = await hass.config_entries.flow.async_configure(result["flow_id"], ADMIN)
            await _answer(hass, result, "keep")
        else:
            with pytest.raises(InvalidData):
                await _answer(hass, result, "keep")
            await _answer(hass, result, "none")
        await hass.async_block_till_done()
    assert CONF_PROTECT_API_KEY not in entry.data
    assert CONF_PROTECT_KEY_ADMIN not in entry.data
    assert len(console.keys_created) == 1


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        (NetworkAuthError("401"), "api_key_not_created"),
        (NetworkPermissionError("403"), "api_key_not_created"),
        (NetworkWriteUnknownError("timeout"), "api_key_unknown"),
    ],
)
async def test_api_key_not_created(
    hass: HomeAssistant, console: FakeConsole, error: NetworkError, shown: str
) -> None:
    """The form comes back, and another way can be chosen."""
    console.add_protect()
    console.create_key_error = error
    result = await _answer(hass, await _start(hass, ENTRY_DATA), "create")
    assert result["errors"] == {"base": shown}
    result = await _answer(hass, result, "none")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_created_api_key_is_created_once(hass: HomeAssistant, console: FakeConsole) -> None:
    """A key Protect rejects is not followed by another; one that could not be tried is kept."""
    console.add_protect()
    console.arm_profiles_error = NetworkNotFoundError("404")
    result = await _start(hass, ENTRY_DATA)
    for _ in range(2):
        result = await _answer(hass, result, "create")
        assert result["errors"] == {"base": "created_key_rejected"}
    console.arm_profiles_error = NetworkError("down")
    result = await _answer(hass, result, "create")
    assert result["data"][CONF_PROTECT_API_KEY] == "created-key"
    assert len(console.keys_created) == 1
    await hass.async_block_till_done()


async def test_reconfigure_api_key(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """The stored key is kept, replaced or dropped as chosen, also without the admin features."""
    entry = setup_admin_entry
    console.add_protect()
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_PROTECT_API_KEY: "key-1"}
    )
    for access, given, kept in (
        ("keep", {}, "key-1"),
        ("own", {CONF_PROTECT_API_KEY: "key-2"}, "key-2"),
        ("none", {}, None),
    ):
        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**ENTRY_DATA, CONF_USE_ADMIN: False}
        )
        await _answer(hass, result, access, **given)
        await hass.async_block_till_done()
        assert entry.data.get(CONF_PROTECT_API_KEY) == kept
    assert console.keys_created == []


async def test_reconfigure_while_protect_is_down(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Nothing is asked then, and the stored key stays."""
    entry = setup_admin_entry
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_PROTECT_API_KEY: "key-1"}
    )
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ENTRY_DATA, CONF_USE_ADMIN: False}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data[CONF_PROTECT_API_KEY] == "key-1"


@pytest.mark.parametrize(
    "changed",
    [{CONF_HOST: "192.0.2.2"}, {CONF_VERIFY_SSL: False}, {CONF_PIN_CERTIFICATE: True}],
)
async def test_stored_api_key_goes_nowhere_else(
    hass: HomeAssistant,
    setup_admin_entry: MockConfigEntry,
    console: FakeConsole,
    changed: dict[str, Any],
) -> None:
    """At another address, or checked in another way, the console does not get the stored key."""
    entry = setup_admin_entry
    console.add_protect()
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_VERIFY_SSL: True, CONF_PROTECT_API_KEY: "key-1"}
    )
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ENTRY_DATA, CONF_VERIFY_SSL: True, CONF_USE_ADMIN: True, **changed}
    )
    if result["step_id"] == "certificate":
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CERT_FINGERPRINT: FINGERPRINT}
        )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ADMIN)
    with pytest.raises(InvalidData):
        await _answer(hass, result, "keep")
    await _answer(hass, result, "none")
    await hass.async_block_till_done()
    assert console.arm_profile_keys == []
    assert CONF_PROTECT_API_KEY not in entry.data


async def test_no_opt_in_stores_no_admin_keys(hass: HomeAssistant, console: FakeConsole) -> None:
    """Without the opt-in the entry carries no admin credentials."""
    result = await _start(hass, ENTRY_DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_USE_ADMIN] is False
    assert CONF_ADMIN_USERNAME not in result["data"]


async def test_reconfigure_toggles_admin(
    hass: HomeAssistant, setup_admin_entry: MockConfigEntry, console: FakeConsole
) -> None:
    """Reconfigure can drop the admin credentials, and add them again."""
    result = await setup_admin_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ENTRY_DATA, CONF_USE_ADMIN: False}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert setup_admin_entry.data[CONF_USE_ADMIN] is False
    assert CONF_ADMIN_USERNAME not in setup_admin_entry.data
    assert hass.states.get("switch.gateway_enforce_backup_uplink") is None

    result = await setup_admin_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ENTRY_DATA, CONF_USE_ADMIN: True}
    )
    assert result["step_id"] == "admin"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADMIN_USERNAME: "netadmin", CONF_ADMIN_PASSWORD: "admin-secret"}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert setup_admin_entry.data[CONF_ADMIN_USERNAME] == "netadmin"
    assert hass.states.get("switch.gateway_enforce_backup_uplink") is not None
