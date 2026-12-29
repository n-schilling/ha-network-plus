"""Config flow for Network Plus."""

from __future__ import annotations

from collections.abc import Mapping
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlparse

import probatio

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, CONF_VERIFY_SSL
from homeassistant.core import callback
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.ssdp import (
    ATTR_UPNP_FRIENDLY_NAME,
    ATTR_UPNP_MODEL_DESCRIPTION,
    ATTR_UPNP_SERIAL,
    SsdpServiceInfo,
)

from . import create_client
from .actions import CREATE_API_KEY, note_setup_action
from .api import (
    NetworkAuthError,
    NetworkCertificateError,
    NetworkClient,
    NetworkError,
    NetworkNotFoundError,
    NetworkPermissionError,
    format_fingerprint,
    normalize_fingerprint,
)
from .const import (
    CONF_ADMIN_PASSWORD,
    CONF_ADMIN_USERNAME,
    CONF_CERT_FINGERPRINT,
    CONF_ENFORCED_AT,
    CONF_PIN_CERTIFICATE,
    CONF_PROTECT_API_KEY,
    CONF_PROTECT_KEY_ADMIN,
    CONF_USE_ADMIN,
    DOMAIN,
)
from .model import Gateway, parse_state

PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
ADMIN_KEYS = (CONF_USE_ADMIN, CONF_ADMIN_USERNAME, CONF_ADMIN_PASSWORD)
# How the integration gets the API key of UniFi Protect; asked, never stored
CONF_ALARM_ACCESS = "alarm_access"
ACCESS_KEEP = "keep"
ACCESS_OWN = "own"
ACCESS_CREATE = "create"
ACCESS_CREATE_ADMIN = "create_admin"
ACCESS_NONE = "none"
# What a reconfigure settles anew; the rest of the entry's data stays
RECONFIGURED_KEYS = (
    *ADMIN_KEYS,
    CONF_CERT_FINGERPRINT,
    CONF_VERIFY_SSL,
    CONF_PROTECT_API_KEY,
    CONF_PROTECT_KEY_ADMIN,
)


def _is_ip_address(host: str) -> bool:
    try:
        ip_address(host)
    except ValueError:
        return False
    return True


class CannotConnect(Exception):
    """The console is not reachable."""


class InvalidAuth(Exception):
    """The console rejected the user name or password."""


class NoGateway(Exception):
    """The console answered, but has no gateway in its UniFi Network site."""


class NotAdmin(Exception):
    """The user may not change the Network configuration."""


class CertificateNotTrusted(Exception):
    """The certificate check failed: no trusted chain, or not the pinned certificate."""


def _connection_schema() -> probatio.Schema:
    return probatio.Schema(
        {
            probatio.Required(CONF_HOST): str,
            probatio.Required(CONF_USERNAME): str,
            probatio.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
            probatio.Optional(CONF_VERIFY_SSL, default=True): bool,
            probatio.Optional(CONF_PIN_CERTIFICATE, default=False): bool,
            probatio.Optional(CONF_USE_ADMIN, default=False): bool,
        }
    )


def _admin_schema() -> probatio.Schema:
    return probatio.Schema(
        {
            probatio.Required(CONF_ADMIN_USERNAME): str,
            probatio.Required(CONF_ADMIN_PASSWORD): PASSWORD_SELECTOR,
        }
    )


def _alarm_schema(stored: bool, admin: bool) -> probatio.Schema:
    """Return the choice of the API key; nothing is preselected but a stored one."""
    options = [ACCESS_OWN, ACCESS_CREATE, ACCESS_NONE]
    if admin:
        options.insert(2, ACCESS_CREATE_ADMIN)
    choice = probatio.Required(CONF_ALARM_ACCESS)
    if stored:
        options.insert(0, ACCESS_KEEP)
        choice = probatio.Required(CONF_ALARM_ACCESS, default=ACCESS_KEEP)
    return probatio.Schema(
        {
            choice: SelectSelector(
                SelectSelectorConfig(
                    options=options,
                    mode=SelectSelectorMode.LIST,
                    translation_key=CONF_ALARM_ACCESS,
                )
            ),
            probatio.Optional(CONF_PROTECT_API_KEY): PASSWORD_SELECTOR,
        }
    )


