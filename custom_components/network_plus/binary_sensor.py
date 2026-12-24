"""Binary sensors: uplinks, backup in use, slow links, each network's internet, glass breaks."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .air import AirSensor
from .const import DOMAIN
from .coordinator import NetworkConfigEntry
from .entity import (
    FIRMWARE_UPDATE,
    AirEntity,
    LanNetworkEntity,
    LteEntity,
    NetworkPlusEntity,
    ProtectEntity,
    UplinkEntity,
    add_dynamic_entities,
    add_protect_entities,
    expected_speed,
    gateway_device_info,
    remove_stale_entities,
)
from .model import LanNetwork, LteBackup, NetworkState, Uplink
from .protect import GlassBreakSensor, ProtectState
from .protect_coordinator import ProtectCoordinator

# Read-only entities of a coordinator: no limit needed
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NetworkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the binary sensors."""
    async_add_entities([BackupActiveSensor(entry)])

    def _uplink(uplink: Uplink) -> list[BinarySensorEntity]:
        return [UplinkOnlineSensor(entry, uplink)]

    def _checked(uplink: Uplink) -> list[BinarySensorEntity]:
        return [UplinkLinkDegradedSensor(entry, uplink)]

    def _with_expectation(state: NetworkState) -> dict[str, Uplink]:
        return {
            key: uplink
            for key, uplink in state.uplinks.items()
            if uplink.port and expected_speed(entry, key) is not None
        }

    def _lte(lte: LteBackup) -> list[BinarySensorEntity]:
        return [LteSimProblemSensor(entry, lte)]

    add_dynamic_entities(entry, async_add_entities, lambda state: state.uplinks, _uplink)
    add_dynamic_entities(entry, async_add_entities, _with_expectation, _checked)

    def _network(network: LanNetwork) -> list[BinarySensorEntity]:
        return [NetworkInternetSensor(entry, network)]

    add_dynamic_entities(entry, async_add_entities, lambda state: state.lte or {}, _lte)
    add_dynamic_entities(entry, async_add_entities, lambda state: state.networks or {}, _network)

    def _protect(state: ProtectState) -> dict[str, Callable[[], BinarySensorEntity]]:
        wanted: dict[str, Callable[[], BinarySensorEntity]] = {
            f"{mac}_glass_break": partial(GlassBreakDetectedSensor, entry, sensor)
            for mac, sensor in state.glass_break.items()
        }
        for mac, air in state.air.items():
            wanted[f"{mac}_{FIRMWARE_UPDATE}"] = partial(AirUpdateSensor, entry, air)
            if "vape" in air.readings:
                wanted[f"{mac}_vape_detected"] = partial(AirVapeSensor, entry, air)
            for metric, zone in air.zones.items():
                if zone.is_set and metric in air.readings:
                    wanted[f"{mac}_{metric}_outside_safe_zone"] = partial(
                        AirSafeZoneSensor, entry, air, metric
                    )
        return wanted

    add_protect_entities(hass, entry, Platform.BINARY_SENSOR, async_add_entities, _protect)
    _add_protect_connection(hass, entry, async_add_entities)
    # An expectation that was removed takes its sensor along
    state = entry.runtime_data.coordinator.data
    remove_stale_entities(
        hass,
        Platform.BINARY_SENSOR,
        [
            f"{state.gateway.mac}_link_degraded_{key.lower()}"
            for key, uplink in state.uplinks.items()
            if uplink.port and expected_speed(entry, key) is None
        ],
    )


class UplinkOnlineSensor(UplinkEntity, BinarySensorEntity):
    """Whether the gateway sees the uplink online."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_translation_key = "uplink_online"

    def __init__(self, entry: NetworkConfigEntry, uplink: Uplink) -> None:
        """Initialize the sensor."""
        super().__init__(entry, uplink, "online")

    @property
    def is_on(self) -> bool | None:
        """Return whether the uplink is online; None if the gateway reports no known status."""
        uplink = self.uplink
        return uplink.online if uplink else None

    @property
    def extra_state_attributes(self) -> dict[str, bool]:
        """Return whether the gateway's offline status is stuck, and whether the uplink is unstable."""
        return {
            "status_stale": self.uplink_key in self.coordinator.stale,
            "unstable": self.uplink_key
            in self.coordinator.config_entry.runtime_data.stability.unstable,
        }


