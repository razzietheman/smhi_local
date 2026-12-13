"""Unit tests for pure SMHI Local helper functions."""
from __future__ import annotations

import datetime as dt
import importlib

import pytest
from homeassistant.util import dt as dt_util

from custom_components.smhi_local import coordinator as coord_module
from custom_components.smhi_local.const import (
    CACHE_MAX_AGE_MINUTES,
    CLOUD_LOOKAHEAD_MINUTES,
)

UTC = dt.UTC


def iso(offset_minutes: float) -> str:
    # Build from UTC so adding minutes is absolute and cannot land in a
    # nonexistent local wall-clock time around a DST transition.
    return (dt_util.utcnow() + dt.timedelta(minutes=offset_minutes)).isoformat()


def test_normalize_snow1g_entry():
    raw = {
        "time": iso(0),
        "data": {
            "air_temperature": "3.4",
            "Wsymb2": 7,
            "cloud_base_altitude": 9999,
            "unknown": "x",
        },
    }
    result = coord_module._normalize_entry(raw)
    assert result is not None
    assert result["data"]["air_temperature"] == 3.4
    assert result["data"]["symbol_code"] == 7
    assert "cloud_base_altitude" not in result["data"]  # 9999 = missing
    assert result["data"]["unknown"] == "x"


def test_normalize_legacy_entry():
    raw = {
        "validTime": iso(0),
        "parameters": [
            {"name": "t", "values": [1.5]},
            {"name": "Wsymb2", "values": [3]},
            {"name": "pmean", "values": [9999]},
        ],
    }
    result = coord_module._normalize_entry(raw)
    assert result["data"]["air_temperature"] == 1.5
    assert result["data"]["symbol_code"] == 3
    assert "precipitation_amount_mean" not in result["data"]


@pytest.mark.parametrize(
    ("symbol", "night", "expected"),
    [
        (1, False, "sunny"),
        (1, True, "clear-night"),
        (7, False, "fog"),
        (11, False, "lightning-rainy"),
        (12, False, "snowy-rainy"),
        (25, False, "snowy"),
        (99, False, "cloudy"),
    ],
)
def test_symbol_to_condition(symbol, night, expected):
    assert coord_module._symbol_to_condition(symbol, night) == expected


@pytest.mark.parametrize(
    ("degrees", "expected"),
    [
        (0, "Nord"),
        (359, "Nord"),
        (90, "Ost"),
        (180, "Syd"),
        (270, "Väst"),
        (None, "Okänt"),
    ],
)
def test_wind_direction(degrees, expected):
    assert coord_module._wind_direction_sv(degrees) == expected


def test_cloud_altitude_respects_time_window():
    series = [
        {"time": iso(10), "data": {"cloud_base_altitude": 1000}},
        {"time": iso(CLOUD_LOOKAHEAD_MINUTES + 60), "data": {"cloud_base_altitude": 9000}},
    ]
    now_ts = dt_util.now().timestamp()
    assert coord_module._cloud_altitude_from_series(series, "cloud_base_altitude", now_ts) == 1000

    only_far = series[1:]
    assert (
        coord_module._cloud_altitude_from_series(
            only_far, "cloud_base_altitude", now_ts
        )
        is None
    )


def test_point_in_geometry_polygon_with_hole_and_multipolygon():
    square = {
        "type": "Polygon",
        "coordinates": [
            [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]],
            [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]],
        ],
    }
    assert coord_module._point_in_geometry(1, 1, square) is True
    assert coord_module._point_in_geometry(5, 5, square) is False  # hole
    assert coord_module._point_in_geometry(20, 20, square) is False

    multi = {
        "type": "MultiPolygon",
        "coordinates": [[[[20, 20], [30, 20], [30, 30], [20, 30], [20, 20]]]],
    }
    assert coord_module._point_in_geometry(25, 25, multi) is True


def test_freezing_rain_precip_type_and_snow_share_are_consistent():
    # Reported bug: "Underkylt regn" with "71% snö" is contradictory.
    data = {
        "precipitation_category": 5,
        "precipitation_frozen_part": 71,
        "air_temperature": -1.0,
        "symbol_code": 18,
    }
    assert coord_module._precip_type_label(data) == "Underkylt regn"
    assert coord_module._snow_share_text(data) == "Ej tillämpligt"