def _admin_login(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return ``data`` with the admin user in place of the read-only one."""
    return {
        **data,
        CONF_USERNAME: data[CONF_ADMIN_USERNAME],
        CONF_PASSWORD: data[CONF_ADMIN_PASSWORD],
    }


class NetworkPlusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a UniFi OS console.

    The certificate is checked against the system's trusted certificates by
    default. Pinning is optional, for a console with a certificate of its own:
    then the step "certificate" shows the fingerprint the console presents,
    and an administrator enters it, compared with the console.
    """

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        # The API key created in this flow by choice, so that another try creates no second one
        self._created_keys: dict[str, str] = {}

    _data: dict[str, Any]
    _reconfigure: bool = False
    # The step waiting for the certificate, with its data, and the fingerprint
    # the console presented
    _pending: tuple[str, dict[str, Any]]
    _presented: str = ""
    # A fingerprint confirmed in this flow, by host
    _confirmed: tuple[str, str] | None = None
    # The address a console announced itself at, filled into the form
    _discovered_host: str | None = None
    # Whether creating the API key as the admin user is offered: only once the
    # read-only one, whose key can do less, did not get a working key
    _offer_admin_key: bool = False

    async def _async_validate(self, data: dict[str, Any]) -> Gateway:
        """Log in and find the gateway."""
        client = create_client(self.hass, data)
        try:
            raw = await client.get_gateway()
        except NetworkAuthError as err:
            raise InvalidAuth from err
        except NetworkCertificateError as err:
            raise CertificateNotTrusted from err
        except NetworkError as err:
            raise CannotConnect from err
        finally:
            # The session served one check; the entry gets its own
            client.detach()
        if raw is None or not raw.get("mac"):
            raise NoGateway
        return parse_state(raw, []).gateway

    async def _async_try(self, data: dict[str, Any], errors: dict[str, str]) -> Gateway | None:
        try:
            return await self._async_validate(data)
        except CannotConnect:
            errors["base"] = "cannot_connect"
        except InvalidAuth:
            errors["base"] = "invalid_auth"
        except NoGateway:
            errors["base"] = "no_gateway"
        except CertificateNotTrusted:
            errors["base"] = "certificate_not_trusted"
        return None

    def _known_fingerprint(self, host: str) -> str | None:
        """Return the fingerprint confirmed for ``host`` before: in this flow or in the entry."""
        if self._confirmed is not None and self._confirmed[0] == host:
            return self._confirmed[1]
        if self.source in (SOURCE_RECONFIGURE, SOURCE_REAUTH):
            entry = (
                self._get_reconfigure_entry()
                if self.source == SOURCE_RECONFIGURE
                else self._get_reauth_entry()
            )
            if entry.data.get(CONF_HOST) == host and entry.data.get(CONF_CERT_FINGERPRINT):
                return str(entry.data[CONF_CERT_FINGERPRINT])
        return None

    async def _async_connect(
        self, step: str, data: dict[str, Any]
    ) -> tuple[ConfigFlowResult | None, dict[str, str]]:
        """Settle the certificate, log in and go on; return the errors for the form of ``step``.

        With pinning asked for, a fingerprint not confirmed for this host
        before leads to the step that asks for it.
        """
        pin = bool(data.get(CONF_PIN_CERTIFICATE))
        data = {
            k: v for k, v in data.items() if k not in (CONF_CERT_FINGERPRINT, CONF_PIN_CERTIFICATE)
        }
        if not pin:
            return await self._async_login(step, data)
        client = create_client(self.hass, data)
        try:
            presented = await client.get_fingerprint()
        except NetworkError:
            return None, {"base": "cannot_connect"}
        finally:
            client.detach()
        if presented != self._known_fingerprint(str(data[CONF_HOST])):
            self._pending = (step, data)
            self._presented = presented
            return await self.async_step_certificate(), {}
        data[CONF_CERT_FINGERPRINT] = presented
        return await self._async_login(step, data)

    async def _async_login(
        self, step: str, data: dict[str, Any]
    ) -> tuple[ConfigFlowResult | None, dict[str, str]]:
        """Log in with ``data``, certificate settled, and go on with ``step``."""
        errors: dict[str, str] = {}
        if not (gateway := await self._async_try(data, errors)):
            return None, errors
        await self.async_set_unique_id(gateway.mac)
        if step == "user":
            self._abort_if_unique_id_configured()
            self._data = {**data, "title": gateway.name}
        else:
            self._abort_if_unique_id_mismatch(reason="wrong_gateway")
        if step in ("reauth", "reauth_confirm"):
            entry = self._get_reauth_entry()
            kept = {k: v for k, v in entry.data.items() if k != CONF_CERT_FINGERPRINT}
            return self.async_update_reload_and_abort(entry, data={**kept, **data}), {}
        if step == "reconfigure":
            entry = self._get_reconfigure_entry()
            # What the entry remembers while the backup is enforced stays
            kept = {
                k: v for k, v in entry.data.items() if k not in data and k not in RECONFIGURED_KEYS
            }
            self._data = {**kept, **data, "title": entry.title}
        if data.get(CONF_USE_ADMIN):
            return await self.async_step_admin(), {}
        return await self._async_ask_alarm(), {}

    async def async_step_certificate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the fingerprint of the console's certificate, to compare and pin it."""
        step, data = self._pending
        errors: dict[str, str] = {}
        if user_input is not None:
            entered = normalize_fingerprint(str(user_input[CONF_CERT_FINGERPRINT]))
            if entered != self._presented:
                errors["base"] = "fingerprint_mismatch"
            else:
                self._confirmed = (str(data[CONF_HOST]), entered)
                result, failed = await self._async_login(
                    step, {**data, CONF_CERT_FINGERPRINT: entered}
                )
                return result or self._async_show_step(step, failed, data)
        return self.async_show_form(
            step_id="certificate",
            data_schema=probatio.Schema({probatio.Required(CONF_CERT_FINGERPRINT): str}),
            description_placeholders={
                "host": str(data[CONF_HOST]),
                "fingerprint": format_fingerprint(self._presented),
            },
            errors=errors,
        )

    def _async_show_step(
        self, step: str, errors: dict[str, str], values: dict[str, Any]
    ) -> ConfigFlowResult:
        """Show the form of ``step`` again, with ``errors``; passwords are never filled in."""
        if step in ("reauth", "reauth_confirm"):
            entry = self._get_reauth_entry()
            return self.async_show_form(
                step_id="reauth_confirm",
                data_schema=probatio.Schema({probatio.Required(CONF_PASSWORD): PASSWORD_SELECTOR}),
                description_placeholders={
                    "host": entry.data[CONF_HOST],
                    "username": entry.data[CONF_USERNAME],
                },
                errors=errors,
            )
        suggested = {
            k: v
            for k, v in values.items()
            if k
            in (CONF_HOST, CONF_USERNAME, CONF_VERIFY_SSL, CONF_PIN_CERTIFICATE, CONF_USE_ADMIN)
        }
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(_connection_schema(), suggested),
            errors=errors,
        )

    async def _async_validate_admin(self, data: dict[str, Any]) -> None:
        """Log in with the admin credentials and check that they may write."""
        client: NetworkClient = create_client(self.hass, _admin_login(data))
        try:
            allowed = await client.can_manage_network()
        except NetworkAuthError as err:
            raise InvalidAuth from err
        except NetworkError as err:
            raise CannotConnect from err
        finally:
            client.detach()
        if not allowed:
            raise NotAdmin

    async def async_step_ssdp(self, discovery_info: SsdpServiceInfo) -> ConfigFlowResult:
        """A console announced itself in the network: offer it, with its address filled in.

        A Dream Machine announces its MAC as serial number, the unique ID of
        its entry. Anyone in the network can announce that MAC, so an entry
        set up at an IP address takes a new announced address only if it
        checks the certificate (trusted chain or pinned) and the console at
        the new address, checked that way, has the same gateway; the
        passwords never go to an address that was not checked. A host name
        stays, it is the one the certificate is for.
        """
        host = urlparse(discovery_info.ssdp_location or "").hostname
        serial = discovery_info.upnp.get(ATTR_UPNP_SERIAL)
        if not host or not serial:
            return self.async_abort(reason="incomplete_discovery")
        mac = format_mac(str(serial))
        await self.async_set_unique_id(mac)
        entry = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, mac)
        updates = None
        if entry is not None and await self._async_moved_to(entry.data, host, mac):
            updates = {CONF_HOST: host}
        self._abort_if_unique_id_configured(updates=updates)
        self._discovered_host = host
        self.context["title_placeholders"] = {
            "name": str(
                discovery_info.upnp.get(ATTR_UPNP_FRIENDLY_NAME)
                or discovery_info.upnp.get(ATTR_UPNP_MODEL_DESCRIPTION)
                or "UniFi OS"
            ),
            "host": host,
        }
        self.context["configuration_url"] = f"https://{host}"
        return await self.async_step_user()

    async def _async_moved_to(self, data: Mapping[str, Any], host: str, mac: str) -> bool:
        """Whether the console of an entry with ``data`` answers at ``host`` now, checked."""
        current = str(data.get(CONF_HOST, ""))
        if current == host or not _is_ip_address(current):
            return False
        if not data.get(CONF_CERT_FINGERPRINT) and not data.get(CONF_VERIFY_SSL, True):
            # Without a certificate check any device could take the passwords
            return False
        try:
            gateway = await self._async_validate({**data, CONF_HOST: host})
        except CannotConnect, InvalidAuth, NoGateway, CertificateNotTrusted:
            return False
        return gateway.mac == mac

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the console's address and a local user; admin features are an opt-in."""
        if user_input is None:
            suggested = {CONF_HOST: self._discovered_host} if self._discovered_host else {}
            return self._async_show_step("user", {}, suggested)
        data = {**user_input, CONF_HOST: user_input[CONF_HOST].strip()}
        result, errors = await self._async_connect("user", data)
        return result or self._async_show_step("user", errors, data)

    async def async_step_admin(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the admin credentials, kept apart from the read-only ones."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**self._data, **user_input}
            try:
                await self._async_validate_admin(data)
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except InvalidAuth:
                errors["base"] = "admin_invalid_auth"
            except NotAdmin:
                errors["base"] = "not_admin"
            else:
                self._data = data
                return await self._async_ask_alarm()
        return self.async_show_form(
            step_id="admin",
            data_schema=self.add_suggested_values_to_schema(
                _admin_schema(),
                {CONF_ADMIN_USERNAME: (user_input or {}).get(CONF_ADMIN_USERNAME)},
            ),
            errors=errors,
        )

    async def _async_ask_alarm(self) -> ConfigFlowResult:
        """Go on with the API key of UniFi Protect; without Protect there is nothing to ask."""
        client = create_client(self.hass, self._data)
        try:
            await client.get_protect_sensors()
        except NetworkError:
            return self._async_finish(self._stored_api_key(), by_admin=self._stored_by_admin())
        finally:
            client.detach()
        return await self.async_step_alarm()

    async def async_step_alarm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask where the API key of UniFi Protect comes from, which tells the alarm's state.

        The only place that creates one, once and only if chosen here.
        """
        stored = self._stored_api_key()
        errors: dict[str, str] = {}
        if user_input is not None:
            access = user_input[CONF_ALARM_ACCESS]
            if access == ACCESS_NONE:
                return self._async_finish()
            creating = access in (ACCESS_CREATE, ACCESS_CREATE_ADMIN)
            by_admin = access == ACCESS_CREATE_ADMIN or (
                access == ACCESS_KEEP and self._stored_by_admin()
            )
            client = create_client(
                self.hass, _admin_login(self._data) if access == ACCESS_CREATE_ADMIN else self._data
            )
            try:
                if creating:
                    api_key = await self._async_create_key(access, client, errors)
                elif access == ACCESS_KEEP:
                    api_key = stored
                elif not (api_key := str(user_input.get(CONF_PROTECT_API_KEY) or "").strip()):
                    errors[CONF_PROTECT_API_KEY] = "api_key_missing"
                if not errors:
                    await client.get_arm_profiles(api_key)
            except NetworkAuthError, NetworkNotFoundError:
                errors["base"] = "created_key_rejected" if creating else "invalid_api_key"
            except NetworkError:
                # A key just created is kept all the same, not left behind on the console
                if not creating:
                    errors["base"] = "cannot_connect"
            finally:
                client.detach()
            if not errors:
                return self._async_finish(api_key, by_admin=by_admin)
            if creating and errors["base"] != "api_key_unknown":
                self._offer_admin_key = bool(self._data.get(CONF_USE_ADMIN))
        return self.async_show_form(
            step_id="alarm",
            data_schema=self.add_suggested_values_to_schema(
                _alarm_schema(bool(stored), self._offer_admin_key),
                {k: v for k, v in (user_input or {}).items() if k == CONF_ALARM_ACCESS},
            ),
            description_placeholders={
                "username": str(self._data[CONF_USERNAME]),
                "key_name": self._key_name,
            },
            errors=errors,
        )

    @property
    def _key_name(self) -> str:
        """Return the name a created key gets on the console."""
        return f"Network Plus ({self.hass.config.location_name})"

    async def _async_create_key(
        self, access: str, client: NetworkClient, errors: dict[str, str]
    ) -> str:
        """Create an API key as chosen with ``access``, unless this flow did before."""
        if access not in self._created_keys:
            try:
                self._created_keys[access] = await client.create_api_key(self._key_name)
            except (NetworkAuthError, NetworkPermissionError, NetworkNotFoundError) as err:
                errors["base"] = "api_key_not_created"
                self._note_key(err)
            except NetworkError as err:
                errors["base"] = "api_key_unknown"
                self._note_key(err)
            else:
                self._note_key(None)
        return self._created_keys.get(access, "")

    def _note_key(self, err: NetworkError | None) -> None:
        """Keep in the log that a key was created, or was not; never the key."""
        note_setup_action(self.hass, str(self.unique_id), CREATE_API_KEY, err)

    def _stored_by_admin(self) -> bool:
        """Return whether the stored API key was created as the admin user."""
        return self._reconfigure and bool(
            self._get_reconfigure_entry().data.get(CONF_PROTECT_KEY_ADMIN)
        )

    def _stored_api_key(self) -> str:
        """Return the API key of the entry being reconfigured; "" if there is none.

        Only for the same console, checked the same way: at another address or
        with another certificate it has to be entered again, like the passwords.
        One created as the admin user goes with the admin features.
        """
        if not self._reconfigure or (
            self._stored_by_admin() and not self._data.get(CONF_USE_ADMIN)
        ):
            return ""
        stored = self._get_reconfigure_entry().data
        same = (
            stored.get(CONF_HOST) == self._data.get(CONF_HOST)
            and stored.get(CONF_CERT_FINGERPRINT) == self._data.get(CONF_CERT_FINGERPRINT)
            and stored.get(CONF_VERIFY_SSL, True) == self._data.get(CONF_VERIFY_SSL, True)
        )
        return str(stored.get(CONF_PROTECT_API_KEY) or "") if same else ""

    @callback
    def _async_finish(self, api_key: str = "", *, by_admin: bool = False) -> ConfigFlowResult:
        """Create the entry, or update the one being reconfigured."""
        title = str(self._data.pop("title"))
        data = dict(self._data)
        if api_key:
            data[CONF_PROTECT_API_KEY] = api_key
            if by_admin:
                data[CONF_PROTECT_KEY_ADMIN] = True
        if not data.get(CONF_USE_ADMIN):
            data = {k: v for k, v in data.items() if k not in ADMIN_KEYS}
            data[CONF_USE_ADMIN] = False
        if self._reconfigure:
            return self.async_update_reload_and_abort(self._get_reconfigure_entry(), data=data)
        return self.async_create_entry(title=title, data=data)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address, the user or the admin opt-in."""
        entry = self._get_reconfigure_entry()
        self._reconfigure = True
        if user_input is None:
            suggested = {k: v for k, v in entry.data.items() if k in (CONF_HOST, CONF_USERNAME)}
            suggested[CONF_VERIFY_SSL] = bool(entry.data.get(CONF_VERIFY_SSL, True))
            suggested[CONF_PIN_CERTIFICATE] = bool(entry.data.get(CONF_CERT_FINGERPRINT))
            suggested[CONF_USE_ADMIN] = bool(entry.data.get(CONF_USE_ADMIN))
            return self._async_show_step("reconfigure", {}, suggested)
        data = {**user_input, CONF_HOST: user_input[CONF_HOST].strip()}
        if not data.get(CONF_USE_ADMIN) and entry.data.get(CONF_ENFORCED_AT):
            # Without the admin user nothing could switch the preferred uplink on again
            return self._async_show_step("reconfigure", {"base": "backup_enforced"}, data)
        result, errors = await self._async_connect("reconfigure", data)
        return result or self._async_show_step("reconfigure", errors, data)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The console rejected the login of the read-only user, or its pinned certificate changed.

        With a pin, a changed certificate is asked for first; the password
        only if the login fails after that.
        """
        pinned = entry_data.get(CONF_CERT_FINGERPRINT)
        if pinned:
            data = {k: v for k, v in entry_data.items() if k != CONF_CERT_FINGERPRINT}
            client = create_client(self.hass, data)
            try:
                presented: str | None = await client.get_fingerprint()
            except NetworkError:
                presented = None
            finally:
                client.detach()
            if presented is not None and presented != pinned:
                self._pending = ("reauth", data)
                self._presented = presented
                return await self.async_step_certificate()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the current password of the read-only user."""
        entry = self._get_reauth_entry()
        if user_input is None:
            return self._async_show_step("reauth_confirm", {}, {})
        data = {
            **entry.data,
            CONF_PASSWORD: user_input[CONF_PASSWORD],
            CONF_PIN_CERTIFICATE: bool(entry.data.get(CONF_CERT_FINGERPRINT)),
        }
        result, errors = await self._async_connect("reauth_confirm", data)
        return result or self._async_show_step("reauth_confirm", errors, data)
