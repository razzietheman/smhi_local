"""Entity-level regression tests (forecast window, freshness availability)."""
from __future__ import annotations

import asyncio
import datetime as dt
from zoneinfo import ZoneInfo

import pytest
from homeassistant.util import dt as dt_util

from custom_components.smhi_local.const import (
    DATA_STATUS_SENSOR_TYPES,
    DISABLED_VALUE,
    ICE_SENSOR_TYPES,
    SENSOR_TYPES,
    WATER_SENSOR_TYPES,
)
from custom_components.smhi_local.sensor import (
    SmhiFieldSensor,
    SmhiIceSensor,
    SmhiStatusSensor,
    SmhiWaterSensor,
)
from custom_components.smhi_local.weather import SmhiWeatherEntity

UTC = dt.UTC


def point(minutes_from_now: float, temp: float) -> dict:
    stamp = dt_util.utcnow() + dt.timedelta(minutes=minutes_from_now)
    return {
        "time": stamp.isoformat(),
        "data": {
            "air_temperature": temp,
            "symbol_code": 2,
            "precipitation_amount_mean": 0.0,
        },
    }


class Coord:
    def __init__(self, series):
        self.data = {"timeSeries": series}
        self.last_update_success = True
        self.stale = False

    @property
    def source_data(self):
        return self.data

    @property
    def data_is_stale(self):
        return self.stale

    def current_bundle(self):
        return {}

    def status_bundle(self):
        return {"data_status": "Aktuell"}


def test_weather_listener_update_schedules_coroutine_task():
    """Regression: async_update_listeners coroutine must be scheduled."""
    entity = object.__new__(SmhiWeatherEntity)
    called = {}

    async def _listeners(which):
        called["which"] = which

    class _Hass:
        def async_create_task(self, coro):
            called["scheduled"] = True
            asyncio.run(coro)  # execute so coroutine is not leaked
            return object()

    entity.async_update_listeners = _listeners
    entity.hass = _Hass()

    from homeassistant.helpers.update_coordinator import CoordinatorEntity

    original = getattr(CoordinatorEntity, "_handle_coordinator_update", None)
    CoordinatorEntity._handle_coordinator_update = lambda self: called.setdefault("super", True)
    try:
        SmhiWeatherEntity._handle_coordinator_update(entity)
    finally:
        if original is None:
            delattr(CoordinatorEntity, "_handle_coordinator_update")
        else:
            CoordinatorEntity._handle_coordinator_update = original

    assert called["scheduled"] is True
    assert called["which"] == ("daily", "hourly")
    assert called["super"] is True


def test_daily_and_hourly_forecasts_skip_past_points():
    series = [
        point(-24 * 60, 1.0),  # yesterday – must be excluded
        point(-120, 2.0),  # two hours ago – must be excluded
        point(60, 12.0),  # today
        point(24 * 60, 14.0),  # tomorrow
    ]
    entity = object.__new__(SmhiWeatherEntity)
    entity.coordinator = Coord(series)
    entity.hass = object()

    hourly = asyncio.run(entity.async_forecast_hourly())
    daily = asyncio.run(entity.async_forecast_daily())

    assert len(hourly) == 2
    expected_days = {
        dt_util.as_local(dt_util.parse_datetime(series[2]["time"])).date().isoformat(),
        dt_util.as_local(dt_util.parse_datetime(series[3]["time"])).date().isoformat(),
    }
    assert len(daily) == len(expected_days)
    assert all(entry["datetime"] != series[0]["time"] for entry in daily)


def test_stale_data_hides_regular_entities_but_not_status_sensor():
    coord = Coord([point(0, 5.0)])
    sensor = object.__new__(SmhiFieldSensor)
    sensor.coordinator = coord
    status = object.__new__(SmhiStatusSensor)
    status.coordinator = coord

    assert sensor.available is True
    assert status.available is True

    coord.stale = True
    assert sensor.available is False
    assert status.available is True


def test_status_sensor_has_unique_id_and_name():
    coord = Coord([])
    entry = type("Entry", (), {"entry_id": "abc"})()
    desc = DATA_STATUS_SENSOR_TYPES[0]
    sensor = SmhiStatusSensor(coord, entry, "SMHI", desc)
    assert sensor._attr_unique_id == "abc_data_status"
    assert sensor._attr_translation_key == "data_status"
    assert sensor._attr_has_entity_name is True
    assert SENSOR_TYPES  # sanity: existing sensors still defined


