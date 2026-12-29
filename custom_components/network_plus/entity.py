"""Base entities for Network Plus."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo, format_mac
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .air import AirSensor
from .const import CONF_AIR_CONTROLS, DOMAIN, EXPECTED_SPEED_OPTIONS, PROTECT_PREFIX
from .coordinator import NetworkConfigEntry, NetworkCoordinator
from .model import Gateway, LanNetwork, LteBackup, NetworkState, Uplink
from .protect import ProtectState
from .protect_coordinator import ProtectCoordinator
from .protect_device import ProtectDevice

# The key of the entity every air quality sensor has
FIRMWARE_UPDATE = "firmware_update"

# The entities of an alarm gateway's test, there only with the admin features
RUN_TEST = "run_test"
TEST_RESULT = "test_result"
LAST_TEST = "last_test"
GATEWAY_TEST_KEYS = frozenset({RUN_TEST, TEST_RESULT, LAST_TEST})


def gateway_device_info(gateway: Gateway, name: str) -> DeviceInfo:
    """Return the gateway's device, as the registry and the entities describe it."""
    return DeviceInfo(
        connections={(CONNECTION_NETWORK_MAC, format_mac(gateway.mac))},
        identifiers={(DOMAIN, gateway.mac)},
        name=name,
        manufacturer="Ubiquiti",
        model=gateway.model,
        sw_version=gateway.version,
    )


def child_device_info(
    entry: NetworkConfigEntry, device: LteBackup | ProtectDevice, prefix: str = ""
) -> DeviceInfo:
    """Return a device of its own that hangs below the gateway; ``prefix`` marks its identifier."""
    return DeviceInfo(
        connections={(CONNECTION_NETWORK_MAC, format_mac(device.mac))},
        identifiers={(DOMAIN, f"{prefix}{device.mac}")},
        name=device.name,
        manufacturer="Ubiquiti",
        model=device.model,
        sw_version=device.version,
        via_device_id=entry.runtime_data.gateway_device_id,
    )


async def async_require_admin(entity: Entity) -> None:
    """Refuse an action of a user without administrator rights.

    What writes to the console does so with the admin credentials; like the
    page, it is for administrators. Automations and scripts act without a
    user and pass.
    """
    context = entity._context
    if context is None or context.user_id is None:
        return
    user = await entity.hass.auth.async_get_user(context.user_id)
    if user is None or not user.is_admin:
        raise Unauthorized(context=context)


class NetworkPlusEntity(CoordinatorEntity[NetworkCoordinator]):
    """An entity of the gateway.

    Since Home Assistant 2026.10 a device belongs to a single integration, so
    these entities get their own device. It carries the gateway's MAC address
    as connection, like the gateway's device of the UniFi integration.
    """

    _attr_has_entity_name = True

    def __init__(self, entry: NetworkConfigEntry, key: str) -> None:
        """Initialize the entity."""
        coordinator = entry.runtime_data.coordinator
        super().__init__(coordinator)
        gateway = coordinator.data.gateway
        self._attr_unique_id = f"{gateway.mac}_{key}"
        self._attr_device_info = gateway_device_info(gateway, entry.title)

    async def async_require_admin(self) -> None:
        """Refuse an action of a user without administrator rights."""
        await async_require_admin(self)


class UplinkEntity(NetworkPlusEntity):
    """An entity of one uplink; unavailable while the gateway does not report it."""

    def __init__(self, entry: NetworkConfigEntry, uplink: Uplink, key: str) -> None:
        """Initialize the entity of ``uplink``."""
        super().__init__(entry, f"{key}_{uplink.key.lower()}")
        self.uplink_key = uplink.key
        self._attr_translation_placeholders = {"uplink": uplink.name}

    @property
    def uplink(self) -> Uplink | None:
        """Return the uplink's current state."""
        return self.coordinator.data.uplinks.get(self.uplink_key)

    @property
    def available(self) -> bool:
        """Return whether the gateway reports the uplink."""
        return super().available and self.uplink is not None


class LanNetworkEntity(NetworkPlusEntity):
    """An entity of one local network; unavailable while the configuration does not list it."""

    def __init__(self, entry: NetworkConfigEntry, network: LanNetwork, key: str) -> None:
        """Initialize the entity of ``network``."""
        super().__init__(entry, f"{key}_{network.id}")
        self.network_id = network.id
        self._attr_translation_placeholders = {"network": network.name}

    @property
    def network(self) -> LanNetwork | None:
        """Return the network as last read."""
        return (self.coordinator.data.networks or {}).get(self.network_id)

    @property
    def available(self) -> bool:
        """Return whether the console lists the network."""
        return super().available and self.network is not None


