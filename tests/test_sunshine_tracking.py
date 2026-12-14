"""Sunshine-hours-today: the total must not shrink as the day goes by.

SMHI's forecast series only holds the current hour and onwards, so the part
of the day that has already passed is tracked in ``sunshine_history``.
"""
from __future__ import annotations

import asyncio
import datetime as dt

import pytest
from freezegun import freeze_time
from homeassistant.util import dt as dt_util

from custom_components.smhi_local.derived_forecast import (
    SUNSHINE_TRACK_MAX_GAP_S,
    compute_sunshine_hours_today,
    update_sunshine_history,
)

from .test_coordinator import FakeSession, make_coordinator


def _day(h: int, m: int = 0) -> dt.datetime:
    return dt.datetime(2026, 12, 13, h, m, tzinfo=dt_util.get_default_time_zone())


def _point(when: dt.datetime, *, sunny: bool) -> dict:
    return {
        "time": when.astimezone(dt.UTC).isoformat(),
        "data": {
            "cloud_area_fraction": 0.0 if sunny else 8.0,
            "low_type_cloud_area_fraction": 0.0 if sunny else 8.0,
            "medium_type_cloud_area_fraction": 0.0,
            "high_type_cloud_area_fraction": 0.0,
            "symbol_code": 1 if sunny else 6,
        },
    }


def _series(start: dt.datetime, hours: int, *, sunny: bool) -> list[dict]:
    return [_point(start + dt.timedelta(hours=i), sunny=sunny) for i in range(hours)]


def _day_only(_dt, _hass=None):
    return False


def _night_only(_dt, _hass=None):
    return True


def test_update_credits_elapsed_time_using_nowcast_factor():
    series = _series(_day(10), 6, sunny=True)
    hist = update_sunshine_history(
        None, series=series, hass=None, is_night_func=_day_only, now=_day(10, 0)
    )
    assert hist["date"] == "2026-12-13"
    assert hist["hours"] == {}  # first call only starts the clock

    hist = update_sunshine_history(
        hist, series=series, hass=None, is_night_func=_day_only, now=_day(10, 10)
    )
    assert hist["hours"] == {"10": pytest.approx(10 / 60, abs=1e-3)}


def test_update_credits_nothing_when_overcast_or_night():
    cloudy = _series(_day(10), 6, sunny=False)
    hist = update_sunshine_history(None, series=cloudy, hass=None, is_night_func=_day_only, now=_day(10, 0))
    hist = update_sunshine_history(hist, series=cloudy, hass=None, is_night_func=_day_only, now=_day(10, 5))
    assert hist["hours"] == {}

    sunny = _series(_day(10), 6, sunny=True)
    hist = update_sunshine_history(None, series=sunny, hass=None, is_night_func=_night_only, now=_day(3, 0))
    hist = update_sunshine_history(hist, series=sunny, hass=None, is_night_func=_night_only, now=_day(3, 5))
    assert hist["hours"] == {}


def test_update_skips_stale_series_but_keeps_the_clock_moving():
    series = _series(_day(10), 6, sunny=True)
    hist = update_sunshine_history(None, series=series, hass=None, is_night_func=_day_only, now=_day(10, 0))
    hist = update_sunshine_history(
        hist, series=series, hass=None, is_night_func=_day_only, fresh=False, now=_day(10, 5)
    )
    assert hist["hours"] == {}
    assert hist["last_ts"] == _day(10, 5).timestamp()


def test_update_does_not_invent_sunshine_for_unknown_time():
    series = _series(_day(10), 6, sunny=True)
    hist = update_sunshine_history(None, series=series, hass=None, is_night_func=_day_only, now=_day(10, 0))
    # HA was down for two hours.
    hist = update_sunshine_history(hist, series=series, hass=None, is_night_func=_day_only, now=_day(12, 0))
    assert hist["hours"] == {}
    assert SUNSHINE_TRACK_MAX_GAP_S == 1800
    # A longer, configured poll interval widens the allowed gap.
    hist = update_sunshine_history(
        hist, series=series, hass=None, is_night_func=_day_only, max_gap_s=7200, now=_day(12, 30)
    )
    assert hist["hours"]["12"] == pytest.approx(0.5, abs=1e-3)  # 12:00-12:30 credited to hour 12


def test_update_ignores_same_timestamp_and_empty_series():
    series = _series(_day(10), 6, sunny=True)
    hist = update_sunshine_history(None, series=series, hass=None, is_night_func=_day_only, now=_day(10, 0))
    again = update_sunshine_history(hist, series=series, hass=None, is_night_func=_day_only, now=_day(10, 0))
    assert again["hours"] == {}
    empty = update_sunshine_history(again, series=[], hass=None, is_night_func=_day_only, now=_day(10, 5))
    assert empty["hours"] == {}


