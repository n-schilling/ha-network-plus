"""Sensors of the gateway, its uplinks, the LTE backup and the alarm's gateway."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from functools import partial
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    Platform,
    UnitOfDensity,
    UnitOfInformation,
    UnitOfRatio,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .air import AirSensor
from .const import CONF_AIR_INTERVAL, DOMAIN, setting
from .coordinator import NetworkConfigEntry
from .entity import (
    LAST_TEST,
    TEST_RESULT,
    AirEntity,
    LteEntity,
    NetworkPlusEntity,
    ProtectEntity,
    add_dynamic_entities,
    add_protect_entities,
)
from .model import EVENT_FAILOVER, EVENT_RESTORED, SOURCE_EXTERNAL, SOURCE_UNIFI, LteBackup
from .protect import AlarmGateway, GatewayTest, ProtectState

# Read-only entities of a coordinator: no limit needed
PARALLEL_UPDATES = 0

# The air quality readings with their device class and unit
AIR_READINGS: dict[str, tuple[SensorDeviceClass | None, str | None]] = {
    "aqi": (SensorDeviceClass.AQI, None),
    "co2": (SensorDeviceClass.CO2, UnitOfRatio.PARTS_PER_MILLION),
    "pm1p0": (SensorDeviceClass.PM1, UnitOfDensity.MICROGRAMS_PER_CUBIC_METER),
    "pm2p5": (SensorDeviceClass.PM25, UnitOfDensity.MICROGRAMS_PER_CUBIC_METER),
    "pm4p0": (SensorDeviceClass.PM4, UnitOfDensity.MICROGRAMS_PER_CUBIC_METER),
    "pm10p0": (SensorDeviceClass.PM10, UnitOfDensity.MICROGRAMS_PER_CUBIC_METER),
    "tvoc": (None, "idx"),
    "voc": (None, "idx"),
    "nox": (None, None),
    "vape": (None, PERCENTAGE),
    "temperature": (SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS),
    "humidity": (SensorDeviceClass.HUMIDITY, PERCENTAGE),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NetworkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors; the uplinks' details, speed tests and drills are on the page."""
    async_add_entities(
        [ActiveUplinkSensor(entry), ActiveUplinkSinceSensor(entry), InternetLatencySensor(entry)]
    )

    def _lte(lte: LteBackup) -> list[SensorEntity]:
        return [
            LteUsagePercentSensor(entry, lte),
            LteUsageSensor(entry, lte),
            LteLimitSensor(entry, lte),
            LteSignalSensor(entry, lte),
        ]

    add_dynamic_entities(entry, async_add_entities, lambda state: state.lte or {}, _lte)

    def _protect(state: ProtectState) -> dict[str, Callable[[], SensorEntity]]:
        wanted: dict[str, Callable[[], SensorEntity]] = {}
        for mac, gateway in state.gateways.items():
            if gateway.has_battery:
                wanted[f"{mac}_battery"] = partial(AlarmGatewayBatterySensor, entry, gateway)
            if gateway.has_lte:
                wanted[f"{mac}_lte_signal"] = partial(AlarmGatewaySignalSensor, entry, gateway)
            if gateway.ident and entry.runtime_data.admin_client is not None:
                wanted[f"{mac}_{TEST_RESULT}"] = partial(TestResultSensor, entry, gateway)
                wanted[f"{mac}_{LAST_TEST}"] = partial(LastTestSensor, entry, gateway)
        for mac, sensor in state.air.items():
            for metric in sensor.readings:
                wanted[f"{mac}_{metric}"] = partial(AirReadingSensor, entry, sensor, metric)
            wanted[f"{mac}_firmware_version"] = partial(AirFirmwareSensor, entry, sensor)
        return wanted

    add_protect_entities(hass, entry, Platform.SENSOR, async_add_entities, _protect)