class BackupActiveSensor(NetworkPlusEntity, BinarySensorEntity):
    """On while the traffic runs over another uplink than the preferred one.

    The attribute ``drill`` tells a backup switched on on purpose from an
    outage: true from the switch turning the preferred uplink off until the
    gateway routes over it again, also while the uplink is on its way back.
    """

    _attr_translation_key = "backup_active"

    def __init__(self, entry: NetworkConfigEntry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "backup_active")

    @property
    def is_on(self) -> bool | None:
        """Return whether a backup uplink carries the traffic."""
        return self.coordinator.data.backup_active

    @property
    def extra_state_attributes(self) -> dict[str, bool]:
        """Return whether the backup carries the traffic on purpose."""
        return {"drill": bool(self.is_on) and self.coordinator.drill_running}


class UplinkLinkDegradedSensor(UplinkEntity, BinarySensorEntity):
    """On while the uplink's port negotiated less than the configured link speed, or half duplex.

    Exists only for uplinks with an expected link speed in the options. A
    link that is down is not slow: the sensor is unknown then, the uplink's
    own sensor says offline.
    """

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "link_degraded"

    def __init__(self, entry: NetworkConfigEntry, uplink: Uplink) -> None:
        """Initialize the sensor."""
        super().__init__(entry, uplink, "link_degraded")
        self._expected = expected_speed(entry, uplink.key)

    @property
    def is_on(self) -> bool | None:
        """Return whether the link is slower than expected."""
        uplink = self.uplink
        if uplink is None or uplink.link_speed is None or self._expected is None:
            return None
        return uplink.link_speed < self._expected or uplink.full_duplex is False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the negotiated and the expected speed."""
        uplink = self.uplink
        return {
            "link_speed": uplink.link_speed if uplink else None,
            "expected_speed": self._expected,
            "full_duplex": uplink.full_duplex if uplink else None,
        }


class LteSimProblemSensor(LteEntity, BinarySensorEntity):
    """On while the SIM keeps the LTE device from connecting (PIN not verified, PUK needed)."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "sim_problem"

    def __init__(self, entry: NetworkConfigEntry, lte: LteBackup) -> None:
        """Initialize the sensor."""
        super().__init__(entry, lte, "sim_problem")

    @property
    def is_on(self) -> bool | None:
        """Return whether the SIM is the problem; None while the console does not say."""
        lte = self.lte
        return lte.sim_problem if lte else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the device's state and the PIN tries left."""
        lte = self.lte
        return {
            "state": lte.state if lte else None,
            "pin_tries_left": lte.sim_pin_tries_left if lte else None,
        }


class NetworkInternetSensor(LanNetworkEntity, BinarySensorEntity):
    """Whether a local network reaches the internet over the uplink that carries it now.

    Off while every uplink is down, while a cellular backup carries the
    traffic and the network is not assigned to it, while a traffic route with
    kill switch binds the network to an uplink that is down, or when the
    network has no internet access at all. Unknown while that cannot be told.
    """

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_translation_key = "network_internet"

    def __init__(self, entry: NetworkConfigEntry, network: LanNetwork) -> None:
        """Initialize the sensor."""
        super().__init__(entry, network, "network_internet")

    @property
    def is_on(self) -> bool | None:
        """Return whether the network reaches the internet now."""
        network = self.network
        return self.coordinator.data.network_internet(network) if network else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the uplinks that would carry the network's traffic.

        The number of clients is left out: it changes nearly every minute and
        would fill the recorder; the page shows it.
        """
        state = self.coordinator.data
        network = self.network
        return {
            "uplinks": [
                key
                for key, uplink in state.uplinks.items()
                if network is not None and state.uplink_serves(network, uplink) is True
            ]
        }


class GlassBreakDetectedSensor(ProtectEntity[GlassBreakSensor], BinarySensorEntity):
    """On for a few minutes after a glass-break sensor of the alarm heard glass break.

    Protect keeps the time of the last glass break and no state that ends, so
    the sensor is on for the time set on the page from when Home Assistant learned
    of it, with the poll a minute later at most: it shows what happened, the
    alarm itself is Protect's.
    """

    _attr_translation_key = "glass_break"

    def __init__(self, entry: NetworkConfigEntry, sensor: GlassBreakSensor) -> None:
        """Initialize the sensor."""
        super().__init__(entry, sensor, "glass_break")

    @property
    def available(self) -> bool:
        """Return whether Protect reaches the sensor, or it just reported a glass break.

        A sensor may be torn down or lose its link right after it.
        """
        return super().available or (self.coordinator.last_update_success and self.is_on is True)

    @property
    def is_on(self) -> bool | None:
        """Return whether glass broke a moment ago; None while the detection is off in Protect."""
        sensor = self.device
        return (
            sensor.detected(dt_util.utcnow(), self.coordinator.glass_break_hold) if sensor else None
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return when glass broke last."""
        sensor = self.device
        return {"last_break": sensor.last_break if sensor else None}


