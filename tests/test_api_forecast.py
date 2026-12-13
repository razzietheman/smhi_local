"""Tests for SMHI forecast/STRÅNG helpers."""
from __future__ import annotations

import asyncio
import datetime as dt

from custom_components.smhi_local import api_forecast as api


class _Resp:
    def __init__(self, status=200, payload=None, reason=""):
        self.status = status
        self._payload = payload
        self.reason = reason

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self):
        return self._payload


class _Session:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0

    def get(self, url, timeout=None):
        self.calls += 1
        if not self._responses:
            raise AssertionError("No more fake responses queued")
        next_item = self._responses.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        return next_item


def test_fetch_strang_http_404_and_non_200(monkeypatch):
    monkeypatch.setattr(api, "_TRANSIENT_RETRY_DELAYS", (0, 0))
    # 503 is transient and retried (1 + 2 retries) before giving up.
    session = _Session([_Resp(404), _Resp(503), _Resp(503), _Resp(503)])
    out404 = asyncio.run(api.async_fetch_strang_sunshine_today(session, 58.39, 13.84))
    out503 = asyncio.run(api.async_fetch_strang_sunshine_today(session, 58.39, 13.84))
    assert out404["strang_sunshine_status"] == "not_available"
    assert out503["strang_sunshine_status"] == "http_503"


def test_fetch_strang_network_error_reports(monkeypatch):
    monkeypatch.setattr(api, "_TRANSIENT_RETRY_DELAYS", (0, 0))
    errors = []
    # TimeoutError is transient and retried (1 + 2 retries) before giving up.
    session = _Session([TimeoutError("slow"), TimeoutError("slow"), TimeoutError("slow")])
    out = asyncio.run(api.async_fetch_strang_sunshine_today(session, 58.39, 13.84, report_error=lambda k, m: errors.append((k, m))))
    assert out["strang_sunshine_status"] == "error"
    assert errors and errors[0][0] == "strang"


def test_fetch_strang_ignores_out_of_range_value_for_today():
    from homeassistant.util import dt as dt_util

    # A row for the current local hour with an out-of-range value must be
    # skipped by the 0..60 guard instead of being counted.
    hour_start = dt_util.now().replace(minute=0, second=0, microsecond=0)
    session = _Session([_Resp(200, [{"date_time": hour_start.isoformat(), "value": 999}])])
    out = asyncio.run(api.async_fetch_strang_sunshine_today(session, 58.39, 13.84))
    assert out["strang_sunshine_status"] in ("no_data", "ok")
    assert out["strang_sunshine_today_hours"] in (None, 0.0)


def test_fetch_snow1g_http_error_and_success():
    errors = []
    session = _Session([_Resp(500, {}, reason="boom"), _Resp(200, {
        "timeSeries": [{"time": "2026-01-01T00:00:00Z", "data": {"air_temperature": 1.0}}],
        "createdTime": "c",
        "referenceTime": "r",
        "geometry": {"coordinates": [[13.84, 58.39]]},
    })])
    bad = asyncio.run(api.async_fetch_snow1g(session, "u", normalize_entry=lambda x: {"time": x["time"], "data": x["data"]}, report_error=lambda k,m: errors.append((k,m))))
    good = asyncio.run(api.async_fetch_snow1g(session, "u", normalize_entry=lambda x: {"time": x["time"], "data": x["data"]}, report_error=lambda k,m: errors.append((k,m))))
    assert bad is None
    assert good is not None
    assert good["timeSeries"][0]["data"]["air_temperature"] == 1.0
    assert ("snow1g", "HTTP 500 boom") in errors


def test_fetch_snow1g_empty_series_reports():
    errors = []
    session = _Session([_Resp(200, {"timeSeries": []})])
    out = asyncio.run(api.async_fetch_snow1g(session, "u", normalize_entry=lambda x: x, report_error=lambda k,m: errors.append((k,m))))
    assert out is None
    assert ("snow1g", "tom timeSeries") in errors


def test_fetch_fire_no_usable_parameters_returns_none():
    session = _Session([_Resp(200, {
        "approvedTime": "a",
        "referenceTime": "r",
        "geometry": {},
        "timeSeries": [{"validTime": "2026-01-01T00:00:00Z", "parameters": [{"name": "fwiindex", "values": [9999]}]}],
    })])
    out = asyncio.run(api.async_fetch_fire(session, "u"))
    assert out is None


def test_fetch_warnings_shapes_and_errors(monkeypatch):
    monkeypatch.setattr(api, "_TRANSIENT_RETRY_DELAYS", (0, 0))
    # 503 is transient and retried (1 + 2 retries) before giving up.
    session = _Session([
        _Resp(200, [{"id": 1}]),
        _Resp(200, {"not": "a list"}),
        _Resp(503, None, reason="x"),
        _Resp(503, None, reason="x"),
        _Resp(503, None, reason="x"),
    ])
    ok = asyncio.run(api.async_fetch_warnings(session, "u"))
    bad_shape = asyncio.run(api.async_fetch_warnings(session, "u"))
    http_err = asyncio.run(api.async_fetch_warnings(session, "u", report_error=lambda *_: None))
    assert ok == [{"id": 1}]
    assert bad_shape is None
    assert http_err is None


def test_fetch_snow1g_discards_unparseable_entries_without_report_error():
    # normalize_entry returning falsy must skip the row; with no report_error
    # the empty-series path must stay silent.
    session = _Session([_Resp(200, {"timeSeries": [{"bad": True}]})])
    out = asyncio.run(
        api.async_fetch_snow1g(session, "u", normalize_entry=lambda _item: None)
    )
    assert out is None


def test_fetch_fire_empty_series_and_nearest_entry_wins():
    from homeassistant.util import dt as dt_util

    # No valid timestamps -> no best entry, so nothing usable is returned.
    session = _Session([_Resp(200, {"timeSeries": []})])
    assert asyncio.run(api.async_fetch_fire(session, "u")) is None

    # A farther second entry must not replace the nearest one.
    base = dt_util.now()
    session = _Session([_Resp(200, {
        "timeSeries": [
            {
                "validTime": base.isoformat(),
                "parameters": [{"name": "fwiindex", "values": [2]}],
            },
            {
                "validTime": (base + dt.timedelta(days=2)).isoformat(),
                "parameters": [{"name": "fwiindex", "values": [9]}],
            },
        ]
    })])
    out = asyncio.run(api.async_fetch_fire(session, "u"))
    assert out is not None
    assert out["data"]["fwiindex"] == 2


def test_fetch_warnings_network_error_without_report_error(monkeypatch):
    monkeypatch.setattr(api, "_TRANSIENT_RETRY_DELAYS", (0, 0))
    session = _Session([TimeoutError("x"), TimeoutError("x"), TimeoutError("x")])
    assert asyncio.run(api.async_fetch_warnings(session, "u")) is None
