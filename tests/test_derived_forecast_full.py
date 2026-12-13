"""Branch coverage for derived_forecast.py helpers and compute functions."""
from __future__ import annotations

import datetime as dt

import pytest
from homeassistant.util import dt as dt_util

from custom_components.smhi_local.derived_forecast import (
    _cloud_altitude_from_series,
    _cloud_type,
    _feels_like,
    _iter_series_points,
    _normalize_entry,
    _parse_dt,
    _precip_event_value,
    _precip_period_text,
    _precip_type_label,
    _snow_share_text,
    _sunshine_factor,
    _symbol_to_condition,
    compute_current,
    compute_derived,
    is_night,
    nearest_entry,
)
from custom_components.smhi_local.formatting import _format_local_time as format_local_time
from custom_components.smhi_local.formatting import _relative_when_sv as relative_when_sv
from custom_components.smhi_local.formatting import _visibility_text as visibility_text


@pytest.fixture(autouse=True)
def _frozen_now(monkeypatch):
    """Freeze "now" so date/day boundaries cannot make these tests flaky."""
    fixed = dt.datetime(2026, 6, 20, 12, 0, tzinfo=dt.UTC)
    monkeypatch.setattr(dt_util, "utcnow", lambda: fixed)
    monkeypatch.setattr(dt_util, "now", lambda: fixed)


def _iso(offset_minutes: float = 0) -> str:
    return (dt_util.utcnow() + dt.timedelta(minutes=offset_minutes)).isoformat()


def _point(offset_minutes: float, **data) -> dict:
    ts = dt_util.utcnow() + dt.timedelta(minutes=offset_minutes)
    return {"time": ts.isoformat(), "data": data}


def _local_hhmm(value: dt.datetime) -> str:
    return dt_util.as_local(value).strftime("%H:%M")


# --- parsing helpers ------------------------------------------------------


def test_parse_dt_rejects_non_strings_and_empty_values():
    assert _parse_dt(None) is None
    assert _parse_dt("") is None
    assert _parse_dt(123) is None
    assert _parse_dt("2026-01-01T00:00:00+00:00") is not None


def test_iter_series_points_skips_invalid_entries():
    series = [
        None,
        {"time": _iso(0)},  # missing data
        {"data": {}},  # missing time
        {"time": "bad", "data": {}},  # unparseable time
        {"time": _iso(0), "data": {"air_temperature": 1.0}},
    ]
    points = _iter_series_points(series)
    assert len(points) == 1
    assert points[0][1]["air_temperature"] == 1.0


def test_normalize_entry_edge_cases():
    # snow1g entry without a usable timestamp
    assert _normalize_entry({"data": {"air_temperature": 1.0}}) is None

    # snow1g symbol/category values that cannot be coerced to int are kept as-is
    entry = _normalize_entry(
        {
            "time": _iso(0),
            "data": {"symbol_code": "not-int", "precipitation_category": "also-bad"},
        }
    )
    assert entry["data"]["symbol_code"] == "not-int"
    assert entry["data"]["precipitation_category"] == "also-bad"

    # legacy entries with missing name/values are skipped
    legacy = _normalize_entry(
        {
            "validTime": _iso(0),
            "parameters": [
                {"name": None, "values": [1]},
                {"name": "t", "values": []},
            ],
        }
    )
    assert legacy == {"time": legacy["time"], "data": {}}


# --- small helpers --------------------------------------------------------


def test_symbol_to_condition_supports_partly_and_fully_cloudy():
    assert _symbol_to_condition(3, night=False) == "partlycloudy"
    assert _symbol_to_condition(5, night=False) == "cloudy"


def test_feels_like_missing_temp_and_error_fallback():
    assert _feels_like(None, 1.0, 50.0) is None
    # wind cannot be converted -> fall back to plain temperature
    assert _feels_like(5.0, object(), 50.0) == 5.0


def test_precip_type_label_parse_fallbacks():
    # Unparseable category falls back to symbol lookup
    assert _precip_type_label({"precipitation_category": "bad"}) == "Okänd nederbörd"

    # Unparseable temperature is treated as 0.0 (below the rain override)
    label = _precip_type_label({"precipitation_category": 1, "air_temperature": "bad"})
    assert label == "Snö"

    # Snow category with warm temperature is reported as rain
    assert _precip_type_label({"precipitation_category": 1, "air_temperature": 5.0}) == "Regn"


