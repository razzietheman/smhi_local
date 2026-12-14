"""Tests for sensor setup and derived sensor attributes."""
from __future__ import annotations

from types import SimpleNamespace

from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.smhi_local.const import (
    CONF_ENABLE_ICE,
    CONF_ENABLE_WATER,
    CONF_NAME,
    CONF_WATER_SOURCE,
    DATA_STATUS_SENSOR_TYPES,
    DERIVED_SENSOR_TYPES,
    DOMAIN,
    FIRE_SENSOR_TYPES,
    ICE_SENSOR_TYPES,
    META_SENSOR_TYPES,
    SENSOR_TYPES,
    WARNING_SENSOR_TYPES,
    WATER_SENSOR_TYPES,
    WATER_SOURCE_HYDRO,
    WATER_SOURCE_OFF,
)
from custom_components.smhi_local.sensor import (
    SmhiCurrentSensor,
    SmhiDerivedSensor,
    SmhiFieldSensor,
    SmhiFireSensor,
    SmhiIceSensor,
    SmhiMetaSensor,
    SmhiStatusSensor,
    SmhiWarningSensor,
    SmhiWaterSensor,
    async_setup_entry,
)


class _Coord:
    """Minimal coordinator stub for setup/attribute tests."""

    def __init__(self):
        self.data = {"timeSeries": []}

    def derived_bundle(self):
        return {}


def _make_entry(*, water_enabled: bool, water_source: str, ice_enabled: bool) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={CONF_NAME: "SMHI Test"},
        options={
            CONF_ENABLE_WATER: water_enabled,
            CONF_WATER_SOURCE: water_source,
            CONF_ENABLE_ICE: ice_enabled,
        },
        title="SMHI Test",
    )


async def _setup_and_collect(hass, entry: MockConfigEntry):
    entry.add_to_hass(hass)
    entry.runtime_data = _Coord()
    added: list = []

    def _add_entities(entities):
        added.extend(entities)

    await async_setup_entry(hass, entry, _add_entities)
    return added


def _expected_base_count() -> int:
    return (
        len(SENSOR_TYPES)
        + len(DERIVED_SENSOR_TYPES)
        + len(META_SENSOR_TYPES)
        + len(FIRE_SENSOR_TYPES)
        + len(WARNING_SENSOR_TYPES)
        + len(DATA_STATUS_SENSOR_TYPES)
        + 1  # SmhiCurrentSensor
    )


async def test_sensor_setup_all_types_without_optional_features(hass):
    """New install with water/ice off should not create optional observation sensors."""
    entry = _make_entry(water_enabled=False, water_source=WATER_SOURCE_OFF, ice_enabled=False)
    entities = await _setup_and_collect(hass, entry)

    assert len(entities) == _expected_base_count()
    assert sum(isinstance(e, SmhiFieldSensor) for e in entities) == len(SENSOR_TYPES)
    assert sum(isinstance(e, SmhiDerivedSensor) for e in entities) == len(DERIVED_SENSOR_TYPES)
    assert sum(isinstance(e, SmhiMetaSensor) for e in entities) == len(META_SENSOR_TYPES)
    assert sum(isinstance(e, SmhiFireSensor) for e in entities) == len(FIRE_SENSOR_TYPES)
    assert sum(isinstance(e, SmhiWarningSensor) for e in entities) == len(WARNING_SENSOR_TYPES)
    assert sum(isinstance(e, SmhiStatusSensor) for e in entities) == len(DATA_STATUS_SENSOR_TYPES)
    assert sum(isinstance(e, SmhiCurrentSensor) for e in entities) == 1
    assert not any(isinstance(e, SmhiWaterSensor) for e in entities)
    assert not any(isinstance(e, SmhiIceSensor) for e in entities)


async def test_sensor_setup_creates_water_and_ice_when_enabled(hass):
    """Enabled water/ice features should create their sensors."""
    entry = _make_entry(water_enabled=True, water_source=WATER_SOURCE_HYDRO, ice_enabled=True)
    entities = await _setup_and_collect(hass, entry)

    assert len(entities) == _expected_base_count() + len(WATER_SENSOR_TYPES) + len(ICE_SENSOR_TYPES)
    assert sum(isinstance(e, SmhiWaterSensor) for e in entities) == len(WATER_SENSOR_TYPES)
    assert sum(isinstance(e, SmhiIceSensor) for e in entities) == len(ICE_SENSOR_TYPES)

    water_ids = {e.unique_id for e in entities if isinstance(e, SmhiWaterSensor)}
    ice_ids = {e.unique_id for e in entities if isinstance(e, SmhiIceSensor)}
    assert water_ids == {f"{entry.entry_id}_water_{d['key']}" for d in WATER_SENSOR_TYPES}
    assert ice_ids == {f"{entry.entry_id}_ice_{d['key']}" for d in ICE_SENSOR_TYPES}