def test_update_handles_malformed_history_values():
    series = _series(_day(10), 6, sunny=True)
    bad = {"date": "2026-12-13", "started": "2026-12-13T10:00:00+01:00", "last_ts": "bad", "hours": "bad"}
    hist = update_sunshine_history(bad, series=series, hass=None, is_night_func=_day_only, now=_day(10, 10))
    assert hist["date"] == "2026-12-13"
    assert hist["hours"] == {}


def test_history_flat_numeric_legacy_format_is_supported():
    # legacy flat-total history (numeric) should still contribute.
    # Series: 12:00,13:00,14:00 (3 points, last slot defaults to 1h => covers to 15:00).
    # Now 12:30 => remaining daylight: 0.5 (rest of 12:00 slot) + 1.0 + 1.0 = 2.5h.
    legacy = {"date": "2026-12-13", "started": "2026-12-13T00:00:00+01:00", "hours": 1.25}
    with freeze_time("2026-12-13 12:30:00+01:00"):
        result = compute_sunshine_hours_today(
            _series(_day(12), 3, sunny=True),
            None,
            is_night_func=_day_only,
            history=legacy,
        )
    assert result["sunshine_source"] == "smhi_cloud_tracked"
    assert result["sunshine_tracked_hours"] == 1.25
    assert result["sunshine_forecast_remaining_hours"] == 2.5
    assert result["sunshine_hours_today"] == 3.8


@freeze_time("2026-12-13 12:30:00+01:00")
def test_history_ignores_malformed_bucket_entries():
    # Bad per-hour values are ignored; valid ones still count.
    # Remaining from 12:30 over 12:00,13:00,14:00 series = 2.5h.
    history = {
        "date": "2026-12-13",
        "started": "2026-12-13T00:00:00+01:00",
        "hours": {"10": 0.5, "bad": "x", "11": "nope"},
    }
    result = compute_sunshine_hours_today(
        _series(_day(12), 3, sunny=True),
        None,
        is_night_func=_day_only,
        history=history,
    )
    assert result["sunshine_tracked_hours"] == 0.5
    assert result["sunshine_forecast_remaining_hours"] == 2.5
    assert result["sunshine_hours_today"] == 3.0


@freeze_time("2026-12-13 12:30:00+01:00")
def test_history_ignores_non_dict_non_numeric_hours():
    history = {"date": "2026-12-13", "started": "2026-12-13T00:00:00+01:00", "hours": "bad"}
    result = compute_sunshine_hours_today(
        _series(_day(12), 3, sunny=True),
        None,
        is_night_func=_day_only,
        history=history,
    )
    assert result["sunshine_source"] == "smhi_cloud_tracked"
    assert result["sunshine_tracked_hours"] == 0.0


@freeze_time("2026-12-13 12:30:00+01:00")
def test_cloud_estimate_uses_symbol_fallback_for_cloudy_symbol_without_fractions():
    # No cloud fraction fields: symbol 4 falls back to factor 0.1.
    series = [
        {
            "time": _day(12).astimezone(dt.UTC).isoformat(),
            "data": {"symbol_code": 4},
        }
    ]
    result = compute_sunshine_hours_today(series, None, is_night_func=_day_only, history=None)
    assert result["sunshine_source"] == "smhi_cloud_estimate"
    assert result["sunshine_hours_today"] == 0.1


def test_update_starts_over_on_a_new_day():
    series = _series(_day(10), 6, sunny=True)
    hist = update_sunshine_history(None, series=series, hass=None, is_night_func=_day_only, now=_day(10, 0))
    hist = update_sunshine_history(hist, series=series, hass=None, is_night_func=_day_only, now=_day(10, 10))
    assert hist["hours"]
    tomorrow = _day(10, 20) + dt.timedelta(days=1)
    fresh = update_sunshine_history(hist, series=series, hass=None, is_night_func=_day_only, now=tomorrow)
    assert fresh["date"] == "2026-12-14"
    assert fresh["hours"] == {}
    assert fresh["last_ts"] == tomorrow.timestamp()


def _history(hours: dict[str, float]) -> dict:
    return {"date": "2026-12-13", "started": "2026-12-13T00:00:00+01:00", "last_ts": 0.0, "hours": hours}


@freeze_time("2026-12-13 11:00:00+01:00")
def test_total_is_what_already_happened_plus_the_forecast_remainder():
    # The series only has now-onwards (11:00-14:00), like the real SMHI response.
    series = _series(_day(11), 3, sunny=True)
    result = compute_sunshine_hours_today(
        series, None, is_night_func=_day_only, history=_history({"09": 0.5, "10": 0.8})
    )
    assert result["sunshine_source"] == "smhi_cloud_tracked"
    assert result["sunshine_tracked_hours"] == 1.3
    assert result["sunshine_forecast_remaining_hours"] == 3.0
    assert result["sunshine_hours_today"] == 4.3  # 1.3 happened + 3.0 still to come
    assert result["sunshine_observed_hours"] is None
    assert result["sunshine_tracking_started"] == "2026-12-13T00:00:00+01:00"