def test_snow_share_text_parse_fallbacks():
    # Unparseable category -> treated as unknown, no snow share
    assert _snow_share_text({"precipitation_category": "bad"}) == "Ej tillämpligt"

    # Unparseable temperature -> treated as 0.0
    assert (
        _snow_share_text(
            {
                "precipitation_category": 7,
                "air_temperature": "bad",
                "precipitation_frozen_part": 40,
            }
        )
        == "40% snö"
    )

    # Unparseable frozen part -> treated as missing
    assert (
        _snow_share_text(
            {"precipitation_category": 7, "precipitation_frozen_part": "bad"}
        )
        == "Ej tillämpligt"
    )

    # Zero frozen part -> all rain
    assert (
        _snow_share_text({"precipitation_category": 7, "precipitation_frozen_part": 0})
        == "Allt regn"
    )


def test_precip_event_value_uses_median_when_deterministic_is_missing():
    assert _precip_event_value({"precipitation_amount_median": 0.5}) == 0.5


# --- precip period text ---------------------------------------------------


def test_precip_period_text_handles_empty_and_invalid_series():
    now_ts = dt_util.utcnow().timestamp()
    assert _precip_period_text([], now_ts) == "Ingen nederbörd"
    assert (
        _precip_period_text(
            [
                {},
                {"time": "bad", "data": {}},
                {"time": _iso(0)},  # missing data
            ],
            now_ts,
        )
        == "Ingen nederbörd"
    )


def test_precip_period_text_skips_ancient_dry_points_and_extends_wet_run():
    now = dt_util.utcnow()
    series = [
        {
            "time": (now + dt.timedelta(minutes=10)).isoformat(),
            "data": {"precipitation_amount_mean": 0.5, "probability_of_precipitation": 90},
        },
        {
            "time": (now - dt.timedelta(minutes=200)).isoformat(),
            "data": {"precipitation_amount_mean": 0.0},
        },
        {
            "time": (now - dt.timedelta(minutes=100)).isoformat(),
            "data": {"precipitation_amount_mean": 0.5, "probability_of_precipitation": 90},
        },
        {
            "time": (now - dt.timedelta(minutes=90)).isoformat(),
            "data": {"precipitation_amount_mean": 0.0},
        },
    ]
    text = _precip_period_text(series, now.timestamp())
    assert _local_hhmm(now + dt.timedelta(minutes=10)) in text
    assert _local_hhmm(now - dt.timedelta(minutes=90)) in text


def test_precip_period_text_single_wet_point_uses_default_step():
    now = dt_util.utcnow()
    wet = now + dt.timedelta(minutes=10)
    series = [
        {
            "time": wet.isoformat(),
            "data": {"precipitation_amount_mean": 0.5, "probability_of_precipitation": 90},
        }
    ]
    text = _precip_period_text(series, now.timestamp())
    # A lone wet point has no neighbour to measure against, so the event is
    # reported as one default hour long.
    assert _local_hhmm(wet) in text
    assert _local_hhmm(wet + dt.timedelta(hours=1)) in text


def test_precip_period_text_uses_next_step_when_trailing_dry_point_is_skipped():
    now = dt_util.utcnow()

    def entry(seconds: float, *, wet: bool) -> dict:
        data = (
            {"precipitation_amount_mean": 0.5, "probability_of_precipitation": 90}
            if wet
            else {"precipitation_amount_mean": 0.0}
        )
        return {"time": (now + dt.timedelta(seconds=seconds)).isoformat(), "data": data}

    # Non-monotonic order: the last wet point is followed by a dry point that is
    # older than one hour and therefore skipped, so the run reaches the end of
    # the list and the trailing interval is estimated from the next point.
    series = [
        entry(600, wet=True),
        entry(-6000, wet=False),
        entry(-5000, wet=True),
        entry(-4500, wet=False),
    ]
    text = _precip_period_text(series, now.timestamp())
    assert _local_hhmm(now + dt.timedelta(seconds=600)) in text
    # The wet run is extended by the 500 s gap to the skipped dry point.
    assert _local_hhmm(now + dt.timedelta(seconds=-4500)) in text


