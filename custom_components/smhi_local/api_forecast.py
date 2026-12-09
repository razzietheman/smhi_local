"""SMHI forecast/analysis API helpers (snow1g, fire, warnings, STRÅNG)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout
from homeassistant.util import dt as dt_util

from .const import STRANG_BASE, STRANG_SUNSHINE_PARAM

_LOGGER = logging.getLogger(__name__)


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
    try:
        async with session.get(url, timeout=ClientTimeout(total=20)) as resp:
            if resp.status == 404:
                return {
                    "strang_sunshine_today_hours": None,
                    "strang_sunshine_status": "not_available",
                    "strang_last_hour_end": None,
                }
            if resp.status != 200:
                return {
                    "strang_sunshine_today_hours": None,
                    "strang_sunshine_status": f"http_{resp.status}",
                    "strang_last_hour_end": None,
                }
            rows = await resp.json()
    except (TimeoutError, ClientError) as ex:
        if report_error:
            report_error("strang", f"{type(ex).__name__}: {ex}")
        else:
            logger.debug("SMHI STRÅNG sunshine failed: %s", ex)
        return {
            "strang_sunshine_today_hours": None,
            "strang_sunshine_status": "error",
            "strang_last_hour_end": None,
        }
    except (ValueError, TypeError) as ex:
        logger.warning("SMHI STRÅNG sunshine failed: %s", ex)
        return {
            "strang_sunshine_today_hours": None,
            "strang_sunshine_status": "error",
            "strang_last_hour_end": None,
        }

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
        return {
            "strang_sunshine_today_hours": None,
            "strang_sunshine_status": "no_data",
            "strang_last_hour_end": None,
        }
    return {
        "strang_sunshine_today_hours": round(minutes_total / 60.0, 2),
        "strang_sunshine_status": "ok",
        "strang_sunshine_samples": counted,
        "strang_last_hour_end": last_hour_end,
    }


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
        async with session.get(url, timeout=ClientTimeout(total=20)) as response:
            if response.status != 200:
                reason = str(getattr(response, "reason", "") or "").strip()
                if report_error:
                    report_error("snow1g", f"HTTP {response.status} {reason}".strip())
                else:
                    logger.warning("SMHI snow1g: HTTP %s %s", response.status, reason)
                return None
            payload = await response.json()
            raw_series = payload.get("timeSeries") or []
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
                "createdTime": payload.get("createdTime"),
                "referenceTime": payload.get("referenceTime"),
                "geometry": payload.get("geometry"),
            }
    except (ClientError, TimeoutError) as ex:
        if report_error:
            report_error("snow1g", f"{type(ex).__name__}: {ex}")
        else:
            logger.debug("SMHI snow1g failed: %s", ex)
        return None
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
        async with session.get(url, timeout=ClientTimeout(total=20)) as response:
            if response.status != 200:
                reason = str(getattr(response, "reason", "") or "").strip()
                if report_error:
                    report_error("fire", f"HTTP {response.status} {reason}".strip())
                return None
            payload = await response.json()
            fire_series = payload.get("timeSeries") or []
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
                "approvedTime": payload.get("approvedTime"),
                "referenceTime": payload.get("referenceTime"),
                "geometry": payload.get("geometry"),
                "data": fire_data,
            }
    except (ClientError, TimeoutError) as ex:
        if report_error:
            report_error("fire", f"{type(ex).__name__}: {ex}")
        return None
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
        async with session.get(url, timeout=ClientTimeout(total=20)) as response:
            if response.status != 200:
                reason = str(getattr(response, "reason", "") or "").strip()
                if report_error:
                    report_error("warnings", f"HTTP {response.status} {reason}".strip())
                return None
            payload = await response.json()
            if isinstance(payload, list):
                return payload
            return None
    except (ClientError, TimeoutError) as ex:
        if report_error:
            report_error("warnings", f"{type(ex).__name__}: {ex}")
        return None
    except (ValueError, TypeError, KeyError):
        logger.exception("SMHI warnings unexpected error")
        return None