def test_water_sensor_reports_disabled_state_when_feature_off():
    class _Coord:
        data_is_stale = False
        last_update_success = True
        data = {}
        def water_bundle(self):
            return {"water_level": 1.0, "water_station": "X", "water_station_id": "1", "water_source_label": "Sjö"}

    entry = type("Entry", (), {"entry_id": "abc", "options": {"enable_water_data": False, "water_source": "auto"}})()
    desc = next(d for d in WATER_SENSOR_TYPES if d["key"] == "water_level")
    sensor = SmhiWaterSensor(_Coord(), entry, "SMHI", desc)
    assert sensor.available is True
    assert sensor.native_value == DISABLED_VALUE
    assert sensor.extra_state_attributes == {"enabled": False, "status": DISABLED_VALUE}
    assert sensor.device_class is None
    assert sensor.native_unit_of_measurement is None


def test_ice_sensor_reports_disabled_state_when_feature_off():
    class _Coord:
        data_is_stale = False
        last_update_success = True
        data = {}
        def ice_bundle(self):
            return {"ice_thickness": 12.0, "ice_station": "X", "ice_station_id": "1"}

    entry = type("Entry", (), {"entry_id": "abc", "options": {"enable_ice_data": False}})()
    desc = next(d for d in ICE_SENSOR_TYPES if d["key"] == "ice_thickness")
    sensor = SmhiIceSensor(_Coord(), entry, "SMHI", desc)
    assert sensor.available is True
    assert sensor.native_value == DISABLED_VALUE
    assert sensor.extra_state_attributes == {"enabled": False, "status": DISABLED_VALUE}
    assert sensor.device_class is None
    assert sensor.native_unit_of_measurement is None


def _mk_daily_point(ts, temp, sym, precip, prob, wind, gust, bearing):
    return {
        "time": ts.isoformat(),
        "data": {
            "air_temperature": temp,
            "symbol_code": sym,
            "precipitation_amount_mean": precip,
            "probability_of_precipitation": prob,
            "wind_speed": wind,
            "wind_speed_of_gust": gust,
            "wind_from_direction": bearing,
        },
    }