def test_precip_period_text_defaults_to_one_hour_when_neighbour_gaps_are_invalid():
    now = dt_util.utcnow()

    def entry(seconds: float, *, wet: bool) -> dict:
        data = (
            {"precipitation_amount_mean": 0.5, "probability_of_precipitation": 90}
            if wet
            else {"precipitation_amount_mean": 0.0}
        )
        return {"time": (now + dt.timedelta(seconds=seconds)).isoformat(), "data": data}

    # The skipped trailing dry point is both before the last wet point (negative
    # next gap) and more than six hours from it, so neither neighbour yields a
    # usable step and the one-hour default must be used.
    series = [
        entry(600, wet=True),
        entry(-5000, wet=True),
        entry(-6000, wet=False),
    ]
    text = _precip_period_text(series, now.timestamp())
    assert _local_hhmm(now + dt.timedelta(seconds=600)) in text
    # -5000 s + 3600 s default = -1400 s
    assert _local_hhmm(now + dt.timedelta(seconds=-1400)) in text


# --- sunshine factor ------------------------------------------------------


def test_sunshine_factor_edge_branches():
    # Bad symbol -> 0, no cloud info -> no direct sun
    assert _sunshine_factor({"symbol_code": "bad"}) == 0.0

    # Bad layer value is ignored; other layers still contribute
    assert 0.0 <= _sunshine_factor(
        {"low_type_cloud_area_fraction": "bad", "high_type_cloud_area_fraction": 2}
    ) <= 1.0

    # Sentinel layer value is ignored
    assert 0.0 <= _sunshine_factor({"low_type_cloud_area_fraction": -8}) <= 1.0

    # Symbol fallback for partly cloudy
    assert _sunshine_factor({"symbol_code": 2}) == 0.5

    # Bad precipitation category is treated as none
    assert 0.0 <= _sunshine_factor(
        {"cloud_area_fraction": 4, "precipitation_category": "bad"}
    ) <= 1.0

    # Precip symbol caps direct sun
    assert _sunshine_factor({"cloud_area_fraction": 0, "symbol_code": 18}) == 0.15


# --- cloud type -----------------------------------------------------------


def test_cloud_type_extreme_vertical_without_thunder():
    data = {
        "low_type_cloud_area_fraction": 8,
        "cloud_base_altitude": 1000,
        "cloud_top_altitude": 6000,
        "thunderstorm_probability": 0,
    }
    assert "Nimbostratus" in _cloud_type(data)


def test_cloud_type_low_dominates_all_thicknesses_and_fallback():
    base = {"low_type_cloud_area_fraction": 5}
    assert "Cumulus" in _cloud_type(
        {**base, "cloud_base_altitude": 1000, "cloud_top_altitude": 3000}
    )
    assert "Stratocumulus" in _cloud_type(
        {**base, "cloud_base_altitude": 1000, "cloud_top_altitude": 2000}
    )
    assert "Stratus" in _cloud_type(
        {**base, "cloud_base_altitude": 1000, "cloud_top_altitude": 1300}
    )
    assert _cloud_type(base) == "Låga moln"


def test_cloud_type_medium_dominates_all_thicknesses_and_fallback():
    base = {"medium_type_cloud_area_fraction": 5}
    assert "Altostratus" in _cloud_type(
        {**base, "cloud_base_altitude": 3000, "cloud_top_altitude": 5500}
    )
    assert "Altocumulus" in _cloud_type(
        {**base, "cloud_base_altitude": 3000, "cloud_top_altitude": 4000}
    )
    assert _cloud_type(base) == "Medelhöga moln"


