"""SMHI forecast/analysis API helpers (snow1g, fire, warnings, STRÅNG)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout
from homeassistant.util import dt as dt_util

from .const import STRANG_BASE, STRANG_SUNSHINE_PARAM

_LOGGER = logging.getLogger(__name__)

_TRANSIENT_HTTP_STATUSES = {429, 502, 503, 504}
_TRANSIENT_RETRY_DELAYS = (1, 3)


def _is_transient_http_status(status: int) -> bool:
    return status in _TRANSIENT_HTTP_STATUSES


async def _get_json_with_retry(
    session: ClientSession,
    url: str,
    *,
    timeout_total: int = 20,
):
    """GET JSON with small retry for transient HTTP/network failures.

    Returns (status, reason, payload_or_none, error_or_none).
    """
    last_error: Exception | None = None
    attempts = len(_TRANSIENT_RETRY_DELAYS) + 1
    for attempt in range(attempts):
        try:
            async with session.get(url, timeout=ClientTimeout(total=timeout_total)) as resp:
                status = int(resp.status)
                reason = str(getattr(resp, "reason", "") or "").strip()
                if _is_transient_http_status(status) and attempt < attempts - 1:
                    await asyncio.sleep(_TRANSIENT_RETRY_DELAYS[attempt])
                    continue
                if status != 200:
                    return status, reason, None, None
                return status, reason, await resp.json(), None
        except (TimeoutError, ClientError) as ex:
            last_error = ex
            if attempt < attempts - 1:
                await asyncio.sleep(_TRANSIENT_RETRY_DELAYS[attempt])
                continue
            return 0, "", None, ex
        except (ValueError, TypeError) as ex:
            # Bad JSON/content decode; no point retrying.
            return 0, "", None, ex
    return 0, "", None, last_error  # pragma: no cover


async def async_fetch_strang_sunshine_today(
    session: ClientSession,
    lat: float,
    lon: float,
    *,
    report_error=None,
    logger=_LOGGER,
) -> dict[str, Any]:
    """Fetch SMHI STRÅNG sunshine duration (minutes/hour) for today.

    Uses STRANG_SUNSHINE_PARAM (119), verified against SMHI STRÅNG Open Data.
    """
    now_utc = dt_util.utcnow()
    now_local = dt_util.as_local(now_utc)
    start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    end_local = start_local + timedelta(days=1) - timedelta(hours=1)
    start_utc = dt_util.as_utc(start_local)
    end_utc = dt_util.as_utc(end_local)
    fmt = "%Y%m%d%H"
    url = (
        f"{STRANG_BASE}/lon/{lon}/lat/{lat}/parameter/{STRANG_SUNSHINE_PARAM}/data.json"
        f"?from={start_utc.strftime(fmt)}&to={end_utc.strftime(fmt)}&interval=hourly"
    )
    def _result(status: str, *, hours: float | None = None, last_hour_end: str | None = None, samples: int | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {
            "strang_sunshine_today_hours": hours,
            "strang_sunshine_status": status,
            "strang_last_hour_end": last_hour_end,
        }
        if samples is not None:
            out["strang_sunshine_samples"] = samples
        return out

    status, reason, rows, err = await _get_json_with_retry(session, url, timeout_total=20)
    if err is not None:
        if report_error:
            report_error("strang", f"{type(err).__name__}: {err}")
        else:
            logger.debug("SMHI STRÅNG sunshine failed: %s", err)
        return _result("error")
    if status == 404:
        return _result("not_available")
    if status != 200:
        if _is_transient_http_status(status) and report_error:
            report_error("strang", f"HTTP {status} {reason}".strip())
        return _result(f"http_{status}")

    # Index rows by UTC hour start. Walk hour-by-hour and stop at the
    # first missing completed hour after data has started, so gaps are filled
    # by the forecast remainder instead of being silently dropped.
    by_hour: dict[datetime, float] = {}
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            ts = str(row.get("date_time") or "")
            point_dt = dt_util.parse_datetime(ts)
            if point_dt is None:
                continue
            if dt_util.as_local(point_dt).date() != now_local.date():
                continue
            raw_val = row.get("value")
            if raw_val is None:
                continue
            try:
                val = float(raw_val)
            except (TypeError, ValueError):
                continue
            if 0 <= val <= 60:
                by_hour[dt_util.as_utc(point_dt)] = val

    minutes_total = 0.0
    counted = 0
    last_hour_end_dt = None
    seen_data = False
    cursor = start_utc
    while cursor + timedelta(hours=1) <= now_utc:
        hour_val: float | None = by_hour.get(cursor)
        if hour_val is None:
            if seen_data:
                break  # gap after observed data: rest comes from forecast
            cursor += timedelta(hours=1)
            continue  # leading missing hour before first observation
        seen_data = True
        minutes_total += hour_val
        counted += 1
        cursor += timedelta(hours=1)
        last_hour_end_dt = cursor
    last_hour_end = last_hour_end_dt.isoformat() if last_hour_end_dt else None

    if counted == 0:
        return _result("no_data")
    return _result(
        "ok",
        hours=round(minutes_total / 60.0, 2),
        last_hour_end=last_hour_end,
        samples=counted,
    )


async def async_fetch_snow1g(
    session: ClientSession,
    url: str,
    *,
    normalize_entry,
    report_error=None,
    logger=_LOGGER,
) -> dict[str, Any] | None:
    """Fetch SMHI snow1g forecast. Returns payload fragment or None on failure."""
    try:
        status, reason, payload, err = await _get_json_with_retry(session, url, timeout_total=20)
        if err is not None:
            if report_error:
                report_error("snow1g", f"{type(err).__name__}: {err}")
            else:
                logger.debug("SMHI snow1g failed: %s", err)
            return None
        if status != 200:
            if report_error:
                report_error("snow1g", f"HTTP {status} {reason}".strip())
            else:
                logger.warning("SMHI snow1g: HTTP %s %s", status, reason)
            return None
        raw_series = (payload or {}).get("timeSeries") or []
        series: list[dict[str, Any]] = []
        for item in raw_series:
            norm = normalize_entry(item)
            if norm:
                series.append(norm)
        if not series:
            if report_error:
                report_error("snow1g", "tom timeSeries")
            return None
        return {
            "timeSeries": series,
            "createdTime": (payload or {}).get("createdTime"),
            "referenceTime": (payload or {}).get("referenceTime"),
            "geometry": (payload or {}).get("geometry"),
        }
    except (ValueError, TypeError, KeyError):
        logger.exception("SMHI snow1g unexpected error")
        return None


async def async_fetch_fire(
    session: ClientSession,
    url: str,
    *,
    report_error=None,
    logger=_LOGGER,
) -> dict[str, Any] | None:
    """Fetch SMHI fwif1g fire forecast. Returns payload fragment or None."""
    try:
        status, reason, payload, err = await _get_json_with_retry(session, url, timeout_total=20)
        if err is not None:
            if report_error:
                report_error("fire", f"{type(err).__name__}: {err}")
            return None
        if status != 200:
            if report_error:
                report_error("fire", f"HTTP {status} {reason}".strip())
            return None
        fire_series = (payload or {}).get("timeSeries") or []
        # pick nearest validTime to now
        now_ts = dt_util.now().timestamp()
        best = None
        best_diff = float("inf")
        for entry in fire_series:
            vt = entry.get("validTime")
            valid_dt = dt_util.parse_datetime(vt) if vt else None
            if valid_dt is None:
                continue
            diff = abs(valid_dt.timestamp() - now_ts)
            if diff < best_diff:
                best_diff = diff
                best = entry
        fire_data: dict[str, Any] = {}
        if best:
            for p in best.get("parameters") or []:
                name = p.get("name")
                values = p.get("values") or []
                if not name or not values:
                    continue
                val = values[0]
                if val in (9999, 9999.0):
                    continue
                fire_data[name] = val
            fire_data["validTime"] = best.get("validTime")
        if not any(key != "validTime" for key in fire_data):
            logger.debug("SMHI fire response contained no usable parameters")
            return None
        return {
            "approvedTime": (payload or {}).get("approvedTime"),
            "referenceTime": (payload or {}).get("referenceTime"),
            "geometry": (payload or {}).get("geometry"),
            "data": fire_data,
        }
    except (ValueError, TypeError, KeyError):
        logger.exception("SMHI fire unexpected error")
        return None


async def async_fetch_warnings(
    session: ClientSession,
    url: str,
    *,
    report_error=None,
    logger=_LOGGER,
) -> list[dict[str, Any]] | None:
    """Fetch SMHI IBWW warnings. Returns list or None on failure."""
    try:
        status, reason, payload, err = await _get_json_with_retry(session, url, timeout_total=20)
        if err is not None:
            if report_error:
                report_error("warnings", f"{type(err).__name__}: {err}")
            return None
        if status != 200:
            if report_error:
                report_error("warnings", f"HTTP {status} {reason}".strip())
            return None
        if isinstance(payload, list):
            return payload
        return None
    except (ValueError, TypeError, KeyError):
        logger.exception("SMHI warnings unexpected error")
        return None

