"""Sensors for SMHI Local – current fields + derived forecast helpers."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ENABLE_ICE,
    CONF_ENABLE_WATER,
    CONF_NAME,
    CONF_WATER_SOURCE,
    DATA_STATUS_CURRENT,
    DATA_STATUS_NONE,
    DATA_STATUS_SENSOR_TYPES,
    DATA_STATUS_STALE,
    DEFAULT_NAME,
    DERIVED_SENSOR_TYPES,
    DISABLED_VALUE,
    DOMAIN,
    FIRE_SENSOR_TYPES,
    ICE_SENSOR_TYPES,
    META_SENSOR_TYPES,
    SENSOR_TYPES,
    WARNING_SENSOR_TYPES,
    WATER_SENSOR_TYPES,
    WATER_SOURCE_OFF,
)
from .coordinator import SmhiLocalCoordinator

PARALLEL_UPDATES = 0

_DEVICE_CLASS_MAP = {
    "temperature": SensorDeviceClass.TEMPERATURE,
    "humidity": SensorDeviceClass.HUMIDITY,
    "pressure": SensorDeviceClass.ATMOSPHERIC_PRESSURE,
    "wind_speed": SensorDeviceClass.WIND_SPEED,
    "distance": SensorDeviceClass.DISTANCE,
    "precipitation_intensity": SensorDeviceClass.PRECIPITATION_INTENSITY,
    "precipitation": SensorDeviceClass.PRECIPITATION,
    "timestamp": SensorDeviceClass.TIMESTAMP,
    "duration": getattr(SensorDeviceClass, "DURATION", None),
}

_STATE_CLASS_MAP = {
    "measurement": SensorStateClass.MEASUREMENT,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up SMHI sensors from a config entry."""
    coordinator: SmhiLocalCoordinator = entry.runtime_data
    name = entry.data.get(CONF_NAME, DEFAULT_NAME)
    entities: list[SensorEntity] = [
        SmhiFieldSensor(coordinator, entry, name, desc) for desc in SENSOR_TYPES
    ]
    entities.extend(
        SmhiDerivedSensor(coordinator, entry, name, desc)
        for desc in DERIVED_SENSOR_TYPES
    )
    entities.extend(
        SmhiMetaSensor(coordinator, entry, name, desc) for desc in META_SENSOR_TYPES
    )
    entities.extend(
        SmhiFireSensor(coordinator, entry, name, desc) for desc in FIRE_SENSOR_TYPES
    )
    entities.extend(
        SmhiWarningSensor(coordinator, entry, name, desc)
        for desc in WARNING_SENSOR_TYPES
    )
    # Create water/ice sensors when enabled, or when they already exist in the
    # entity registry (feature was enabled before). This avoids orphaned UI
    # entities when a previously enabled feature is turned off.
    ent_reg = er.async_get(hass)
    water_enabled = bool(entry.options.get(CONF_ENABLE_WATER, False)) and entry.options.get(CONF_WATER_SOURCE) != WATER_SOURCE_OFF
    for desc in WATER_SENSOR_TYPES:
        uid = f"{entry.entry_id}_water_{desc['key']}"
        if water_enabled or ent_reg.async_get_entity_id("sensor", DOMAIN, uid):
            entities.append(SmhiWaterSensor(coordinator, entry, name, desc))

    ice_enabled = bool(entry.options.get(CONF_ENABLE_ICE, False))
    for desc in ICE_SENSOR_TYPES:
        uid = f"{entry.entry_id}_ice_{desc['key']}"
        if ice_enabled or ent_reg.async_get_entity_id("sensor", DOMAIN, uid):
            entities.append(SmhiIceSensor(coordinator, entry, name, desc))
    entities.extend(
        SmhiStatusSensor(coordinator, entry, name, desc)
        for desc in DATA_STATUS_SENSOR_TYPES
    )
    entities.append(SmhiCurrentSensor(coordinator, entry, name))
    async_add_entities(entities)


