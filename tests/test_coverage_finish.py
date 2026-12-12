"""Targeted tests to push selected modules to (near) 100% coverage."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace

from homeassistant.util import dt as dt_util

from custom_components.smhi_local import api_forecast
from custom_components.smhi_local.api_forecast import async_fetch_strang_sunshine_today
from custom_components.smhi_local.weather import SmhiWeatherEntity, async_setup_entry


class _Resp:
    def __init__(self, status=200, reason="OK", payload=None, *, json_exc=None):
        self.status = status
        self.reason = reason
        self._payload = payload
        self._json_exc = json_exc

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self):
        if self._json_exc:
            raise self._json_exc
        return self._payload


class _Session:
    def __init__(self, responses):
        self._responses = list(responses)

    def get(self, url, timeout=None):
        return self._responses.pop(0)


def _iso(hours=0):
    return (dt_util.utcnow() + timedelta(hours=hours)).isoformat()


def test_strang_skips_bad_rows_and_bad_values(monkeypatch):
    """Cover STRÅNG row parsing guards (non-dict/bad ts/wrong day/None/bad float)."""
    fixed_utc = dt_util.parse_datetime("2026-06-01T20:30:00+00:00")
    assert fixed_utc is not None
    monkeypatch.setattr(api_forecast.dt_util, "utcnow", lambda: fixed_utc)

    now_local = api_forecast.dt_util.as_local(fixed_utc)
    start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc = dt_util.as_utc(start_local)

    # Choose completed local-day hours so the test is timezone-deterministic.
    valid = start_utc + timedelta(hours=1)  # local 01:00
    if valid + timedelta(hours=3) > fixed_utc:
        valid = start_utc

    rows = [
        "not-a-dict",  # non-dict row
        {"date_time": "not-a-datetime", "value": 10},  # parse fails
        {"date_time": (valid - timedelta(days=1)).isoformat(), "value": 10},  # wrong day
        {"date_time": valid.isoformat(), "value": None},  # missing value
        {"date_time": (valid + timedelta(hours=1)).isoformat(), "value": "bad"},  # bad float
        {"date_time": (valid + timedelta(hours=2)).isoformat(), "value": 30},  # valid
    ]
    session = _Session([_Resp(200, "OK", rows)])
    out = asyncio.run(async_fetch_strang_sunshine_today(session, 58.0, 13.0))
    assert out["strang_sunshine_status"] == "ok"
    assert out["strang_sunshine_samples"] == 1
    assert out["strang_sunshine_today_hours"] == 0.5


def test_weather_async_setup_entry_calls_add_entities():
    hass = SimpleNamespace()
    coord = SimpleNamespace()
    entry = SimpleNamespace(entry_id="eid123", runtime_data=coord, data={"name": "SMHI Skövde"})
    added = {}

    def _add(entities):
        added["entities"] = entities

    asyncio.run(async_setup_entry(hass, entry, _add))
    assert len(added["entities"]) == 1
    assert isinstance(added["entities"][0], SmhiWeatherEntity)


def test_weather_hourly_and_daily_none_and_skip_paths():
    coord = SimpleNamespace(
        latitude=58.39,
        longitude=13.84,
        data_is_stale=False,
        last_update_success=True,
        source_data={"timeSeries": []},
        status_bundle=lambda: {},
        current_bundle=lambda: {},
    )
    ent = SmhiWeatherEntity(coord, SimpleNamespace(entry_id="abc"), "SMHI")

    # no series -> None
    assert asyncio.run(ent.async_forecast_hourly()) is None
    assert asyncio.run(ent.async_forecast_daily()) is None

    # daily: temp None should be skipped, valid point still aggregated
    coord.source_data = {
        "timeSeries": [
            {"time": _iso(1), "data": {"air_temperature": None, "symbol_code": 2}},
            {"time": _iso(2), "data": {"air_temperature": 5.0, "symbol_code": 2, "precipitation_amount_mean": 0.0}},
        ]
    }
    daily = asyncio.run(ent.async_forecast_daily())
    assert daily is not None
    assert len(daily) >= 1