def test_cloud_type_high_dominates_all_thicknesses_and_fallback():
    base = {"high_type_cloud_area_fraction": 5}
    assert "Cirrus" in _cloud_type(
        {**base, "cloud_base_altitude": 7000, "cloud_top_altitude": 7200}
    )
    assert "Cirrostratus" in _cloud_type(
        {**base, "cloud_base_altitude": 7000, "cloud_top_altitude": 8000}
    )
    assert "Cirrocumulus" in _cloud_type(
        {**base, "cloud_base_altitude": 7000, "cloud_top_altitude": 9000}
    )
    assert _cloud_type(base) == "Höga moln"


def test_cloud_type_unknown_when_no_layer_dominates():
    assert _cloud_type({"low_type_cloud_area_fraction": -1}) == "Okänt"


def test_cloud_altitude_from_series_skips_invalid_entries():
    now = dt_util.utcnow()
    series = [
        None,
        {"time": now.isoformat()},  # missing data
        {"data": {"cloud_base_altitude": 1000}},  # missing time
        {"time": "bad", "data": {"cloud_base_altitude": 1000}},
        {"time": now.isoformat(), "data": {"cloud_base_altitude": 1200}},
        # valid but farther from now -> must not replace the nearest value
        {"time": (now + dt.timedelta(minutes=5)).isoformat(), "data": {"cloud_base_altitude": 900}},
    ]
    assert (
        _cloud_altitude_from_series(series, "cloud_base_altitude", now.timestamp()) == 1200.0
    )


# --- compute_derived ------------------------------------------------------


def _derived(series, now_ts, **overrides):
    kwargs = dict(
        hass=object(),
        strang_hours=None,
        strang_last_hour_end=None,
        sunshine_hours_today_func=lambda *a, **k: {"sunshine_hours_today": 0.0},
        now_ts=now_ts,
        bad_visibility_km=10.0,
        format_local_time=format_local_time,
        visibility_text=visibility_text,
        relative_when_sv=relative_when_sv,
    )
    kwargs.update(overrides)
    return compute_derived(series, **kwargs)


def test_compute_derived_skips_invalid_points_and_bad_thunder_value():
    now_ts = dt_util.utcnow().timestamp()
    series = [
        None,
        {},
        {"time": _iso(0)},  # missing data
        {"time": "bad", "data": {}},  # unparseable time
        _point(10, thunderstorm_probability="bad"),
        _point(20, thunderstorm_probability=10, symbol_code=1),
    ]
    out = _derived(series, now_ts)
    assert out["thunder_risk_12h"] == 10
    assert out["thunder_risk_text"].startswith("Liten åskrisk")


def test_compute_derived_high_thunder_risk():
    now_ts = dt_util.utcnow().timestamp()
    out = _derived([_point(10, thunderstorm_probability=60, symbol_code=1)], now_ts)
    assert out["thunder_risk_12h"] == 60
    assert "Hög åskrisk" in out["thunder_risk_text"]


def test_compute_derived_precip_single_point_uses_default_interval():
    now_ts = dt_util.utcnow().timestamp()
    out = _derived(
        [_point(60, precipitation_amount_mean=1.0, probability_of_precipitation=90)],
        now_ts,
    )
    # No neighbour to measure against -> one default hour.
    assert out["precip_next_12h"] == 1.0


def test_compute_derived_precip_interval_guards_fall_back_to_one_hour():
    now_ts = dt_util.utcnow().timestamp()
    # Points 10 h apart: next-gap guard fails for the first point and
    # previous-gap guard fails for the last, so both use the 1 h default.
    series = [
        _point(60, precipitation_amount_mean=1.0, probability_of_precipitation=90),
        _point(660, precipitation_amount_mean=1.0, probability_of_precipitation=90),
    ]
    out = _derived(series, now_ts)
    assert out["precip_next_12h"] == 2.0


def test_compute_derived_multiple_thunder_symbols_keep_first_time():
    now_ts = dt_util.utcnow().timestamp()
    series = [
        _point(30, symbol_code=11),
        _point(60, symbol_code=21),
    ]
    out = _derived(series, now_ts)
    assert out["thunder_risk_12h"] == 0
    assert out["thunder_risk_text"] != "Ingen åskrisk"