class SmhiEntity(CoordinatorEntity[SmhiLocalCoordinator]):
    """Base entity: hide stale cached data, keep the status sensor available."""

    _attr_has_entity_name = True

    @property
    def available(self) -> bool:
        return super().available and not self.coordinator.data_is_stale


def _device_info(entry: ConfigEntry, device_name: str) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=device_name,
        manufacturer="Rasmus",
        model="SMHI SNOW1g · lokal prognos",
        entry_type=DeviceEntryType.SERVICE,
        configuration_url="https://opendata.smhi.se",
    )


class SmhiFieldSensor(SmhiEntity, SensorEntity):
    """Single field from nearest SMHI timeSeries point."""

    def __init__(
        self,
        coordinator: SmhiLocalCoordinator,
        entry: ConfigEntry,
        device_name: str,
        desc: dict[str, Any],
    ) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._key = desc["key"]
        self._attr_unique_id = f"{entry.entry_id}_{self._key}"
        self._attr_native_unit_of_measurement = desc.get("unit")
        self._attr_translation_key = self._key
        dc = desc.get("device_class")
        self._attr_device_class = _DEVICE_CLASS_MAP.get(dc) if dc else None
        sc = desc.get("state_class")
        self._attr_state_class = _STATE_CLASS_MAP.get(sc) if sc else None
        self._attr_device_info = _device_info(entry, device_name)

    @property
    def native_value(self) -> float | int | str | None:
        """Return field value."""
        bundle = self.coordinator.current_bundle()
        if not bundle or self._key not in bundle:
            return None
        val = bundle[self._key]
        if self._key in ("condition", "condition_sv", "cloud_type", "wind_direction_sv"):
            return val
        if self._key in ("symbol_code",):
            try:
                return int(val)
            except (TypeError, ValueError):
                return val
        try:
            return round(float(val), 1)
        except (TypeError, ValueError):
            return val

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Degrees for wind direction, source flag for cloud altitudes."""
        bundle = self.coordinator.current_bundle()
        if self._key == "wind_direction_sv":
            deg = bundle.get("wind_from_direction")
            try:
                return {"degrees": round(float(deg), 1)} if deg is not None else {}
            except (TypeError, ValueError):
                return {}
        if self._key in ("cloud_base_altitude", "cloud_top_altitude"):
            return {
                "estimated": bool(bundle.get(f"{self._key}_estimated")),
                "source": bundle.get("cloud_altitude_source"),
            }
        return {}


class SmhiDerivedSensor(SmhiEntity, SensorEntity):
    """Sensor derived by scanning the full forecast series."""

    def __init__(
        self,
        coordinator: SmhiLocalCoordinator,
        entry: ConfigEntry,
        device_name: str,
        desc: dict[str, Any],
    ) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._key = desc["key"]
        self._attr_unique_id = f"{entry.entry_id}_{self._key}"
        self._attr_native_unit_of_measurement = desc.get("unit")
        self._attr_translation_key = self._key
        dc = desc.get("device_class")
        self._attr_device_class = _DEVICE_CLASS_MAP.get(dc) if dc else None
        sc = desc.get("state_class")
        self._attr_state_class = _STATE_CLASS_MAP.get(sc) if sc else None
        self._attr_device_info = _device_info(entry, device_name)

    @property
    def native_value(self):
        """Return derived value."""
        bundle = self.coordinator.derived_bundle()
        val = bundle.get(self._key)
        if val is None:
            return None
        if self._key in ("next_precip_time_iso", "next_bad_visibility_time_iso"):
            return dt_util.parse_datetime(str(val))
        if self._key in ("thunder_risk_text", "next_precip_type", "next_bad_visibility", "next_precip_time", "next_snow_share"):
            return val
        if isinstance(val, float):
            if self._key == "sunshine_hours_today":
                return round(val, 1)
            return round(val, 2)
        return val

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Extra context for next-event sensors."""
        if self._key == "next_precip_type":
            b = self.coordinator.derived_bundle()
            return {
                "amount_mm_h": b.get("next_precip_amount"),
                "time": b.get("next_precip_time"),
                "snow_share": b.get("next_snow_share"),
            }
        if self._key == "next_bad_visibility":
            b = self.coordinator.derived_bundle()
            return {"time": b.get("next_bad_visibility_time")}
        if self._key == "sunshine_hours_today":
            b = self.coordinator.derived_bundle()
            attrs = {
                "daylight_hours_today": b.get("sunshine_daylight_hours_today"),
                "source": b.get("sunshine_source"),
                "method": "SMHI STRÅNG (observerade soltimmar) + molnuppskattning för resterande dag (snow1g)",
            }
            if b.get("sunshine_observed_hours") is not None:
                attrs["observed_hours"] = b.get("sunshine_observed_hours")
            if b.get("sunshine_forecast_remaining_hours") is not None:
                attrs["forecast_remaining_hours"] = b.get("sunshine_forecast_remaining_hours")
            if b.get("sunshine_strang_last_hour") is not None:
                attrs["strang_last_hour"] = b.get("sunshine_strang_last_hour")
            return attrs
        return {}