class LteEntity(CoordinatorEntity[NetworkCoordinator]):
    """An entity of one LTE backup device, which hangs below the gateway."""

    _attr_has_entity_name = True

    def __init__(self, entry: NetworkConfigEntry, lte: LteBackup, key: str) -> None:
        """Initialize the entity of the LTE device with ``lte.mac``."""
        coordinator = entry.runtime_data.coordinator
        super().__init__(coordinator)
        self.lte_mac = lte.mac
        self._attr_unique_id = f"{lte.mac}_{key}"
        self._attr_device_info = child_device_info(entry, lte)

    @property
    def lte(self) -> LteBackup | None:
        """Return the LTE device's current state."""
        return (self.coordinator.data.lte or {}).get(self.lte_mac)

    @property
    def available(self) -> bool:
        """Return whether the console reports the LTE device."""
        return super().available and self.lte is not None


class ProtectEntity[T: ProtectDevice](CoordinatorEntity[ProtectCoordinator]):
    """An entity of a device in UniFi Protect; the device hangs below the gateway.

    Unavailable while Protect does not report the device or does not reach
    it: the values it had before say nothing about now.
    """

    _attr_has_entity_name = True

    def __init__(self, entry: NetworkConfigEntry, device: T, key: str) -> None:
        """Initialize the entity of ``device``."""
        super().__init__(entry.runtime_data.protect)
        self.device_mac = device.mac
        self._kind = type(device)
        self._attr_unique_id = f"{device.mac}_{key}"
        self._attr_device_info = child_device_info(entry, device, PROTECT_PREFIX)

    @property
    def device(self) -> T | None:
        """Return the device's current state."""
        state = self.coordinator.data
        device = state.devices.get(self.device_mac) if state else None
        return device if isinstance(device, self._kind) else None

    @property
    def available(self) -> bool:
        """Return whether Protect reports and reaches the device."""
        device = self.device
        return super().available and device is not None and device.online

    async def async_require_admin(self) -> None:
        """Refuse a write of a user without administrator rights."""
        await async_require_admin(self)