def test_freezing_drizzle_snow_share_not_applicable():
    data = {
        "precipitation_category": 6,
        "precipitation_frozen_part": 50,
        "air_temperature": -1.0,
    }
    assert coord_module._precip_type_label(data) == "Underkylt duggregn"
    assert coord_module._snow_share_text(data) == "Ej tillämpligt"


def test_sleet_still_reports_snow_share():
    data = {
        "precipitation_category": 2,
        "precipitation_frozen_part": 71,
        "air_temperature": 0.5,
    }
    assert coord_module._precip_type_label(data) == "Snöblandat regn"
    assert coord_module._snow_share_text(data) == "71% snö"


def test_is_night_uses_forecast_timestamp_not_current_sun_state(monkeypatch):
    """Regression: sun state must be evaluated for the forecast point."""
    sun = importlib.import_module("homeassistant.helpers.sun")
    monkeypatch.setattr(
        sun, "is_up", lambda hass, when: 6 <= when.hour < 21, raising=False
    )
    night = dt.datetime(2026, 11, 23, 23, tzinfo=UTC)
    day = dt.datetime(2026, 11, 23, 12, tzinfo=UTC)
    assert coord_module._is_night(night, object()) is True
    assert coord_module._is_night(day, object()) is False


def test_data_is_stale_uses_last_success_and_ttl():
    fresh = {
        "timeSeries": [{"time": iso(0), "data": {}}],
        "last_success_at": iso(-5),
        "fetched_at": iso(0),
    }
    stale = {
        "timeSeries": [{"time": iso(0), "data": {}}],
        "last_success_at": iso(-(CACHE_MAX_AGE_MINUTES + 10)),
        "fetched_at": iso(0),  # recent poll must not mask old forecast
    }
    assert coord_module._data_is_stale(fresh) is False
    assert coord_module._data_is_stale(stale) is True
    assert coord_module._data_is_stale({"fetched_at": iso(0)}) is True

    age = coord_module._cache_age_minutes(stale)
    assert age is not None and age >= CACHE_MAX_AGE_MINUTES


def local_iso(days_ahead: int, hour: int) -> str:
    """ISO timestamp for a local date/hour (used by day-part tests)."""
    base_local = dt_util.as_local(dt_util.now()) + dt.timedelta(days=days_ahead)
    return base_local.replace(hour=hour, minute=0, second=0, microsecond=0).isoformat()


def _set_tz(zone: str):
    from zoneinfo import ZoneInfo

    dt_util.set_default_time_zone(ZoneInfo(zone))


def test_relative_when_sv_uses_morgon_not_formiddag_at_six():
    assert "bitti" in coord_module._relative_when_sv(local_iso(1, 6))
    assert "förmiddag" not in coord_module._relative_when_sv(local_iso(1, 6))
    assert "morgonen" in coord_module._relative_when_sv(local_iso(0, 7))
    assert "förmiddag" in coord_module._relative_when_sv(local_iso(1, 10))
    assert "eftermiddag" in coord_module._relative_when_sv(local_iso(1, 14))
    assert "kväll" in coord_module._relative_when_sv(local_iso(1, 20))
    assert "natt" in coord_module._relative_when_sv(local_iso(1, 3))


@pytest.mark.parametrize("zone", ["Europe/Stockholm", "UTC", "America/Los_Angeles", "Asia/Tokyo"])
def test_relative_when_sv_is_timezone_safe(zone):
    _set_tz(zone)
    # Build explicit local times so the day-part logic is verified in that zone.
    local_day = dt_util.as_local(dt_util.now()) + dt.timedelta(days=1)
    def at(hour):
        return local_day.replace(hour=hour, minute=0, second=0, microsecond=0).isoformat()
    assert "bitti" in coord_module._relative_when_sv(at(6))
    assert "förmiddag" in coord_module._relative_when_sv(at(10))
    assert "eftermiddag" in coord_module._relative_when_sv(at(14))
    assert "kväll" in coord_module._relative_when_sv(at(20))
    assert "natt" in coord_module._relative_when_sv(at(3))