class SmhiCurrentSensor(SmhiEntity, SensorEntity):
    """Summary sensor: state = symbol_code, attributes = all current fields."""

    _attr_translation_key = "current"

    def __init__(
        self,
        coordinator: SmhiLocalCoordinator,
        entry: ConfigEntry,
        device_name: str,
    ) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_current"
        self._attr_device_info = _device_info(entry, device_name)

    @property
    def native_value(self) -> int | str | None:
        """Symbol code."""
        bundle = self.coordinator.current_bundle()
        if not bundle:
            return None
        return bundle.get("symbol_code")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """All current + key derived fields."""
        bundle = self.coordinator.current_bundle()
        derived = self.coordinator.derived_bundle()
        if not bundle:
            return {}
        return {
            "time": bundle.get("time"),
            "temperature": bundle.get("air_temperature"),
            "humidity": bundle.get("relative_humidity"),
            "pressure": bundle.get("air_pressure_at_mean_sea_level"),
            "wind_speed": bundle.get("wind_speed"),
            "wind_bearing": bundle.get("wind_from_direction"),
            "wind_gust": bundle.get("wind_speed_of_gust"),
            "visibility": bundle.get("visibility_in_air"),
            "precipitation": bundle.get("precipitation_amount_mean"),
            "precipitation_probability": bundle.get("probability_of_precipitation"),
            "condition": bundle.get("condition"),
            "symbol_code": bundle.get("symbol_code"),
            "feels_like": bundle.get("feels_like"),
            "thunder_risk_12h": derived.get("thunder_risk_12h"),
            "precip_next_12h": derived.get("precip_next_12h"),
            "next_precip_type": derived.get("next_precip_type"),
            "next_precip_time": derived.get("next_precip_time"),
        }