class AirEntity(ProtectEntity[AirSensor]):
    """An entity of an UP-AirQuality sensor."""

    def __init__(self, entry: NetworkConfigEntry, sensor: AirSensor, key: str) -> None:
        """Initialize the entity; ``key`` also names its texts."""
        super().__init__(entry, sensor, key)
        self._attr_translation_key = key
        self._written: AirSensor | None = None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write the state only when this sensor changed: updates come every few seconds."""
        if (device := self.device) != self._written or device is None:
            self._written = device
            super()._handle_coordinator_update()


class AirControl(AirEntity):
    """A setting of an UP-AirQuality sensor, written with the admin credentials."""

    _attr_entity_category = EntityCategory.CONFIG

    async def async_change(self, changes: dict[str, Any]) -> None:
        """Write the changed settings to Protect."""
        await self.async_require_admin()
        if (device := self.device) is not None:
            await self.coordinator.async_change_sensor(
                device.ident,
                str(self._attr_translation_key),
                changes,
                self._context,
                name if isinstance(name := self.name, str) else None,
            )


def air_controls(entry: NetworkConfigEntry) -> bool:
    """Return whether the air quality sensors get controls: admin features and the setting."""
    return entry.runtime_data.admin_client is not None and bool(
        entry.options.get(CONF_AIR_CONTROLS)
    )


@callback
def add_protect_entities(
    hass: HomeAssistant,
    entry: NetworkConfigEntry,
    platform: Platform,
    add_entities: Callable[[Iterable[Entity]], None],
    wanted: Callable[[ProtectState], Mapping[str, Callable[[], Entity]]],
) -> None:
    """Add the entities ``wanted(state)`` names by unique ID, also those called for later.

    An entity of an air quality sensor that is no longer called for (its safe
    zone was removed, the controls were switched off) leaves the registry, and
    so do those of a gateway's test without the admin features.
    """
    coordinator = entry.runtime_data.protect
    known: set[str] | None = None

    def _may_go(unique_id: str, state: ProtectState) -> bool:
        mac, _, key = unique_id.partition("_")
        return mac in state.air or (mac in state.gateways and key in GATEWAY_TEST_KEYS)

    @callback
    def _sync() -> None:
        nonlocal known
        if (state := coordinator.data) is None:
            return
        entities = wanted(state)
        if known == set(entities):
            return
        registry = er.async_get(hass)
        for item in er.async_entries_for_config_entry(registry, entry.entry_id):
            if (
                item.domain == platform
                and item.unique_id not in entities
                and _may_go(item.unique_id, state)
            ):
                registry.async_remove(item.entity_id)
        new = [create() for key, create in entities.items() if key not in (known or ())]
        # A device missing from one answer keeps its entities, so it is not added twice
        present = {key for key in known or () if key.partition("_")[0] not in state.devices}
        known = {*entities, *present}
        if new:
            add_entities(new)

    @callback
    def _forget(mac: str) -> None:
        nonlocal known
        known = {key for key in known or () if key.partition("_")[0] != mac}

    _sync()
    entry.async_on_unload(coordinator.async_add_listener(_sync))
    entry.runtime_data.forget_device.append(_forget)


@callback
def follow_protect_devices(hass: HomeAssistant, entry: NetworkConfigEntry) -> None:
    """Keep names and versions of Protect's devices current, and drop removed air sensors.

    An UP-AirQuality sensor is gone once two reads in a row lack it. A device
    of the alarm stays until somebody removes it: one that vanishes should
    be noticed.
    """
    coordinator = entry.runtime_data.protect
    registry = dr.async_get(hass)
    shown: dict[str, tuple[str, str | None]] = {}
    missing: dict[str, int] = {}
    checked = 0

    def _find(mac: str) -> dr.DeviceEntry | None:
        return registry.async_get_device_by_identifier(
            (DOMAIN, f"{PROTECT_PREFIX}{mac}"), entry.entry_id
        )

    @callback
    def _follow() -> None:
        nonlocal checked
        if (state := coordinator.data) is None:
            return
        for mac, item in state.devices.items():
            if shown.get(mac) != (item.name, item.version) and (device := _find(mac)):
                registry.async_update_device(device.id, name=item.name, sw_version=item.version)
                shown[mac] = (item.name, item.version)
        if checked == coordinator.reads:
            return
        checked = coordinator.reads
        # Every air quality sensor has this entity, whatever it measures
        macs = {
            item.unique_id.removesuffix(f"_{FIRMWARE_UPDATE}")
            for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
            if item.unique_id.endswith(f"_{FIRMWARE_UPDATE}")
        }
        for mac in [mac for mac in missing if mac in state.devices]:
            del missing[mac]
        for mac in macs - state.devices.keys():
            if missing.setdefault(mac, checked) == checked:
                continue
            del missing[mac]
            shown.pop(mac, None)
            for forget in entry.runtime_data.forget_device:
                forget(mac)
            if device := _find(mac):
                registry.async_remove_device(device.id)

    _follow()
    entry.async_on_unload(coordinator.async_add_listener(_follow))


@callback
def remove_stale_entities(hass: HomeAssistant, platform: str, unique_ids: Iterable[str]) -> None:
    """Drop entities from the registry that the configuration no longer calls for.

    Used when the admin opt-in was withdrawn or an expected link speed removed.
    """
    registry = er.async_get(hass)
    for unique_id in unique_ids:
        if entity_id := registry.async_get_entity_id(platform, DOMAIN, unique_id):
            registry.async_remove(entity_id)


def expected_speed(entry: NetworkConfigEntry, key: str) -> int | None:
    """Return the link speed configured for the uplink ``key``, in Mbit/s; None if none."""
    option = EXPECTED_SPEED_OPTIONS.get(key)
    value = entry.options.get(option) if option else None
    return int(value) if isinstance(value, int | float) and value > 0 else None


@callback
def add_dynamic_entities[T](
    entry: NetworkConfigEntry,
    add_entities: Callable[[Iterable[Entity]], None],
    items: Callable[[NetworkState], Mapping[str, T]],
    create: Callable[[T], Iterable[Entity]],
) -> None:
    """Add entities for every item of ``items(state)``, also for items that appear later.

    Used for the uplinks (by network group), the local networks (by ID) and
    the LTE devices (by MAC).
    """
    coordinator = entry.runtime_data.coordinator
    known: set[str] = set()

    @callback
    def _add_new() -> None:
        new = [(key, item) for key, item in items(coordinator.data).items() if key not in known]
        if not new:
            return
        known.update(key for key, _ in new)
        add_entities([entity for _, item in new for entity in create(item)])

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))
    # A removed device's key is forgotten, so it is added anew when it comes back
    entry.runtime_data.forget_device.append(known.discard)