async def test_sensor_setup_retains_existing_optional_entities_when_disabled(hass):
    """Previously created water/ice entities should be kept when feature is turned off."""
    entry = _make_entry(water_enabled=False, water_source=WATER_SOURCE_OFF, ice_enabled=False)
    entry.add_to_hass(hass)

    ent_reg = er.async_get(hass)
    # Pre-create one water and one ice entity in registry (simulates previously enabled feature).
    water_desc = WATER_SENSOR_TYPES[0]
    ice_desc = ICE_SENSOR_TYPES[0]
    ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_water_{water_desc['key']}",
        suggested_object_id="smhi_test_old_water",
        config_entry=entry,
    )
    ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_ice_{ice_desc['key']}",
        suggested_object_id="smhi_test_old_ice",
        config_entry=entry,
    )

    entry.runtime_data = _Coord()
    added: list = []

    def _add_entities(entities):
        added.extend(entities)

    await async_setup_entry(hass, entry, _add_entities)

    water_entities = [e for e in added if isinstance(e, SmhiWaterSensor)]
    ice_entities = [e for e in added if isinstance(e, SmhiIceSensor)]
    assert [e.unique_id for e in water_entities] == [f"{entry.entry_id}_water_{water_desc['key']}"]
    assert [e.unique_id for e in ice_entities] == [f"{entry.entry_id}_ice_{ice_desc['key']}"]
    # Other optional sensors without registry entries are still not created.
    assert len(water_entities) == 1
    assert len(ice_entities) == 1


def test_derived_sensor_extra_state_attributes_for_next_precip():
    sensor = object.__new__(SmhiDerivedSensor)
    sensor._key = "next_precip_type"
    sensor.coordinator = SimpleNamespace(
        derived_bundle=lambda: {
            "next_precip_amount": 0.4,
            "next_precip_time": "18:00",
            "next_snow_share": "mest snö",
        }
    )

    assert sensor.extra_state_attributes == {
        "amount_mm_h": 0.4,
        "time": "18:00",
        "snow_share": "mest snö",
    }


def test_derived_sensor_extra_state_attributes_for_bad_visibility_and_default():
    sensor = object.__new__(SmhiDerivedSensor)
    sensor._key = "next_bad_visibility"
    sensor.coordinator = SimpleNamespace(derived_bundle=lambda: {"next_bad_visibility_time": "05:30"})
    assert sensor.extra_state_attributes == {"time": "05:30"}

    sensor._key = "something_else"
    assert sensor.extra_state_attributes == {}


def test_derived_sensor_extra_state_attributes_for_sunshine_hours_today():
    sensor = object.__new__(SmhiDerivedSensor)
    sensor._key = "sunshine_hours_today"

    # Fallback: tracking_started comes from coordinator.data sunshine_history.
    sensor.coordinator = SimpleNamespace(
        derived_bundle=lambda: {
            "sunshine_daylight_hours_today": 12.3,
            "sunshine_source": "strang+forecast",
            "sunshine_observed_hours": 4.5,
            "sunshine_forecast_remaining_hours": 1.2,
            "sunshine_strang_last_hour": "2026-12-12T10:00:00+00:00",
            "sunshine_tracked_hours": 0.3,
        },
        data={"sunshine_history": {"date": "2026-12-12", "hours": 4.8, "last": "2026-12-12T10:30:00+00:00"}},
    )
    attrs = sensor.extra_state_attributes

    assert attrs["daylight_hours_today"] == 12.3
    assert attrs["source"] == "strang+forecast"
    assert attrs["observed_hours"] == 4.5
    assert attrs["forecast_remaining_hours"] == 1.2
    assert attrs["strang_last_hour"] == "2026-12-12T10:00:00+00:00"
    assert attrs["tracked_hours"] == 0.3
    assert attrs["tracking_started"] == "2026-12-12T10:30:00+00:00"
    assert "method" in attrs

    # Direct value from bundle takes precedence (no fallback needed).
    sensor.coordinator = SimpleNamespace(
        derived_bundle=lambda: {
            "sunshine_daylight_hours_today": 9.0,
            "sunshine_source": "smhi_cloud_tracked",
            "sunshine_observed_hours": None,
            "sunshine_forecast_remaining_hours": 1.0,
            "sunshine_strang_last_hour": None,
            "sunshine_tracked_hours": 2.0,
            "sunshine_tracking_started": "2026-12-12T08:00:00+00:00",
        },
        data={"sunshine_history": {"date": "2026-12-12", "hours": 2.0, "last": "2026-12-12T10:30:00+00:00"}},
    )
    attrs_direct = sensor.extra_state_attributes
    assert attrs_direct["tracking_started"] == "2026-12-12T08:00:00+00:00"

    # Optional fields omitted when missing
    sensor.coordinator = SimpleNamespace(
        derived_bundle=lambda: {
            "sunshine_daylight_hours_today": 10.0,
            "sunshine_source": "forecast_only",
            "sunshine_observed_hours": None,
            "sunshine_forecast_remaining_hours": None,
            "sunshine_strang_last_hour": None,
            "sunshine_tracked_hours": None,
        },
        data={},
    )
    attrs2 = sensor.extra_state_attributes
    assert "observed_hours" not in attrs2
    assert "forecast_remaining_hours" not in attrs2
    assert "strang_last_hour" not in attrs2
    assert "tracked_hours" not in attrs2
    assert "tracking_started" not in attrs2
