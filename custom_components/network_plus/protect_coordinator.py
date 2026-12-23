"""Keeps the devices of UniFi Protect current: a poll, and Protect's own updates in between.

Protect is an application of its own on the console. It has its own
coordinator, so its frequent updates do not touch the uplinks, and neither
application's restart holds up the other.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .air import SENSOR_TYPE
from .api import (
    NetworkAuthError,
    NetworkCertificateError,
    NetworkClient,
    NetworkError,
    NetworkPermissionError,
)
from .const import (
    DOMAIN,
    PROTECT_MAX_AGE,
    PROTECT_RECONNECT_MAX,
    PROTECT_RETRY_INTERVAL,
    PROTECT_WRITE_GAP,
    RECONNECT_MAX,
    RECONNECT_MIN,
    UPDATE_INTERVAL,
)
from .protect import GlassBreakSensor, ProtectState, notice_breaks, parse_protect
from .protect_updates import decode_update, merge

if TYPE_CHECKING:
    from .coordinator import NetworkConfigEntry

_LOGGER = logging.getLogger(__name__)


class ProtectCoordinator(DataUpdateCoordinator[ProtectState | None]):
    """The state of UniFi Protect's devices; None without Protect, or while it is not readable.

    A failed read is no failed update: a console without Protect, a user who
    may not read it or a Protect that restarts is no fault of the
    integration, and a login Protect rejects is no wrong password.
    """

    config_entry: NetworkConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: NetworkConfigEntry,
        client: NetworkClient,
        admin_client: NetworkClient | None,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} protect",
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self._admin_client = admin_client
        # Whether Protect was reached; None: not known yet. A rejected login or
        # certificate says nothing about that and leaves it as it is
        self.connected: bool | None = None
        # Successful reads so far, to tell a sensor that is gone from a single gap
        self.reads = 0
        self._linkstations: list[dict[str, Any]] = []
        self._sensors: list[dict[str, Any]] = []
        self._read_at: datetime | None = None
        # Every glass-break sensor as last seen, to tell a new glass break
        self._glass_break_known: dict[str, GlassBreakSensor] = {}
        # Updates that came in while a read was on its way: its answer may be older
        self._reading = False
        self._meanwhile: list[tuple[str, dict[str, Any]]] = []
        self._has_sensors = asyncio.Event()
        # The newest write per control, and when the next write may go out (loop time)
        self._write_lock = asyncio.Lock()
        self._next_write = 0.0
        self._newest: dict[tuple[str, str], object] = {}

    async def _async_update_data(self) -> ProtectState | None:
        """Read the devices; a failed read keeps the last ones for ``PROTECT_MAX_AGE``.

        After that they are unknown, since an alarm must not look fine on old
        values. A console that never handed anything out is asked less often.
        """
        self._reading = True
        self._meanwhile.clear()
        try:
            linkstations, sensors = await asyncio.gather(
                self.client.get_linkstations(), self.client.get_protect_sensors()
            )
        except NetworkError as err:
            _LOGGER.debug("UniFi Protect not readable: %s", err)
            return self._not_readable(err)
        finally:
            self._reading = False
        if self.connected is not True and self._read_at is not None:
            _LOGGER.info("UniFi Protect is readable again")
        self.connected = True
        self.reads += 1
        self.update_interval = UPDATE_INTERVAL
        self._read_at = dt_util.utcnow()
        self._linkstations, self._sensors = linkstations, sensors
        for ident, changes in self._meanwhile:
            self._merge(ident, changes)
        if sensors:
            self._has_sensors.set()
        return self._build()

    def _not_readable(self, err: NetworkError) -> ProtectState | None:
        if not isinstance(err, NetworkAuthError | NetworkCertificateError):
            if self.connected:
                _LOGGER.info("UniFi Protect is not readable: %s", err)
            self.connected = False
        if self._read_at is None:
            self.update_interval = PROTECT_RETRY_INTERVAL
            return None
        if dt_util.utcnow() - self._read_at >= PROTECT_MAX_AGE:
            return None
        return self.data

    def _build(self) -> ProtectState:
        state = notice_breaks(
            parse_protect(self._linkstations, self._sensors),
            self._glass_break_known,
            dt_util.utcnow(),
        )
        self._glass_break_known.update(state.glass_break)
        return state

    def _merge(self, ident: str, changes: dict[str, Any]) -> bool:
        """Merge changed fields into a sensor; return whether it is known."""
        for index, raw in enumerate(self._sensors):
            if raw.get("id") == ident:
                self._sensors[index] = merge(raw, changes)
                return True
        return False

    @callback
    def _apply(self, ident: str, changes: dict[str, Any]) -> None:
        """Take changed fields of a sensor over and tell the entities."""
        if self._reading:
            self._meanwhile.append((ident, changes))
        # The poll decides whether Protect is readable; an update only refines that
        if not self._merge(ident, changes) or self.data is None:
            return
        # Not async_set_updated_data: it would put the poll off with every update
        self.data = self._build()
        self.async_update_listeners()

    @callback
    def handle_packet(self, packet: bytes) -> None:
        """Take over an update Protect pushed."""
        try:
            decoded = decode_update(packet)
        except ValueError as err:
            _LOGGER.debug("Unreadable update of UniFi Protect: %s", err)
            return
        if decoded is None:
            return
        action, changes = decoded
        ident = str(action.get("id"))
        kind = action.get("action")
        if kind == "update" and changes:
            self._apply(ident, changes)
        elif (kind == "add" and changes.get("type") in (None, SENSOR_TYPE)) or (
            kind == "remove" and any(raw.get("id") == ident for raw in self._sensors)
        ):
            self._refresh_soon()

    @callback
    def _refresh_soon(self) -> None:
        """Read everything again; the coordinator allows that every 10 s at most."""
        self.config_entry.async_create_task(
            self.hass, self.async_request_refresh(), "network_plus protect refresh"
        )

    async def async_listen(self) -> None:
        """Follow Protect's updates for as long as the entry is loaded.

        Only once Protect reported a sensor. The poll goes on beside it, so
        a missing websocket only makes the values up to a minute older.
        """
        delay = RECONNECT_MIN
        while True:
            await self._has_sensors.wait()
            worked = False

            @callback
            def _on_packet(packet: bytes) -> None:
                nonlocal worked
                worked = True
                self.handle_packet(packet)

            try:
                # A read after the connection stands leaves no gap before the first update
                await self.client.listen_protect(_on_packet, self._refresh_soon)
            except NetworkAuthError as err:
                # Not again and again with a login that is refused
                _LOGGER.debug("Updates of UniFi Protect rejected: %s", err)
                await asyncio.sleep(RECONNECT_MAX)
                continue
            except NetworkError as err:
                _LOGGER.debug("Updates of UniFi Protect ended: %s", err)
            except Exception:
                # An update the integration cannot handle must not end the listener
                _LOGGER.exception("Unexpected error while handling an update of UniFi Protect")
            if worked:
                delay = RECONNECT_MIN
            await asyncio.sleep(delay)
            if not worked:
                delay = min(delay * 2, PROTECT_RECONNECT_MAX)

    async def async_change_sensor(self, ident: str, control: str, changes: dict[str, Any]) -> None:
        """Write changed settings of a sensor with the admin credentials.

        One write at a time with a pause between them, so a slider or an
        automation cannot flood the console. Of several waiting values for
        one control only the newest is written.
        """
        if self._admin_client is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_admin")
        token = object()
        self._newest[ident, control] = token
        async with self._write_lock:
            await asyncio.sleep(max(0.0, self._next_write - self.hass.loop.time()))
            if self._newest[ident, control] is not token:
                return
            try:
                await self._admin_client.change_protect_sensor(ident, changes)
            except NetworkPermissionError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="protect_not_allowed"
                ) from err
            except NetworkAuthError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="admin_login_rejected"
                ) from err
            except NetworkError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="console_write_failed",
                    translation_placeholders={"error": str(err)},
                ) from err
            finally:
                self._next_write = self.hass.loop.time() + PROTECT_WRITE_GAP
            self._apply(ident, changes)