def test_precip_event_value_requires_real_rain_not_only_ensemble_mean():
    low_probability = {
        "precipitation_amount_mean": 0.8,
        "precipitation_amount_mean_deterministic": 0.0,
        "precipitation_amount_median": 0.0,
        "probability_of_precipitation": 6,
    }
    assert coord_module._precip_event_value(low_probability) is None

    high_probability = {**low_probability, "probability_of_precipitation": 60}
    assert coord_module._precip_event_value(high_probability) == 0.8

    deterministic = {**low_probability, "precipitation_amount_mean_deterministic": 0.3}
    assert coord_module._precip_event_value(deterministic) == 0.3


def test_precip_period_text_includes_ongoing_rain():
    from custom_components.smhi_local.derived import _precip_period_text

    now_ts = dt.datetime(2026, 6, 20, 12, 0, tzinfo=UTC).timestamp()
    series = [
        {
            "time": "2026-06-20T11:00:00+00:00",
            "data": {"precipitation_amount_mean": 0.5, "probability_of_precipitation": 80, "symbol_code": 18, "precipitation_category": 3},
        },
        {
            "time": "2026-06-20T12:00:00+00:00",
            "data": {"precipitation_amount_mean": 0.4, "probability_of_precipitation": 80, "symbol_code": 18, "precipitation_category": 3},
        },
        {
            "time": "2026-06-20T13:00:00+00:00",
            "data": {"precipitation_amount_mean": 0.0, "probability_of_precipitation": 0, "symbol_code": 2, "precipitation_category": 0},
        },
    ]
    text = _precip_period_text(series, now_ts)
    start = dt_util.as_local(dt.datetime(2026, 6, 20, 12, 0, tzinfo=UTC)).strftime("%H:%M")
    end = dt_util.as_local(dt.datetime(2026, 6, 20, 13, 0, tzinfo=UTC)).strftime("%H:%M")
    assert text != "Ingen nederbörd"
    assert start in text
    assert end in text


def test_precip_period_text_ignores_low_probability_drizzle():
    now_ts = dt_util.now().timestamp()
    low_probability = {
        "precipitation_amount_mean": 0.8,
        "precipitation_amount_mean_deterministic": 0.0,
        "precipitation_amount_median": 0.0,
        "probability_of_precipitation": 6,
    }
    series = [
        {"time": iso(60), "data": low_probability},
        {"time": iso(120), "data": low_probability},
        {"time": iso(180), "data": low_probability},
    ]
    assert coord_module._precip_period_text(series, now_ts) == "Ingen nederbörd"


def test_precip_period_text_stops_at_first_dry_point():
    now_ts = dt_util.now().timestamp()
    wet = {"precipitation_amount_mean_deterministic": 0.3}
    series = [
        {"time": iso(60), "data": wet},
        {"time": iso(120), "data": wet},
        {"time": iso(180), "data": {}},  # dry → event ends
        {"time": iso(240), "data": wet},  # must not extend the previous event
    ]
    text = coord_module._precip_period_text(series, now_ts)
    times = [
        coord_module.dt_util.as_local(
            coord_module.dt_util.parse_datetime(e["time"])
        ).strftime("%H:%M")
        for e in series
    ]
    # Period starts at first wet point and ends at first dry boundary.
    assert times[0] in text
    assert times[2] in text
    assert times[3] not in text


def test_sunshine_factor_blocks_thick_clouds_and_precip():
    assert coord_module._sunshine_factor({"cloud_area_fraction": 0, "symbol_code": 1}) == 1.0
    assert coord_module._sunshine_factor({"cloud_area_fraction": 8, "symbol_code": 6}) == 0.0
    # Low thick clouds block more than high thin clouds.
    low = coord_module._sunshine_factor(
        {"low_type_cloud_area_fraction": 8, "medium_type_cloud_area_fraction": 0, "high_type_cloud_area_fraction": 0, "symbol_code": 6}
    )
    high = coord_module._sunshine_factor(
        {"low_type_cloud_area_fraction": 0, "medium_type_cloud_area_fraction": 0, "high_type_cloud_area_fraction": 8, "symbol_code": 3}
    )
    assert low < high
    # Precipitation/fog clamp to near-zero even if cloud split is missing.
    assert coord_module._sunshine_factor({"symbol_code": 18, "precipitation_category": 3}) <= 0.15
    assert coord_module._sunshine_factor({"symbol_code": 7, "cloud_area_fraction": 2}) <= 0.05