def test_compute_derived_old_wet_point_is_not_treated_as_ongoing():
    now_ts = dt_util.utcnow().timestamp()
    out = _derived(
        [
            _point(-120, precipitation_amount_mean=0.5, probability_of_precipitation=90),
            _point(60, air_temperature=1.0),
        ],
        now_ts,
    )
    # Two hours before now is outside the ongoing-event window.
    assert out["next_precip_type"] == "Ingen nederbörd väntas"
    assert "next_precip_time_iso" not in out


# --- is_night / nearest_entry --------------------------------------------


def test_is_night_without_datetime_uses_hour_fallback(monkeypatch):
    fixed = dt.datetime(2026, 1, 1, 12, 0, tzinfo=dt.UTC)
    monkeypatch.setattr(dt_util, "now", lambda: fixed)
    assert is_night(None, object()) is False

    monkeypatch.setattr(dt_util, "now", lambda: fixed.replace(hour=3))
    assert is_night(None, object()) is True


def test_is_night_bad_coordinates_fall_back_without_crashing(monkeypatch):
    fixed = dt.datetime(2026, 1, 1, 12, 0, tzinfo=dt.UTC)
    monkeypatch.setattr(dt_util, "now", lambda: fixed)
    # 12:00 UTC is 13:00 in Stockholm, so the hour fallback reports daytime.
    assert is_night(fixed, object(), latitude="bad", longitude=13.0) is False


def test_nearest_entry_skips_invalid_entries():
    now = dt_util.utcnow()
    series = [
        None,
        {"data": {}},
        {"time": "bad", "data": {}},
        {"time": now.isoformat(), "data": {"air_temperature": 1.0}},
    ]
    nearest = nearest_entry(series, now.timestamp())
    assert nearest == series[-1]


# --- compute_current ------------------------------------------------------


def _current(entry_data, *, series=(), last_base=None, last_top=None):
    now = dt_util.utcnow()
    entry = {"time": now.isoformat(), "data": entry_data}
    return compute_current(
        series,
        entry,
        hass=object(),
        now_ts=now.timestamp(),
        last_cloud_base=last_base,
        last_cloud_top=last_top,
        is_night_func=lambda dt, hass: False,
        condition_sv={},
        wind_direction_sv=lambda deg: "N",
    )


def test_compute_current_handles_bad_cloud_values():
    bundle, _base, _top = _current(
        {
            "symbol_code": 3,
            "cloud_area_fraction": "bad",
            "low_type_cloud_area_fraction": 4,
            "medium_type_cloud_area_fraction": 9999,
            "high_type_cloud_area_fraction": "bad",
        }
    )
    assert bundle["cloud_cover_pct"] is None
    assert bundle["low_cloud_pct"] == 50
    assert bundle["medium_cloud_pct"] is None
    assert bundle["high_cloud_pct"] is None


def test_compute_current_cloud_cover_fallback_field():
    bundle, _base, _top = _current({"symbol_code": 3, "cloud_cover": 4})
    assert bundle["cloud_cover_pct"] == 50

    bundle2, _base, _top = _current({"symbol_code": 3, "cloud_cover": "bad"})
    assert bundle2["cloud_cover_pct"] is None


def test_compute_current_altitude_sources_series_and_cache():
    now = dt_util.utcnow()
    series = [
        {
            "time": now.isoformat(),
            "data": {"cloud_base_altitude": 1000, "cloud_top_altitude": 2000},
        }
    ]
    bundle, base, top = _current({"symbol_code": 3}, series=series)
    assert bundle["cloud_altitude_source"] == "series/series"
    assert (base, top) == (1000.0, 2000.0)

    bundle2, base2, top2 = _current(
        {"symbol_code": 3}, series=[], last_base=800.0, last_top=900.0
    )
    assert bundle2["cloud_altitude_source"] == "cache/cache"
    assert (base2, top2) == (800.0, 900.0)


def test_compute_current_without_entry_returns_held_altitudes():
    assert compute_current(
        [],
        None,
        hass=object(),
        now_ts=dt_util.utcnow().timestamp(),
        last_cloud_base=1.0,
        last_cloud_top=2.0,
        is_night_func=lambda dt, hass: False,
        condition_sv={},
        wind_direction_sv=lambda deg: "N",
    ) == ({}, 1.0, 2.0)