class ActiveUplinkSensor(NetworkPlusEntity, SensorEntity):
    """The uplink that carries the traffic, by its network group (wan, wan2, …).

    The summary entity of the gateway: its attributes list the uplinks and the
    local networks with the entity that tells the state of each, so a card
    or a dashboard shows them without searching the registry.
    """

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_translation_key = "active_uplink"
    # Names of the household's uplinks and networks: for dashboards, not for
    # the history, the logbook and the backups
    _unrecorded_attributes = frozenset({"uplinks", "networks"})

    def __init__(self, entry: NetworkConfigEntry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "active_uplink")

    async def async_added_to_hass(self) -> None:
        """Write the lists again when one of the integration's entities is registered or renamed."""
        await super().async_added_to_hass()

        @callback
        def _registry_changed(event: Event[er.EventEntityRegistryUpdatedData]) -> None:
            entity_id = event.data["entity_id"]
            if entity_id == self.entity_id or not entity_id.startswith("binary_sensor."):
                return
            # A removed entity is no longer in the registry; the lists drop it then
            registered = er.async_get(self.hass).async_get(entity_id)
            if registered is None or registered.platform == DOMAIN:
                self.async_write_ha_state()

        self.async_on_remove(
            self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, _registry_changed)
        )

    @property
    def options(self) -> list[str]:
        """Return the uplinks the gateway reports."""
        return [key.lower() for key in self.coordinator.data.uplinks]

    @property
    def native_value(self) -> str | None:
        """Return the active uplink."""
        active = self.coordinator.data.active
        return active.lower() if active else None

    def _entity_id(self, key: str) -> str | None:
        """Return the binary sensor with the unique ID ending in ``key``; None while disabled."""
        registry = er.async_get(self.hass)
        mac = self.coordinator.data.gateway.mac
        entity_id = registry.async_get_entity_id(Platform.BINARY_SENSOR, DOMAIN, f"{mac}_{key}")
        registered = registry.async_get(entity_id) if entity_id else None
        return entity_id if registered and not registered.disabled else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the active uplink's name, whether the internet is lost, the uplinks and networks."""
        data = self.coordinator.data
        uplink = data.uplinks.get(data.active) if data.active else None
        return {
            "uplink_name": uplink.name if uplink else None,
            "internet_lost": self.coordinator.config_entry.runtime_data.stability.internet_lost,
            "uplinks": [
                {
                    "key": key.lower(),
                    "name": item.name,
                    "entity_id": self._entity_id(f"online_{key.lower()}"),
                    "preferred": key == data.primary,
                    # No port of the gateway: a cellular backup (LTE, 5G)
                    "cellular": item.port is None,
                }
                for key, item in data.uplinks.items()
            ],
            "networks": [
                {
                    "name": network.name,
                    "entity_id": self._entity_id(f"network_internet_{network.id}"),
                }
                for network in (data.networks or {}).values()
            ],
        }


class ActiveUplinkSinceSensor(NetworkPlusEntity, SensorEntity):
    """Since when the active uplink carries the traffic: the last failover or return.

    The later of the last switch in the history, which survives a restart of
    Home Assistant, and the last switch to or from a cellular backup as the
    gateway reports it, which also knows a switch Home Assistant missed.
    Unknown while neither knows one.
    """

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_translation_key = "active_uplink_since"

    def __init__(self, entry: NetworkConfigEntry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "active_uplink_since")
        self._history = entry.runtime_data.history

    @property
    def native_value(self) -> datetime | None:
        """Return the time of the last switch."""
        times = [
            at
            for event in self._history.events
            if event.get("type") in (EVENT_FAILOVER, EVENT_RESTORED)
            and (at := dt_util.parse_datetime(str(event.get("at")))) is not None
        ]
        if (transition := self.coordinator.data.last_transition) is not None:
            times.append(transition)
        return max(times, default=None)


class InternetLatencySensor(NetworkPlusEntity, SensorEntity):
    """Latency on the uplink that carries the traffic, sampled every minute.

    One series across failovers: a threshold helper or an automation decides
    from here when the internet is too slow, not only which uplink is active.
    """

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MILLISECONDS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "internet_latency"

    def __init__(self, entry: NetworkConfigEntry) -> None:
        """Initialize the sensor."""
        super().__init__(entry, "internet_latency")

    @property
    def native_value(self) -> int | None:
        """Return the latency."""
        return self.coordinator.data.latency

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        """Return the uplink the latency was measured on."""
        active = self.coordinator.data.active
        return {"uplink": active.lower() if active else None}


