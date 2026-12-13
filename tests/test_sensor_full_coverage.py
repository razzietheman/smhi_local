"""Branch coverage for sensor.py entities (values, attributes, optional gating)."""
from __future__ import annotations

from homeassistant.components.sensor import SensorStateClass
from homeassistant.util import dt as dt_util

from custom_components.smhi_local.const import (
    FIRE_SENSOR_TYPES,
    SENSOR_TYPES,
    WARNING_SENSOR_TYPES,
    WATER_SENSOR_TYPES,
)
from custom_components.smhi_local.sensor import (
    SmhiCurrentSensor,
    SmhiDerivedSensor,
    SmhiFieldSensor,
    SmhiFireSensor,
    SmhiWarningSensor,
    SmhiWaterSensor,
    _coerce_number,
)


class _Coord:
    """Coordinator stub returning configurable bundles."""

    data_is_stale = False
    last_update_success = True
    data = {}

    def __init__(
        self,
        *,
        current=None,
        derived=None,
        fire=None,
        warnings=None,
        water=None,
    ) -> None:
        self._current = current or {}
        self._derived = derived or {}
        self._fire = fire or {}
        self._warnings = warnings or {}
        self._water = water or {}

    def current_bundle(self):
        return self._current

    def derived_bundle(self):
        return self._derived

    def fire_bundle(self):
        return self._fire

    def warnings_bundle(self):
        return self._warnings

    def water_bundle(self):
        return self._water


def _entry(**options):
    return type("Entry", (), {"entry_id": "abc", "options": options})()


def _desc(types, key):
    return next(d for d in types if d["key"] == key)


# --- _coerce_number -------------------------------------------------------


def test_coerce_number_returns_non_numeric_value_untouched():
    assert _coerce_number("not-a-number") == "not-a-number"
    assert _coerce_number(None) is None


# --- SmhiFieldSensor ------------------------------------------------------


def test_field_sensor_native_value_branches():
    entry = _entry()

    # Missing value -> None
    missing = SmhiFieldSensor(_Coord(), entry, "SMHI", _desc(SENSOR_TYPES, "air_temperature"))
    assert missing.native_value is None

    # Pass-through text keys
    text = SmhiFieldSensor(
        _Coord(current={"condition_sv": "Soligt"}), entry, "SMHI", _desc(SENSOR_TYPES, "condition_sv")
    )
    assert text.native_value == "Soligt"

    # symbol_code coerced to int when possible
    symbol = SmhiFieldSensor(
        _Coord(current={"symbol_code": "2"}), entry, "SMHI", _desc(SENSOR_TYPES, "symbol_code")
    )
    assert symbol.native_value == 2

    # ...and returned as-is when it cannot be coerced
    bad_symbol = SmhiFieldSensor(
        _Coord(current={"symbol_code": "bad"}), entry, "SMHI", _desc(SENSOR_TYPES, "symbol_code")
    )
    assert bad_symbol.native_value == "bad"


def test_field_sensor_extra_state_attributes_branches():
    entry = _entry()

    wind = SmhiFieldSensor(
        _Coord(current={"wind_from_direction": 180.04}),
        entry,
        "SMHI",
        _desc(SENSOR_TYPES, "wind_direction_sv"),
    )
    assert wind.extra_state_attributes == {"degrees": 180.0}

    no_wind = SmhiFieldSensor(
        _Coord(current={"wind_from_direction": None}),
        entry,
        "SMHI",
        _desc(SENSOR_TYPES, "wind_direction_sv"),
    )
    assert no_wind.extra_state_attributes == {}

    bad_wind = SmhiFieldSensor(
        _Coord(current={"wind_from_direction": "n/a"}),
        entry,
        "SMHI",
        _desc(SENSOR_TYPES, "wind_direction_sv"),
    )
    assert bad_wind.extra_state_attributes == {}

    cloud = SmhiFieldSensor(
        _Coord(
            current={
                "cloud_base_altitude_estimated": True,
                "cloud_altitude_source": "model",
            }
        ),
        entry,
        "SMHI",
        _desc(SENSOR_TYPES, "cloud_base_altitude"),
    )
    assert cloud.extra_state_attributes == {"estimated": True, "source": "model"}

    # Unrelated key -> no extra attributes
    plain = SmhiFieldSensor(_Coord(), entry, "SMHI", _desc(SENSOR_TYPES, "air_temperature"))
    assert plain.extra_state_attributes == {}


# --- SmhiDerivedSensor ----------------------------------------------------