@pytest.mark.parametrize("zone_name", ["Europe/Stockholm", "UTC", "America/Los_Angeles"])
def test_sunshine_hours_today_counts_only_daylight(monkeypatch, zone_name):
    from zoneinfo import ZoneInfo

    fixed_tz = ZoneInfo(zone_name)
    # Fixed local noon on a normal (non-DST-transition) day.
    fixed_now = dt.datetime(2026, 6, 20, 12, 0, tzinfo=fixed_tz)
    dt_util.set_default_time_zone(fixed_tz)
    monkeypatch.setattr(dt_util, "now", lambda: fixed_now)
    monkeypatch.setattr(dt_util, "as_local", lambda value: value.astimezone(fixed_tz))
    # Force _is_night to a simple deterministic rule for the test.
    monkeypatch.setattr(coord_module, "_is_night", lambda when, hass=None: not (6 <= dt_util.as_local(when).hour < 20))

    local_day = fixed_now.replace(hour=0, minute=0, second=0, microsecond=0)
    series = []
    for hour in range(0, 24):
        series.append(
            {
                "time": local_day.replace(hour=hour).isoformat(),
                "data": {
                    "cloud_area_fraction": 0,
                    "low_type_cloud_area_fraction": 0,
                    "medium_type_cloud_area_fraction": 0,
                    "high_type_cloud_area_fraction": 0,
                    "symbol_code": 1,
                },
            }
        )

    result = coord_module._sunshine_hours_today(series, hass=object())
    assert result["sunshine_hours_today"] == result["sunshine_daylight_hours_today"]
    # 14 hourly daylight slots (06..19) * 1h each in this deterministic rule.
    assert result["sunshine_hours_today"] == 14.0
    assert result["sunshine_source"] == "smhi_cloud_estimate"


def test_sunshine_hours_today_prefers_strang_and_adds_forecast_remainder(monkeypatch):
    from zoneinfo import ZoneInfo

    fixed_tz = ZoneInfo("Europe/Stockholm")
    fixed_now = dt.datetime(2026, 6, 20, 12, 0, tzinfo=UTC)  # 14:00 local CEST
    dt_util.set_default_time_zone(fixed_tz)
    monkeypatch.setattr(dt_util, "now", lambda: fixed_now)
    monkeypatch.setattr(dt_util, "as_local", lambda value: value.astimezone(fixed_tz))
    monkeypatch.setattr(coord_module, "_is_night", lambda when, hass=None: not (6 <= dt_util.as_local(when).hour < 20))

    series = []
    for hour in range(0, 24):
        series.append(
            {
                "time": dt.datetime(2026, 6, 20, hour, 0, tzinfo=UTC).isoformat(),
                "data": {
                    "cloud_area_fraction": 0,
                    "symbol_code": 1,
                    "low_type_cloud_area_fraction": 0,
                    "medium_type_cloud_area_fraction": 0,
                    "high_type_cloud_area_fraction": 0,
                },
            }
        )

    # STRÅNG says 3.5 observed hours so far today. With Europe/Stockholm (UTC+2)
    # fixed_now is 14:00 local; remaining daylight intervals 14:00-20:00 local = 6h.
    result = coord_module._sunshine_hours_today(
        series,
        hass=object(),
        strang_hours=3.5,
        strang_last_hour_end="2026-06-20T12:00:00+00:00",
    )
    assert result["sunshine_source"] == "smhi_strang_plus_forecast"
    assert result["sunshine_observed_hours"] == 3.5
    assert result["sunshine_forecast_remaining_hours"] == 6.0
    assert result["sunshine_hours_today"] == 9.5
    assert result["sunshine_strang_last_hour"] == "2026-06-20T12:00:00+00:00"