def test_total_stays_put_as_the_day_goes_by():
    """The reported bug: with a steady forecast the sensor fell hour by hour."""
    # The forecast is steady and ends when the sun sets (14:00 in this test).
    def series_for(start):
        return _series(start, 14 - start.hour, sunny=True)

    hist = None
    totals = []
    for minutes in range(0, 6 * 60, 5):
        now = _day(8) + dt.timedelta(minutes=minutes)
        with freeze_time(now.astimezone(dt.UTC)):
            series = series_for(now.replace(minute=0, second=0, microsecond=0))
            hist = update_sunshine_history(hist, series=series, hass=None, is_night_func=_day_only)
            totals.append(
                compute_sunshine_hours_today(
                    series, None, is_night_func=_day_only, history=hist
                )["sunshine_hours_today"]
            )
    assert max(totals) - min(totals) <= 0.1  # flat, not a staircase down to zero


@freeze_time("2026-12-13 12:30:00+01:00")
def test_strang_owns_completed_hours_and_tracking_only_fills_the_lag():
    series = _series(_day(12), 3, sunny=False)
    last_end = _day(10).astimezone(dt.UTC).isoformat()
    result = compute_sunshine_hours_today(
        series,
        None,
        strang_hours=1.5,
        strang_last_hour_end=last_end,
        is_night_func=_day_only,
        # Buckets before 10:00 belong to STRÅNG and must not be counted twice.
        history=_history({"08": 0.9, "09": 0.9, "10": 0.4, "11": 0.5}),
    )
    assert result["sunshine_source"] == "smhi_strang_plus_forecast"
    assert result["sunshine_observed_hours"] == 1.5
    assert result["sunshine_tracked_hours"] == 0.9
    assert result["sunshine_hours_today"] == 2.4  # 1.5 + 0.9, overcast remainder is 0


@freeze_time("2026-12-13 12:30:00+01:00")
def test_strang_without_known_last_hour_does_not_double_count_tracking():
    result = compute_sunshine_hours_today(
        _series(_day(12), 3, sunny=False),
        None,
        strang_hours=2.0,
        strang_last_hour_end=None,
        is_night_func=_day_only,
        history=_history({"10": 0.4}),
    )
    assert result["sunshine_tracked_hours"] == 0.0
    assert result["sunshine_hours_today"] == 2.0


@freeze_time("2026-12-13 12:30:00+01:00")
def test_strang_lag_gap_uses_forecast_when_history_missing():
    # STRÅNG ended at 11:00 local, now is 12:30 local and no tracking history exists.
    # Legacy fallback fills the gap from the last STRÅNG hour using forecast:
    # 11:00-12:00 + 12:00-13:00 + 13:00-14:00 + 14:00-15:00 = 4.0h.
    series = _series(_day(10), 5, sunny=True)  # 10:00..14:00 (last slot 14:00-15:00)
    last_end = _day(11).astimezone(dt.UTC).isoformat()  # 11:00 local == 10:00 UTC
    result = compute_sunshine_hours_today(
        series,
        None,
        strang_hours=2.0,
        strang_last_hour_end=last_end,
        is_night_func=_day_only,
        history=None,
    )
    assert result["sunshine_observed_hours"] == 2.0
    assert result["sunshine_tracked_hours"] == 0.0
    assert result["sunshine_forecast_remaining_hours"] == 4.0
    assert result["sunshine_hours_today"] == 6.0


@freeze_time("2026-12-13 12:30:00+01:00")
def test_history_from_another_day_is_ignored():
    stale = {"date": "2026-12-12", "started": None, "last_ts": 0.0, "hours": {"10": 9.0}}
    result = compute_sunshine_hours_today(
        _series(_day(12), 3, sunny=True), None, is_night_func=_day_only, history=stale
    )
    assert result["sunshine_source"] == "smhi_cloud_estimate"  # legacy path


def test_coordinator_tracks_sunshine_and_persists_it_with_the_cache():
    coord = make_coordinator(FakeSession())
    first = asyncio.run(coord._async_update_data())
    hist = first["sunshine_history"]
    assert hist["date"] == dt_util.now().date().isoformat()
    assert hist["last_ts"] is not None

    second = asyncio.run(coord._async_update_data())
    # The history is carried from update to update inside the persisted cache.
    assert second["sunshine_history"]["started"] == hist["started"]
    assert second["sunshine_history"]["last_ts"] >= hist["last_ts"]
    assert "sunshine_tracked_hours" in coord.derived_bundle()