def test_derived_sensor_native_value_branches():
    entry = _entry()

    missing = SmhiDerivedSensor(_Coord(), entry, "SMHI", _desc(SENSOR_TYPES, "air_temperature"))
    assert missing.native_value is None

    timestamp = SmhiDerivedSensor(
        _Coord(derived={"next_precip_time_iso": "2026-01-01T00:00:00+00:00"}),
        entry,
        "SMHI",
        {"key": "next_precip_time_iso"},
    )
    assert timestamp.native_value == dt_util.parse_datetime("2026-01-01T00:00:00+00:00")

    text = SmhiDerivedSensor(
        _Coord(derived={"next_precip_type": "snö"}), entry, "SMHI", {"key": "next_precip_type"}
    )
    assert text.native_value == "snö"

    # Non-float values are returned untouched (int here)
    other = SmhiDerivedSensor(
        _Coord(derived={"thunder_risk_12h": 3}), entry, "SMHI", {"key": "thunder_risk_12h"}
    )
    assert other.native_value == 3


# --- SmhiCurrentSensor ----------------------------------------------------


def test_current_sensor_value_and_attributes():
    entry = _entry()
    sensor = SmhiCurrentSensor(
        _Coord(
            current={"symbol_code": "2", "air_temperature": 5.5, "time": "12:00"},
            derived={"thunder_risk_12h": 10, "next_precip_type": "regn"},
        ),
        entry,
        "SMHI",
    )
    assert sensor.native_value == "2"

    attrs = sensor.extra_state_attributes
    assert attrs["time"] == "12:00"
    assert attrs["temperature"] == 5.5
    assert attrs["symbol_code"] == "2"
    assert attrs["thunder_risk_12h"] == 10
    assert attrs["next_precip_type"] == "regn"

    # Empty current bundle -> no attributes at all
    empty = SmhiCurrentSensor(_Coord(), entry, "SMHI")
    assert empty.native_value is None
    assert empty.extra_state_attributes == {}


# --- SmhiFireSensor -------------------------------------------------------


def test_fire_sensor_native_value_branches():
    entry = _entry()
    desc = _desc(FIRE_SENSOR_TYPES, "fwi")

    assert SmhiFireSensor(_Coord(), entry, "SMHI", desc).native_value is None
    assert SmhiFireSensor(_Coord(fire={"fwi": "n/a"}), entry, "SMHI", desc).native_value == "n/a"
    assert SmhiFireSensor(_Coord(fire={"fwi": 9999}), entry, "SMHI", desc).native_value is None
    assert SmhiFireSensor(_Coord(fire={"fwi": -9999.0}), entry, "SMHI", desc).native_value is None
    assert SmhiFireSensor(_Coord(fire={"fwi": 3.0}), entry, "SMHI", desc).native_value == 3


# --- SmhiWarningSensor ----------------------------------------------------


def test_warning_sensor_extra_attributes_none_for_non_summary_key():
    entry = _entry()
    sensor = SmhiWarningSensor(
        _Coord(warnings={"warnings_count": 1}),
        entry,
        "SMHI",
        _desc(WARNING_SENSOR_TYPES, "warnings_count"),
    )
    assert sensor.extra_state_attributes is None


# --- Optional observation sensors (water) ---------------------------------


def test_water_sensor_enabled_text_value_and_empty_attributes():
    entry = _entry(enable_water_data=True, water_source="hydro")
    text_desc = _desc(WATER_SENSOR_TYPES, "water_station")
    sensor = SmhiWaterSensor(_Coord(water={"water_station": "Test"}), entry, "SMHI", text_desc)

    # Text key returns value as-is instead of numeric coercion
    assert sensor.native_value == "Test"
    # Text sensors expose no device/state class or unit
    assert sensor.device_class is None
    assert sensor.state_class is None
    assert sensor.native_unit_of_measurement is None

    # Enabled but no bundle yet -> minimal attributes
    empty = SmhiWaterSensor(_Coord(), entry, "SMHI", _desc(WATER_SENSOR_TYPES, "water_level"))
    assert empty.extra_state_attributes == {"enabled": True}


def test_water_sensor_enabled_missing_value_and_numeric_metadata():
    entry = _entry(enable_water_data=True, water_source="auto")
    desc = _desc(WATER_SENSOR_TYPES, "water_level")
    sensor = SmhiWaterSensor(_Coord(water={}), entry, "SMHI", desc)

    assert sensor.native_value is None
    assert sensor.device_class is None  # desc has device_class None
    assert sensor.state_class == SensorStateClass.MEASUREMENT
    assert sensor.native_unit_of_measurement == "cm"