def test_precip_next_12h_is_interval_aware():
    from custom_components.smhi_local.derived import compute_derived

    now = dt.datetime(2026, 6, 20, 12, 0, tzinfo=UTC)
    # 2 mm/h at 12:00 covers 12:00-18:00 (6h), 1 mm/h at 18:00 covers remaining 6h in window.
    series = [
        {
            "time": "2026-06-20T12:00:00+00:00",
            "data": {
                "precipitation_amount_mean": 2.0,
                "probability_of_precipitation": 80,
                "symbol_code": 18,
                "precipitation_category": 3,
                "thunderstorm_probability": 0,
            },
        },
        {
            "time": "2026-06-20T18:00:00+00:00",
            "data": {
                "precipitation_amount_mean": 1.0,
                "probability_of_precipitation": 80,
                "symbol_code": 18,
                "precipitation_category": 3,
                "thunderstorm_probability": 0,
            },
        },
        {
            "time": "2026-06-21T00:00:00+00:00",
            "data": {
                "precipitation_amount_mean": 5.0,
                "probability_of_precipitation": 80,
                "symbol_code": 18,
                "precipitation_category": 3,
                "thunderstorm_probability": 0,
            },
        },
    ]
    result = compute_derived(
        series,
        hass=object(),
        strang_hours=None,
        strang_last_hour_end=None,
        sunshine_hours_today_func=lambda *a, **k: {},
        now_ts=now.timestamp(),
        bad_visibility_km=10.0,
        format_local_time=lambda t: t,
        visibility_text=lambda *_: "ok",
        relative_when_sv=lambda *_: "",
    )
    assert result["precip_next_12h"] == 18.0


def test_thunder_symbol_does_not_force_percent():
    from custom_components.smhi_local.derived import compute_derived

    now = dt.datetime(2026, 6, 20, 12, 0, tzinfo=UTC)
    series = [
        {
            "time": "2026-06-20T14:00:00+00:00",
            "data": {
                "symbol_code": 11,
                "thunderstorm_probability": 0,
                "precipitation_amount_mean": 0.0,
            },
        }
    ]
    result = compute_derived(
        series,
        hass=object(),
        strang_hours=None,
        strang_last_hour_end=None,
        sunshine_hours_today_func=lambda *a, **k: {},
        now_ts=now.timestamp(),
        bad_visibility_km=10.0,
        format_local_time=lambda t: t,
        visibility_text=lambda *_: "ok",
        relative_when_sv=lambda *_: "i eftermiddag",
    )
    assert result["thunder_risk_12h"] == 0
    assert result["thunder_risk_text"] == "Åska möjlig i eftermiddag"

def test_compute_derived_reports_ongoing_precipitation():
    from custom_components.smhi_local.derived import compute_derived

    now = dt.datetime(2026, 6, 20, 12, 0, tzinfo=UTC)
    series = [
        {
            "time": "2026-06-20T11:00:00+00:00",
            "data": {
                "precipitation_amount_mean": 0.5,
                "probability_of_precipitation": 80,
                "symbol_code": 18,
                "precipitation_category": 3,
                "thunderstorm_probability": 0,
            },
        },
        {
            "time": "2026-06-20T12:00:00+00:00",
            "data": {
                "precipitation_amount_mean": 0.4,
                "probability_of_precipitation": 80,
                "symbol_code": 18,
                "precipitation_category": 3,
                "thunderstorm_probability": 0,
            },
        },
        {
            "time": "2026-06-20T13:00:00+00:00",
            "data": {
                "precipitation_amount_mean": 0.0,
                "probability_of_precipitation": 0,
                "symbol_code": 2,
                "precipitation_category": 0,
                "thunderstorm_probability": 0,
            },
        },
    ]
    result = compute_derived(
        series,
        hass=object(),
        strang_hours=None,
        strang_last_hour_end=None,
        sunshine_hours_today_func=lambda *a, **k: {},
        now_ts=now.timestamp(),
        bad_visibility_km=10.0,
        format_local_time=lambda t: t,
        visibility_text=lambda *_: "ok",
        relative_when_sv=lambda *_: "",
    )
    assert result["next_precip_amount"] == 0.5
    assert result["next_precip_type"] == "Regn"
    assert result["next_precip_time_iso"] == "2026-06-20T11:00:00+00:00"
    assert result["next_precip_time"] != "Ingen nederbörd"