class LteUsagePercentSensor(LteEntity, SensorEntity):
    """How much of the LTE data plan is used this billing period.

    With a billing day other than the 1st, the attribute ``month_percent``
    is the share the console counts for the calendar month, which its own
    warning and data limits go by.
    """

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    _attr_translation_key = "lte_usage_percent"

    def __init__(self, entry: NetworkConfigEntry, lte: LteBackup) -> None:
        """Initialize the sensor."""
        super().__init__(entry, lte, "usage_percent")

    @property
    def native_value(self) -> float | None:
        """Return the share; None without a data plan limit."""
        lte = self.lte
        return lte.usage_percent if lte else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the console's share of the calendar month, with a billing day only.

        With another entity set for the usage: where the share comes from.
        """
        lte = self.lte
        attributes: dict[str, Any] = {}
        if self.coordinator.lte_billing_day != 1:
            attributes["month_percent"] = lte.month_percent if lte else None
        if self.coordinator.lte_external:
            attributes["source"] = lte.source if lte else None
        return attributes or None


class LteUsageSensor(LteEntity, SensorEntity):
    """LTE data used this billing period.

    With the billing day on the 1st this is the console's monthly counter. The
    console resets it at its own month boundary; with ``TOTAL_INCREASING`` the
    statistics take that drop as the reset instead of a guessed ``last_reset``.

    With another billing day the integration sums the period up from the
    console's reports and knows when it started: ``TOTAL`` with the period's
    start as ``last_reset``.

    Either way a console value that drops a little within the month or
    period (an object the console sent a little behind the one before) keeps
    the last value; see ``model.hold_lte_counters``.

    With another entity set for the usage (the provider's count), its value
    while usable, else the console's. Switching between the two may step
    back, so then also ``TOTAL`` with the period's start as ``last_reset``.
    """

    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_native_unit_of_measurement = UnitOfInformation.BYTES
    _attr_suggested_unit_of_measurement = UnitOfInformation.GIGABYTES
    _attr_suggested_display_precision = 2
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_translation_key = "lte_usage"

    def __init__(self, entry: NetworkConfigEntry, lte: LteBackup) -> None:
        """Initialize the sensor."""
        super().__init__(entry, lte, "usage")
        coordinator = entry.runtime_data.coordinator
        self._billing_period = coordinator.lte_billing_day != 1
        self._total = self._billing_period or coordinator.lte_external
        if self._total:
            self._attr_state_class = SensorStateClass.TOTAL

    @property
    def native_value(self) -> int | None:
        """Return the bytes used."""
        lte = self.lte
        return lte.plan_bytes if lte else None

    @property
    def last_reset(self) -> datetime | None:
        """Return when the billing period started; with a billing day or another entity only."""
        return self.coordinator.lte_period_start if self._total else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the console's monthly counter, with a billing day only.

        With another entity set for the usage: where the value comes from,
        what the console counts, when the entity reported and why its value
        is not taken.
        """
        lte = self.lte
        attributes: dict[str, Any] = {}
        if self._billing_period:
            attributes["month_bytes"] = lte.usage_bytes if lte else None
        if self.coordinator.lte_external:
            external = lte.external if lte else None
            attributes.update(
                source=lte.source if lte else None,
                console_bytes=lte.console_plan_bytes if lte else None,
                external_reported_at=external.reported_at if external else None,
                external_problem=external.problem if external else None,
            )
        return attributes or None


class LteLimitSensor(LteEntity, SensorEntity):
    """The size of the LTE data plan.

    The data limit set in UniFi Network, or the size another entity reports
    while the usage is taken from it as well.
    """

    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = UnitOfInformation.BYTES
    _attr_suggested_unit_of_measurement = UnitOfInformation.GIGABYTES
    _attr_suggested_display_precision = 1
    _attr_translation_key = "lte_limit"

    def __init__(self, entry: NetworkConfigEntry, lte: LteBackup) -> None:
        """Initialize the sensor."""
        super().__init__(entry, lte, "limit")

    @property
    def native_value(self) -> int | None:
        """Return the limit; None if none is set."""
        lte = self.lte
        return lte.plan_limit if lte else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the warning limit; with another entity set, where the size comes from."""
        lte = self.lte
        attributes: dict[str, Any] = {"warning_bytes": lte.plan_warning if lte else None}
        if self.coordinator.lte_external:
            attributes["source"] = (
                (SOURCE_EXTERNAL if lte.external_total is not None else SOURCE_UNIFI)
                if lte
                else None
            )
        return attributes


class LteSignalSensor(LteEntity, SensorEntity):
    """Signal strength of the LTE device."""

    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "lte_signal"

    def __init__(self, entry: NetworkConfigEntry, lte: LteBackup) -> None:
        """Initialize the sensor."""
        super().__init__(entry, lte, "signal")

    @property
    def native_value(self) -> int | None:
        """Return the RSSI."""
        lte = self.lte
        return lte.rssi if lte else None

    @property
    def extra_state_attributes(self) -> dict[str, int | None]:
        """Return the RSRP."""
        lte = self.lte
        return {"rsrp": lte.rsrp if lte else None}


class AlarmGatewayBatterySensor(ProtectEntity[AlarmGateway], SensorEntity):
    """Charge of the battery that carries the alarm's gateway through a power cut."""

    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry: NetworkConfigEntry, gateway: AlarmGateway) -> None:
        """Initialize the sensor."""
        super().__init__(entry, gateway, "battery")

    @property
    def native_value(self) -> int | None:
        """Return the charge."""
        gateway = self.device
        return gateway.battery if gateway else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return whether the battery charges and what powers the gateway."""
        gateway = self.device
        return {
            "charging": gateway.charging if gateway else None,
            "power_source": gateway.power_source if gateway else None,
        }


class AlarmGatewaySignalSensor(ProtectEntity[AlarmGateway], SensorEntity):
    """Signal power (RSRP) of the modem that carries the alarm when the internet is down."""

    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "lte_signal"

    def __init__(self, entry: NetworkConfigEntry, gateway: AlarmGateway) -> None:
        """Initialize the sensor."""
        super().__init__(entry, gateway, "lte_signal")

    @property
    def native_value(self) -> int | None:
        """Return the RSRP."""
        gateway = self.device
        return gateway.rsrp if gateway else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the signal in percent, as Protect has it."""
        gateway = self.device
        return {"percent": gateway.signal if gateway else None}