class SmhiMetaSensor(SmhiEntity, SensorEntity):
    """Forecast metadata (created time, grid point)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: SmhiLocalCoordinator,
        entry: ConfigEntry,
        device_name: str,
        desc: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._key = desc["key"]
        self._attr_unique_id = f"{entry.entry_id}_{self._key}"
        self._attr_translation_key = self._key
        self._attr_device_info = _device_info(entry, device_name)

    @property
    def native_value(self) -> str | None:
        return self.coordinator.meta_bundle().get(self._key)


class SmhiFireSensor(SmhiEntity, SensorEntity):
    """Fire weather index sensors (fwif1g daily)."""

    def __init__(
        self,
        coordinator: SmhiLocalCoordinator,
        entry: ConfigEntry,
        device_name: str,
        desc: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._key = desc["key"]
        self._attr_unique_id = f"{entry.entry_id}_fire_{self._key}"
        self._attr_native_unit_of_measurement = desc.get("unit")
        self._attr_translation_key = self._key
        sc = desc.get("state_class")
        self._attr_state_class = _STATE_CLASS_MAP.get(sc) if sc else None
        self._attr_device_info = _device_info(entry, device_name)

    @property
    def native_value(self) -> float | int | str | None:
        bundle = self.coordinator.fire_bundle()
        val = bundle.get(self._key)
        if val is None:
            return None
        if self._key in ("fwi_index_sv", "grassfire_sv"):
            return val
        try:
            f = float(val)
            if f in (9999.0, -9999.0):
                return None
            return round(f, 2) if not f.is_integer() else int(f)
        except (TypeError, ValueError):
            return val


class SmhiWarningSensor(SmhiEntity, SensorEntity):
    """IBWW weather warnings summary."""

    def __init__(
        self,
        coordinator: SmhiLocalCoordinator,
        entry: ConfigEntry,
        device_name: str,
        desc: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._key = desc["key"]
        self._attr_unique_id = f"{entry.entry_id}_warn_{self._key}"
        self._attr_translation_key = self._key
        sc = desc.get("state_class")
        self._attr_state_class = _STATE_CLASS_MAP.get(sc) if sc else None
        self._attr_device_info = _device_info(entry, device_name)

    @property
    def native_value(self) -> str | int | None:
        bundle = self.coordinator.warnings_bundle()
        return bundle.get(self._key)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self._key != "warnings_summary":
            return None
        bundle = self.coordinator.warnings_bundle()
        return {
            "warnings": bundle.get("warnings_list") or [],
            "warnings_total": bundle.get("warnings_total", bundle.get("warnings_count", 0)),
            "warnings_truncated": bool(bundle.get("warnings_list_truncated")),
        }


class SmhiWaterSensor(SmhiEntity, SensorEntity):
    """Optional hydro/ocean observation sensors."""

    def __init__(
        self,
        coordinator: SmhiLocalCoordinator,
        entry: ConfigEntry,
        device_name: str,
        desc: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._key = desc["key"]
        self._unit = desc.get("unit")
        self._state_class_cfg = desc.get("state_class")
        dc = desc.get("device_class")
        self._device_class = _DEVICE_CLASS_MAP.get(dc) if dc else None
        self._attr_unique_id = f"{entry.entry_id}_water_{self._key}"
        self._attr_translation_key = self._key
        # Do NOT set _attr_device_class – property clears it for text states
        self._attr_device_info = _device_info(entry, device_name)

    def _water_enabled(self) -> bool:
        opts = self._entry.options
        if not bool(opts.get(CONF_ENABLE_WATER, False)):
            return False
        return opts.get(CONF_WATER_SOURCE) != WATER_SOURCE_OFF

    @property
    def available(self) -> bool:
        # Keep previously-created entities available when disabled so they show a
        # clear translated disabled state instead of becoming orphaned/broken in UI.
        if not self._water_enabled():
            return True
        return super().available

    @property
    def native_value(self) -> float | int | str | None:
        if not self._water_enabled():
            return DISABLED_VALUE
        bundle = self.coordinator.water_bundle()
        if not bundle:
            return None
        val = bundle.get(self._key)
        if val is None:
            return None
        if self._key == "water_station":
            return val
        try:
            f = float(val)
            return round(f, 2) if not float(f).is_integer() else int(f)
        except (TypeError, ValueError):
            return val

    @property
    def device_class(self):
        if not self._water_enabled() or self._key == "water_station":
            return None
        return self._device_class

    @property
    def state_class(self):
        if not self._water_enabled() or self._key == "water_station":
            return None
        return (
            _STATE_CLASS_MAP.get(self._state_class_cfg)
            if self._state_class_cfg
            else None
        )

    @property
    def native_unit_of_measurement(self) -> str | None:
        if not self._water_enabled() or self._key == "water_station":
            return None
        return self._unit

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if not self._water_enabled():
            return {"enabled": False, "status": DISABLED_VALUE}
        bundle = self.coordinator.water_bundle()
        if not bundle:
            return {"enabled": True}
        return {
            "enabled": True,
            "station": bundle.get("water_station"),
            "station_id": bundle.get("water_station_id"),
            "source": bundle.get("water_source_label"),
        }


class SmhiIceSensor(SmhiEntity, SensorEntity):
    """Optional ice observation sensors (hydroobs, seasonal)."""

    def __init__(
        self,
        coordinator: SmhiLocalCoordinator,
        entry: ConfigEntry,
        device_name: str,
        desc: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._key = desc["key"]
        self._unit = desc.get("unit")
        self._state_class_cfg = desc.get("state_class")
        dc = desc.get("device_class")
        self._device_class = _DEVICE_CLASS_MAP.get(dc) if dc else None
        self._attr_unique_id = f"{entry.entry_id}_ice_{self._key}"
        self._attr_translation_key = self._key
        self._attr_device_info = _device_info(entry, device_name)

    def _ice_enabled(self) -> bool:
        return bool(self._entry.options.get(CONF_ENABLE_ICE, False))

    @property
    def available(self) -> bool:
        # Keep previously-created entities available when disabled so they show a
        # clear translated disabled state instead of becoming orphaned/broken in UI.
        if not self._ice_enabled():
            return True
        return super().available

    @property
    def native_value(self) -> float | int | str | None:
        if not self._ice_enabled():
            return DISABLED_VALUE
        bundle = self.coordinator.ice_bundle()
        if not bundle:
            return None
        val = bundle.get(self._key)
        if val is None:
            return None
        if self._key in ("ice_station", "ice_observed_at", "ice_status"):
            return val
        try:
            f = float(val)
            return round(f, 1) if not float(f).is_integer() else int(f)
        except (TypeError, ValueError):
            return val

    @property
    def device_class(self):
        if not self._ice_enabled() or self._key in ("ice_station", "ice_observed_at", "ice_status"):
            return None
        return self._device_class

    @property
    def state_class(self):
        if not self._ice_enabled() or self._key in ("ice_station", "ice_observed_at", "ice_status"):
            return None
        return (
            _STATE_CLASS_MAP.get(self._state_class_cfg)
            if self._state_class_cfg
            else None
        )

    @property
    def native_unit_of_measurement(self) -> str | None:
        if not self._ice_enabled() or self._key in ("ice_station", "ice_observed_at", "ice_status"):
            return None
        return self._unit

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if not self._ice_enabled():
            return {"enabled": False, "status": DISABLED_VALUE}
        bundle = self.coordinator.ice_bundle()
        if not bundle:
            return {"enabled": True}
        return {
            "enabled": True,
            "station": bundle.get("ice_station"),
            "station_id": bundle.get("ice_station_id"),
            "status": bundle.get("ice_status"),
            "observed_at": bundle.get("ice_observed_at"),
        }


class SmhiStatusSensor(CoordinatorEntity[SmhiLocalCoordinator], SensorEntity):
    """Data freshness sensor – stays available even when data is stale.

    ``fetched_at`` is the last poll; ``last_success_at`` is the last time the
    forecast itself was actually fetched successfully.
    """

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [DATA_STATUS_CURRENT, DATA_STATUS_STALE, DATA_STATUS_NONE]

    def __init__(
        self,
        coordinator: SmhiLocalCoordinator,
        entry: ConfigEntry,
        device_name: str,
        desc: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._key = desc["key"]
        self._attr_unique_id = f"{entry.entry_id}_{self._key}"
        self._attr_translation_key = self._key
        self._attr_device_info = _device_info(entry, device_name)

    @property
    def native_value(self) -> str | None:
        return self.coordinator.status_bundle().get("data_status")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        bundle = self.coordinator.status_bundle()
        return {
            "last_success_at": bundle.get("data_status_last_success"),
            "last_success_at_iso": bundle.get("data_status_last_success_iso"),
            "fetched_at": bundle.get("data_status_fetched_at"),
            "fetched_at_iso": bundle.get("data_status_fetched_at_iso"),
            "age_minutes": bundle.get("data_status_age_minutes"),
            "ttl_minutes": bundle.get("data_status_ttl_minutes"),
        }
