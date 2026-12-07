"""Entity-level regression tests (forecast window, freshness availability)."""
from __future__ import annotations

import asyncio
import datetime as dt

from custom_components.smhi_local.const import DATA_STATUS_SENSOR_TYPES, SENSOR_TYPES
from custom_components.smhi_local.sensor import SmhiFieldSensor, SmhiStatusSensor
from custom_components.smhi_local.weather import SmhiWeatherEntity

UTC = dt.UTC


def point(minutes_from_now: float, temp: float) -> dict:
    stamp = dt.datetime.now(UTC) + dt.timedelta(minutes=minutes_from_now)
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
    assert len(daily) == 2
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


def test_daily_forecast_uses_midday_representative_and_sums_precip():
    from custom_components.smhi_local.weather import SmhiWeatherEntity

    def mk(ts, temp, sym, precip, prob, wind, gust, bearing):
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

    # Use tomorrow local day so all points are in the future and not filtered out.
    local_day = (dt.datetime.now().astimezone() + dt.timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    t0 = local_day.replace(hour=1).astimezone(UTC)
    t1 = local_day.replace(hour=12).astimezone(UTC)
    t2 = local_day.replace(hour=18).astimezone(UTC)
    series = [
        mk(t0, 1.0, 18, 0.2, 30, 2.0, 4.0, 10),
        mk(t1, 5.0, 2, 0.1, 60, 3.0, 5.0, 90),
        mk(t2, 4.0, 4, 0.3, 80, 6.0, 9.0, 180),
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