class GatewayTestEntity(ProtectEntity[AlarmGateway], SensorEntity):
    """What the last test of an alarm gateway told; unknown before the first one from here."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def test(self) -> GatewayTest | None:
        """Return the last test."""
        return self.coordinator.gateway_tests.get(self.device_mac)


class TestResultSensor(GatewayTestEntity):
    """Whether the last test of the gateway's battery and modem passed."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_translation_key = TEST_RESULT

    def __init__(self, entry: NetworkConfigEntry, gateway: AlarmGateway) -> None:
        """Initialize the sensor."""
        super().__init__(entry, gateway, TEST_RESULT)
        self._attr_options = ["passed", "failed"]

    @property
    def native_value(self) -> str | None:
        """Return the result."""
        if (test := self.test) is None:
            return None
        return "passed" if test.passed else "failed"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the reasons in Protect's own words."""
        test = self.test
        return {
            "battery_reason": test.battery_reason if test else None,
            "lte_reason": test.lte_reason if test else None,
            "lte_state": test.lte_state if test else None,
        }


class LastTestSensor(GatewayTestEntity):
    """When the gateway was last tested from Home Assistant."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_translation_key = LAST_TEST

    def __init__(self, entry: NetworkConfigEntry, gateway: AlarmGateway) -> None:
        """Initialize the sensor."""
        super().__init__(entry, gateway, LAST_TEST)

    @property
    def native_value(self) -> datetime | None:
        """Return the time of the test."""
        test = self.test
        return test.at if test else None


class AirReadingSensor(AirEntity, SensorEntity):
    """A reading of an UP-AirQuality sensor, with Protect's rating as attribute.

    Protect sends some readings every few seconds. A new value is taken at most
    once per interval of the settings, and the newest one follows when it has
    passed. A reading that ends, its rating and the availability show at once.
    """

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry: NetworkConfigEntry, sensor: AirSensor, metric: str) -> None:
        """Initialize the sensor of ``metric``."""
        super().__init__(entry, sensor, metric)
        self._metric = metric
        self._attr_device_class, self._attr_native_unit_of_measurement = AIR_READINGS[metric]
        self._pause: CALLBACK_TYPE | None = None
        self._take()

    @callback
    def _take(self) -> None:
        """Take the value over, unless the last one is too recent."""
        device = self.device
        reading = device.readings.get(self._metric) if device else None
        value = reading.value if reading else None
        self._attr_extra_state_attributes = {"status": reading.status if reading else None}
        if value is None or self._attr_native_value is None or self._pause is None:
            changed = value != self._attr_native_value
            self._attr_native_value = value
            if changed and value is not None and self.hass is not None:
                self._start_pause()

    @callback
    def _start_pause(self) -> None:
        self._end_pause()
        if seconds := setting(self.coordinator.config_entry.options, CONF_AIR_INTERVAL):
            self._pause = async_call_later(self.hass, seconds, self._after_pause)

    @callback
    def _end_pause(self) -> None:
        if self._pause is not None:
            self._pause()
            self._pause = None

    @callback
    def _after_pause(self, _now: datetime) -> None:
        self._pause = None
        self._take()
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Take the new value over."""
        self._take()
        super()._handle_coordinator_update()

    async def async_will_remove_from_hass(self) -> None:
        """Stop waiting for the next value."""
        self._end_pause()


class AirFirmwareSensor(AirEntity, SensorEntity):
    """The installed firmware of an UP-AirQuality sensor."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: NetworkConfigEntry, sensor: AirSensor) -> None:
        """Initialize the sensor."""
        super().__init__(entry, sensor, "firmware_version")

    @property
    def native_value(self) -> str | None:
        """Return the version."""
        return device.version if (device := self.device) else None
