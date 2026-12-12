"""Binary sensors: uplinks online, backup in use, slow links, the internet of each local network."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import NetworkConfigEntry
from .entity import (
    LanNetworkEntity,
    LteEntity,
    NetworkPlusEntity,
    UplinkEntity,
    add_dynamic_entities,
    expected_speed,
    remove_stale_entities,
)
from .model import LanNetwork, LteBackup, NetworkState, Uplink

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