class AirVapeSensor(AirEntity, BinarySensorEntity):
    """On while an UP-AirQuality sensor detects vaping."""

    def __init__(self, entry: NetworkConfigEntry, sensor: AirSensor) -> None:
        """Initialize the sensor."""
        super().__init__(entry, sensor, "vape_detected")

    @property
    def is_on(self) -> bool | None:
        """Return whether vaping is detected; None while the vape index is switched off."""
        return device.vape_detected if (device := self.device) else None


class AirSafeZoneSensor(AirEntity, BinarySensorEntity):
    """On while a reading is outside the safe zone set for it in Protect."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, entry: NetworkConfigEntry, sensor: AirSensor, metric: str) -> None:
        """Initialize the sensor of ``metric``."""
        super().__init__(entry, sensor, f"{metric}_outside_safe_zone")
        self._metric = metric

    @property
    def is_on(self) -> bool | None:
        """Return whether the reading is outside; None without a reading."""
        return device.outside_safe_zone(self._metric) if (device := self.device) else None

    @property
    def extra_state_attributes(self) -> dict[str, float | None]:
        """Return the limits of the safe zone."""
        zone = device.zones.get(self._metric) if (device := self.device) else None
        return {"low": zone.low if zone else None, "high": zone.high if zone else None}


class AirUpdateSensor(AirEntity, BinarySensorEntity):
    """On while Protect has a newer firmware for an UP-AirQuality sensor."""

    _attr_device_class = BinarySensorDeviceClass.UPDATE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: NetworkConfigEntry, sensor: AirSensor) -> None:
        """Initialize the sensor."""
        super().__init__(entry, sensor, FIRMWARE_UPDATE)

    @property
    def is_on(self) -> bool | None:
        """Return whether an update is available."""
        return device.update_available if (device := self.device) else None


@callback
def _add_protect_connection(
    hass: HomeAssistant, entry: NetworkConfigEntry, add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the connection sensor once Protect was readable, now or before the last restart."""
    coordinator = entry.runtime_data.protect
    unique_id = f"{entry.runtime_data.coordinator.data.gateway.mac}_protect_connection"
    added = False

    @callback
    def _add() -> None:
        nonlocal added
        if added or not (
            coordinator.reads
            or er.async_get(hass).async_get_entity_id(Platform.BINARY_SENSOR, DOMAIN, unique_id)
        ):
            return
        added = True
        add_entities([ProtectConnectionSensor(entry, unique_id)])

    _add()
    entry.async_on_unload(coordinator.async_add_listener(_add))


class ProtectConnectionSensor(CoordinatorEntity[ProtectCoordinator], BinarySensorEntity):
    """Whether UniFi Protect on the console can be reached.

    Off only when it did not answer or answered with an error. A rejected
    login or certificate leaves the state as it was: that says nothing about
    Protect.
    """

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True
    _attr_translation_key = "protect_connection"

    def __init__(self, entry: NetworkConfigEntry, unique_id: str) -> None:
        """Initialize the sensor on the gateway's device."""
        super().__init__(entry.runtime_data.protect)
        self._attr_unique_id = unique_id
        self._attr_device_info = gateway_device_info(
            entry.runtime_data.coordinator.data.gateway, entry.title
        )

    @property
    def is_on(self) -> bool | None:
        """Return whether Protect was reached; None while that is not known."""
        return self.coordinator.connected