def test_daily_forecast_uses_midday_representative_and_sums_precip():
    from custom_components.smhi_local.weather import SmhiWeatherEntity

    # Use tomorrow local day so all points are in the future and not filtered out.
    local_day = (dt_util.as_local(dt_util.now()) + dt.timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    t0 = local_day.replace(hour=1).astimezone(UTC)
    t1 = local_day.replace(hour=12).astimezone(UTC)
    t2 = local_day.replace(hour=18).astimezone(UTC)
    series = [
        _mk_daily_point(t0, 1.0, 18, 0.2, 30, 2.0, 4.0, 10),
        _mk_daily_point(t1, 5.0, 2, 0.1, 60, 3.0, 5.0, 90),
        _mk_daily_point(t2, 4.0, 4, 0.3, 80, 6.0, 9.0, 180),
    ]

    entity = object.__new__(SmhiWeatherEntity)
    entity.coordinator = Coord(series)
    entity.hass = object()
    daily = asyncio.run(entity.async_forecast_daily())
    assert len(daily) == 1
    d = daily[0]
    assert d["native_templow"] == 1.0
    assert d["native_temperature"] == 5.0
    # precipitation summed across points (interval-aware: 1h + 6h + 6h)
    assert d["native_precipitation"] == 2.6
    # representative midday symbol 2 => sunny (day)
    assert d["condition"] == "sunny"
    assert d["precipitation_probability"] == 80
    assert d["native_wind_speed"] == 6.0
    assert d["wind_bearing"] == 90
    assert d["native_wind_gust_speed"] == 9.0


def test_daily_forecast_keeps_highest_wind_and_gust():
    from custom_components.smhi_local.weather import SmhiWeatherEntity

    local_day = (dt_util.as_local(dt_util.now()) + dt.timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    t0 = local_day.replace(hour=8).astimezone(UTC)
    t1 = local_day.replace(hour=12).astimezone(UTC)
    t2 = local_day.replace(hour=18).astimezone(UTC)
    series = [
        _mk_daily_point(t0, 5.0, 2, 0.0, 10, 8.0, 12.0, 0),
        # Later points are calmer; the daily max must not be lowered.
        _mk_daily_point(t1, 6.0, 2, 0.0, 10, 3.0, 5.0, 90),
        _mk_daily_point(t2, 4.0, 2, 0.0, 10, 2.0, 4.0, 180),
    ]

    entity = object.__new__(SmhiWeatherEntity)
    entity.coordinator = Coord(series)
    entity.hass = object()
    daily = asyncio.run(entity.async_forecast_daily())
    assert len(daily) == 1
    assert daily[0]["native_wind_speed"] == 8.0
    assert daily[0]["native_wind_gust_speed"] == 12.0


@pytest.mark.parametrize("zone", ["Europe/Stockholm", "UTC", "America/Los_Angeles"])
def test_daily_forecast_uses_midday_representative_timezone_safe(zone):
    from custom_components.smhi_local.weather import SmhiWeatherEntity

    dt_util.set_default_time_zone(ZoneInfo(zone))

    # Pick a fixed local day and build points from local time. This catches
    # regressions where UTC date boundaries leak into local-day grouping.
    local_day = (dt_util.as_local(dt_util.now()) + dt.timedelta(days=2)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    t0 = local_day.replace(hour=1)
    t1 = local_day.replace(hour=12)
    t2 = local_day.replace(hour=18)
    series = [
        _mk_daily_point(t0, 1.0, 18, 0.2, 30, 2.0, 4.0, 10),
        _mk_daily_point(t1, 5.0, 2, 0.1, 60, 3.0, 5.0, 90),
        _mk_daily_point(t2, 4.0, 4, 0.3, 80, 6.0, 9.0, 180),
    ]

    entity = object.__new__(SmhiWeatherEntity)
    entity.coordinator = Coord(series)
    entity.hass = object()
    daily = asyncio.run(entity.async_forecast_daily())
    assert len(daily) == 1
    d = daily[0]
    assert d["native_templow"] == 1.0
    assert d["native_temperature"] == 5.0
    assert d["condition"] == "sunny"

def test_water_sensor_enabled_shows_value_and_attrs():
    class _Coord:
        data_is_stale = False
        last_update_success = True
        data = {}
        def water_bundle(self):
            return {
                "water_level": 12.3,
                "water_station": "Test",
                "water_station_id": "99",
                "water_source_label": "Sjö",
                "water_station_distance": 4.2,
            }

    entry = type("Entry", (), {"entry_id": "abc", "options": {"enable_water_data": True, "water_source": "auto"}})()
    desc = next(d for d in WATER_SENSOR_TYPES if d["key"] == "water_level")
    sensor = SmhiWaterSensor(_Coord(), entry, "SMHI", desc)
    assert sensor.available is True
    assert sensor.native_value == 12.3
    attrs = sensor.extra_state_attributes
    assert attrs["station"] == "Test"
    assert attrs["station_id"] == "99"
    assert attrs["source"] == "Sjö"


def test_ice_sensor_enabled_shows_value_and_attrs():
    class _Coord:
        data_is_stale = False
        last_update_success = True
        data = {}
        def ice_bundle(self):
            return {"ice_thickness": 30, "ice_station": "Is", "ice_station_id": "7", "ice_station_distance": 1.0, "ice_status": "ok"}

    entry = type("Entry", (), {"entry_id": "abc", "options": {"enable_ice_data": True}})()
    desc = next(d for d in ICE_SENSOR_TYPES if d["key"] == "ice_thickness")
    sensor = SmhiIceSensor(_Coord(), entry, "SMHI", desc)
    assert sensor.native_value == 30
    attrs = sensor.extra_state_attributes
    assert attrs["station"] == "Is"
    assert attrs["status"] == "ok"


def test_field_sensor_native_value_from_coordinator_bundle():
    class _Coord:
        data_is_stale = False
        last_update_success = True
        data = {}

        def current_bundle(self):
            return {"air_temperature": 7.5}

    entry = type("Entry", (), {"entry_id": "abc"})()
    desc = next(d for d in SENSOR_TYPES if d["key"] == "air_temperature")
    sensor = SmhiFieldSensor(_Coord(), entry, "SMHI", desc)
    assert sensor.available is True
    assert sensor.native_value == 7.5

def test_status_sensor_values_and_attrs():
    class _Coord:
        data_is_stale = True
        last_update_success = True
        data = {}
        def status_bundle(self):
            return {
                "data_status": "Stale (45 min)",
                "data_status_last_success": "2026-01-01 12:00",
                "data_status_last_success_iso": "2026-01-01T11:00:00+00:00",
                "data_status_fetched_at": "2026-01-01 12:30",
                "data_status_fetched_at_iso": "2026-01-01T11:30:00+00:00",
                "data_status_age_minutes": 45,
                "data_status_ttl_minutes": 30,
            }

    entry = type("Entry", (), {"entry_id": "abc"})()
    desc = next(d for d in DATA_STATUS_SENSOR_TYPES if d["key"] == "data_status")
    sensor = SmhiStatusSensor(_Coord(), entry, "SMHI", desc)
    assert sensor.available is True
    assert sensor.native_value == "Stale (45 min)"
    attrs = sensor.extra_state_attributes
    assert attrs["age_minutes"] == 45
    assert attrs["ttl_minutes"] == 30


def test_meta_fire_warning_sensor_values():
    class _Coord:
        data_is_stale = False
        last_update_success = True
        data = {}
        def meta_bundle(self):
            return {"forecast_reference": "2026-01-01T10:00:00Z"}
        def fire_bundle(self):
            return {"fwi": 3.2, "fwi_index_sv": "Låg"}
        def warnings_bundle(self):
            return {"warnings_count": 1, "warnings_summary": "Gult: Vind"}

    entry = type("Entry", (), {"entry_id": "abc"})()
    from custom_components.smhi_local.const import FIRE_SENSOR_TYPES, META_SENSOR_TYPES, WARNING_SENSOR_TYPES
    from custom_components.smhi_local.sensor import SmhiFireSensor, SmhiMetaSensor, SmhiWarningSensor

    meta = SmhiMetaSensor(_Coord(), entry, "SMHI", next(d for d in META_SENSOR_TYPES if d["key"] == "forecast_reference"))
    assert meta.native_value == "2026-01-01T10:00:00Z"

    fire = SmhiFireSensor(_Coord(), entry, "SMHI", next(d for d in FIRE_SENSOR_TYPES if d["key"] == "fwi"))
    assert fire.native_value == 3.2
    fire_sv = SmhiFireSensor(_Coord(), entry, "SMHI", next(d for d in FIRE_SENSOR_TYPES if d["key"] == "fwi_index_sv"))
    assert fire_sv.native_value == "Låg"

    warn = SmhiWarningSensor(_Coord(), entry, "SMHI", next(d for d in WARNING_SENSOR_TYPES if d["key"] == "warnings_count"))
    assert warn.native_value == 1


def test_derived_sensor_native_value():
    class _Coord:
        data_is_stale = False
        last_update_success = True
        data = {}
        def derived_bundle(self):
            return {"sunshine_hours_today": 4.5}

    entry = type("Entry", (), {"entry_id": "abc"})()
    from custom_components.smhi_local.const import DERIVED_SENSOR_TYPES
    from custom_components.smhi_local.sensor import SmhiDerivedSensor
    desc = next(d for d in DERIVED_SENSOR_TYPES if d["key"] == "sunshine_hours_today")
    sensor = SmhiDerivedSensor(_Coord(), entry, "SMHI", desc)
    assert sensor.native_value == 4.5

def test_water_sensor_disabled_shows_disabled_value_and_no_unit():
    class _Coord:
        data_is_stale = False
        last_update_success = True
        data = {}
        def water_bundle(self):
            return {"water_level": 999}

    entry = type("Entry", (), {"entry_id": "abc", "options": {"enable_water_data": False, "water_source": "auto"}})()
    desc = next(d for d in WATER_SENSOR_TYPES if d["key"] == "water_level")
    sensor = SmhiWaterSensor(_Coord(), entry, "SMHI", desc)
    assert sensor.available is True
    assert sensor.native_value == DISABLED_VALUE
    assert sensor.native_unit_of_measurement is None
    assert sensor.extra_state_attributes == {"enabled": False, "status": DISABLED_VALUE}


def test_ice_sensor_disabled_shows_disabled_value_and_no_unit():
    class _Coord:
        data_is_stale = False
        last_update_success = True
        data = {}
        def ice_bundle(self):
            return {"ice_thickness": 10}

    entry = type("Entry", (), {"entry_id": "abc", "options": {"enable_ice_data": False}})()
    desc = next(d for d in ICE_SENSOR_TYPES if d["key"] == "ice_thickness")
    sensor = SmhiIceSensor(_Coord(), entry, "SMHI", desc)
    assert sensor.available is True
    assert sensor.native_value == DISABLED_VALUE
    assert sensor.native_unit_of_measurement is None
    assert sensor.extra_state_attributes == {"enabled": False, "status": DISABLED_VALUE}