def test_warnings_bundle_truncates_large_lists():
    from custom_components.smhi_local.derived import _compute_warnings

    warnings = []
    for i in range(25):
        warnings.append(
            {
                "event": {"sv": f"Event {i}"},
                "warningAreas": [
                    {
                        "id": i,
                        "areaName": {"sv": f"Area {i}"},
                        "affectedAreas": [{"sv": "Sverige"}],
                        "warningLevel": {"code": "YELLOW", "sv": "Gul"},
                        "area": {
                            "geometry": {
                                "type": "Polygon",
                                "coordinates": [[[10, 55], [20, 55], [20, 70], [10, 70], [10, 55]]],
                            }
                        },
                    }
                ],
            }
        )

    result = _compute_warnings(
        {"warnings": warnings},
        lat=60.0,
        lon=15.0,
        area_opt="all",
        warning_area_all="all",
    )
    assert result["warnings_count"] == 25
    assert result["warnings_total"] == 25
    assert result["warnings_list_truncated"] is True
    assert len(result["warnings_list"]) == 20



def test_sunshine_hours_today_dst_spring_forward_stockholm(monkeypatch):
    """DST day has 23 hours; sunshine calculation should still be sane."""
    from zoneinfo import ZoneInfo

    fixed_tz = ZoneInfo("Europe/Stockholm")
    # 2026-03-29 is spring forward in Stockholm (CET->CEST). Local noon exists.
    fixed_now = dt.datetime(2026, 3, 29, 10, 0, tzinfo=UTC)  # 12:00 local CEST
    dt_util.set_default_time_zone(fixed_tz)
    monkeypatch.setattr(dt_util, "now", lambda: fixed_now)
    monkeypatch.setattr(dt_util, "as_local", lambda value: value.astimezone(fixed_tz))
    monkeypatch.setattr(coord_module, "_is_night", lambda when, hass=None: not (6 <= dt_util.as_local(when).hour < 20))

    # Build series from local midnight across DST transition (23 local hours).
    local_day = dt.datetime(2026, 3, 29, 0, 0, tzinfo=fixed_tz)
    series = []
    cur = local_day
    end = local_day + dt.timedelta(days=1)
    while cur < end:
        series.append(
            {
                "time": cur.isoformat(),
                "data": {
                    "cloud_area_fraction": 0,
                    "low_type_cloud_area_fraction": 0,
                    "medium_type_cloud_area_fraction": 0,
                    "high_type_cloud_area_fraction": 0,
                    "symbol_code": 1,
                },
            }
        )
        cur = cur + dt.timedelta(hours=1)

    result = coord_module._sunshine_hours_today(series, hass=object())
    # 06..19 local are 14 daylight slots even on DST day.
    assert result["sunshine_hours_today"] == 14.0
    assert result["sunshine_daylight_hours_today"] == 14.0

def test_sunshine_hours_today_fills_strang_lag_gap_with_forecast(monkeypatch):
    from zoneinfo import ZoneInfo

    fixed_tz = ZoneInfo("Europe/Stockholm")
    fixed_now = dt.datetime(2026, 6, 20, 12, 0, tzinfo=UTC)
    dt_util.set_default_time_zone(fixed_tz)
    monkeypatch.setattr(dt_util, "now", lambda: fixed_now)
    monkeypatch.setattr(dt_util, "as_local", lambda value: value.astimezone(fixed_tz))
    monkeypatch.setattr(coord_module, "_is_night", lambda when, hass=None: not (6 <= dt_util.as_local(when).hour < 20))

    series = []
    for hour in range(0, 24):
        series.append(
            {
                "time": dt.datetime(2026, 6, 20, hour, 0, tzinfo=UTC).isoformat(),
                "data": {
                    "cloud_area_fraction": 0,
                    "symbol_code": 1,
                    "low_type_cloud_area_fraction": 0,
                    "medium_type_cloud_area_fraction": 0,
                    "high_type_cloud_area_fraction": 0,
                },
            }
        )

    # STRÅNG has data only up to 09:00 UTC end; now is 12:00 UTC.
    # Lag gap 09:00-12:00 UTC = 11:00-14:00 local = 3h daylight, plus 14:00-20:00 local = 6h => 9h.
    result = coord_module._sunshine_hours_today(
        series,
        hass=object(),
        strang_hours=2.0,
        strang_last_hour_end="2026-06-20T09:00:00+00:00",
    )
    assert result["sunshine_observed_hours"] == 2.0
    assert result["sunshine_forecast_remaining_hours"] == 9.0
    assert result["sunshine_hours_today"] == 11.0
