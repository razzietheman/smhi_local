"""SMHI observation/HTTP helpers."""
from __future__ import annotations

import logging
import math
from datetime import timedelta
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout
from homeassistant.util import dt as dt_util

from .const import (
    HYDRO_BASE,
    OCEAN_BASE,
    STRANG_BASE,
    STRANG_SUNSHINE_PARAM,
    WATER_SOURCE_HYDRO,
    WATER_SOURCE_OCEAN,
)

_LOGGER = logging.getLogger(__name__)



def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres."""
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlon / 2) ** 2
    )
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


async def _obs_station_periods(
    session: ClientSession, base: str, parameter: int, station_key: str
) -> list[str]:
    """Return available period keys for a station."""
    st_url = f"{base}/parameter/{parameter}/station/{station_key}.json"
    try:
        async with session.get(st_url, timeout=ClientTimeout(total=20)) as resp:
            if resp.status != 200:
                _LOGGER.debug("SMHI station periods %s: HTTP %s", st_url, resp.status)
                return []
            st = await resp.json()
    except Exception as ex:  # noqa: BLE001
        _LOGGER.warning("SMHI station periods %s failed: %s", st_url, ex)
        return []
    return [p.get("key") for p in (st.get("period") or []) if p.get("key")]


async def _obs_nearest_station(
    session: ClientSession,
    base: str,
    parameter: int,
    lat: float,
    lon: float,
    manual_id: str | None = None,
    *,
    prefer_live: bool = True,
) -> dict[str, Any] | None:
    """Pick nearest station for an obs parameter (or manual id).

    When prefer_live is True, stations with latest-hour/day/months are preferred
    over archive-only stations (important for hydro water level near inland towns).
    """
    url = f"{base}/parameter/{parameter}.json"
    try:
        async with session.get(url, timeout=ClientTimeout(total=25)) as resp:
            if resp.status != 200:
                _LOGGER.warning("SMHI station list %s: HTTP %s", url, resp.status)
                return None
            payload = await resp.json()
    except Exception as ex:  # noqa: BLE001
        _LOGGER.warning("SMHI station list %s failed: %s", url, ex)
        return None
    stations = payload.get("station") or []
    if manual_id:
        mid = str(manual_id).strip()
        for s in stations:
            if str(s.get("key")) == mid or str(s.get("id")) == mid:
                s = dict(s)
                try:
                    s["_distance_km"] = round(
                        _haversine_km(
                            lat, lon, float(s["latitude"]), float(s["longitude"])
                        ),
                        1,
                    )
                except (KeyError, TypeError, ValueError):
                    s["_distance_km"] = None
                return s
        # Never silently substitute another station for an explicit user choice.
        _LOGGER.warning(
            "SMHI station ID %s not found for parameter %s at %s", mid, parameter, base
        )
        return None

    candidates: list[tuple[float, dict[str, Any]]] = []
    for s in stations:
        # Keep active stations; also keep those without active flag
        if s.get("active") is False:
            continue
        try:
            slat = float(s["latitude"])
            slon = float(s["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        d = _haversine_km(lat, lon, slat, slon)
        candidates.append((d, s))
    if not candidates:
        # last resort: include inactive (archive-only networks)
        for s in stations:
            try:
                slat = float(s["latitude"])
                slon = float(s["longitude"])
            except (KeyError, TypeError, ValueError):
                continue
            d = _haversine_km(lat, lon, slat, slon)
            candidates.append((d, s))
    if not candidates:
        return None

    candidates.sort(key=lambda x: x[0])

    if prefer_live:
        # Check nearest N stations for live periods (limit HTTP)
        live_best = None
        live_d = float("inf")
        for d, s in candidates[:25]:
            key = str(s.get("key"))
            periods = await _obs_station_periods(session, base, parameter, key)
            if any(p in periods for p in ("latest-hour", "latest-day", "latest-months")):
                if d < live_d:
                    live_d = d
                    live_best = s
                    # first match is nearest with live among scanned; can break if sorted
                    break
        if live_best is not None:
            live_best = dict(live_best)
            live_best["_distance_km"] = round(live_d, 1)
            live_best["_periods_hint"] = "live"
            return live_best

    # Fallback: absolute nearest (may be archive-only)
    d, s = candidates[0]
    s = dict(s)
    s["_distance_km"] = round(d, 1)
    s["_periods_hint"] = "nearest"
    return s


async def _obs_latest_value(
    session: ClientSession,
    base: str,
    parameter: int,
    station_key: str,
    *,
    allow_archive: bool = False,
) -> tuple[float | None, int | None]:
    """Fetch latest numeric value (+ optional unix ms date) for station/parameter."""
    st_url = f"{base}/parameter/{parameter}/station/{station_key}.json"
    try:
        async with session.get(st_url, timeout=ClientTimeout(total=20)) as resp:
            if resp.status != 200:
                _LOGGER.debug("SMHI observation %s: HTTP %s", st_url, resp.status)
                return None, None
            st = await resp.json()
    except Exception as ex:  # noqa: BLE001
        _LOGGER.warning("SMHI observation %s failed: %s", st_url, ex)
        return None, None
    periods = [p.get("key") for p in (st.get("period") or []) if p.get("key")]
    order = ["latest-hour", "latest-day", "latest-months"]
    if allow_archive:
        order.append("corrected-archive")
    for period in order:
        if period not in periods:
            continue
        data_url = (
            f"{base}/parameter/{parameter}/station/{station_key}"
            f"/period/{period}/data.json"
        )
        try:
            async with session.get(data_url, timeout=ClientTimeout(total=30)) as resp:
                if resp.status != 200:
                    _LOGGER.debug("SMHI observation data %s: HTTP %s", data_url, resp.status)
                    continue
                payload = await resp.json()
        except Exception as ex:  # noqa: BLE001
            _LOGGER.warning("SMHI observation data %s failed: %s", data_url, ex)
            continue
        values = payload.get("value") or []
        if not values:
            continue
        last = values[-1]
        try:
            val = float(last.get("value"))
        except (TypeError, ValueError):
            continue
        date_ms = last.get("date")
        try:
            date_ms = int(date_ms) if date_ms is not None else None
        except (TypeError, ValueError):
            date_ms = None
        return val, date_ms
    return None, None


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
    except Exception as ex:  # noqa: BLE001
        logger.warning("SMHI STRÅNG sunshine failed: %s", ex)
        return {
            "strang_sunshine_today_hours": None,
            "strang_sunshine_status": "error",
            "strang_last_hour_end": None,
        }

    # Index rows by UTC hour start. Walk hour-by-hour and stop at the
    # first missing completed hour after data has started, so gaps are filled
    # by the forecast remainder instead of being silently dropped.
    by_hour: dict = {}
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            ts = str(row.get("date_time") or "")
            dt = dt_util.parse_datetime(ts)
            if dt is None:
                continue
            if dt_util.as_local(dt).date() != now_local.date():
                continue
            try:
                val = float(row.get("value"))
            except (TypeError, ValueError):
                continue
            if 0 <= val <= 60:
                by_hour[dt_util.as_utc(dt)] = val

    minutes_total = 0.0
    counted = 0
    last_hour_end_dt = None
    seen_data = False
    cursor = start_utc
    while cursor + timedelta(hours=1) <= now_utc:
        val = by_hour.get(cursor)
        if val is None:
            if seen_data:
                break  # gap after observed data: rest comes from forecast
            cursor += timedelta(hours=1)
            continue  # leading missing hour before first observation
        seen_data = True
        minutes_total += val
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


async def async_fetch_water(
    session: ClientSession,
    lat: float,
    lon: float,
    source: str,
    manual_id: str | None,
    *,
    station_key: str | None = None,
    station_name: str | None = None,
    station_distance: float | None = None,
) -> dict[str, Any]:
    """Resolve nearest hydro/ocean station and latest readings."""
    out: dict[str, Any] = {
        "water_level": None,
        "water_temperature": None,
        "wave_height": None,
        "water_station": None,
        "water_station_distance": None,
        "source": source,
    }

    async def hydro_bundle() -> dict[str, Any]:
        st = None
        key = manual_id or station_key
        if not key:
            st = await _obs_nearest_station(
                session, HYDRO_BASE, 3, lat, lon, manual_id, prefer_live=True
            )
            if not st:
                return {}
            key = str(st.get("key"))
        station_label = (st or {}).get("name") or station_name or key
        station_dist = (st or {}).get("_distance_km", station_distance)
        # Prefer live; fall back to corrected-archive (many lake stations)
        level, level_date = await _obs_latest_value(
            session, HYDRO_BASE, 3, key, allow_archive=True
        )
        # Hydro water temperature network is sparse/inactive – try same station,
        # then nearest temp station including archive
        temp, _ = await _obs_latest_value(
            session, HYDRO_BASE, 4, key, allow_archive=True
        )
        if temp is None:
            st_t = await _obs_nearest_station(
                session, HYDRO_BASE, 4, lat, lon, None, prefer_live=True
            )
            if st_t:
                temp, _ = await _obs_latest_value(
                    session,
                    HYDRO_BASE,
                    4,
                    str(st_t.get("key")),
                    allow_archive=True,
                )
        return {
            "water_level": level,
            "water_temperature": temp,
            "wave_height": None,
            "water_station": station_label,
            "water_station_distance": station_dist,
            "source": WATER_SOURCE_HYDRO,
            "station_id": key,
            "water_level_date_ms": level_date,
        }

    async def ocean_bundle() -> dict[str, Any]:
        st = None
        key = manual_id or station_key
        if not key:
            st = await _obs_nearest_station(
                session, OCEAN_BASE, 6, lat, lon, manual_id
            )
            if not st:
                # fall back to sea temp station list
                st = await _obs_nearest_station(
                    session, OCEAN_BASE, 5, lat, lon, manual_id
                )
            if not st:
                return {}
            key = str(st.get("key"))
        station_label = (st or {}).get("name") or station_name or key
        station_dist = (st or {}).get("_distance_km", station_distance)
        level, _ = await _obs_latest_value(session, OCEAN_BASE, 6, key, allow_archive=True)
        temp, _ = await _obs_latest_value(session, OCEAN_BASE, 5, key, allow_archive=True)
        if temp is None:
            st_t = await _obs_nearest_station(
                session, OCEAN_BASE, 5, lat, lon, None
            )
            if st_t:
                temp, _ = await _obs_latest_value(
                    session, OCEAN_BASE, 5, str(st_t.get("key"))
                )
        wave, _ = await _obs_latest_value(session, OCEAN_BASE, 1, key)
        if wave is None:
            st_w = await _obs_nearest_station(
                session, OCEAN_BASE, 1, lat, lon, None
            )
            if st_w:
                wave, _ = await _obs_latest_value(
                    session, OCEAN_BASE, 1, str(st_w.get("key"))
                )
        return {
            "water_level": level,
            "water_temperature": temp,
            "wave_height": wave,
            "water_station": station_label,
            "water_station_distance": station_dist,
            "source": WATER_SOURCE_OCEAN,
            "station_id": key,
        }

    if source == WATER_SOURCE_HYDRO:
        return {**out, **(await hydro_bundle())}
    if source == WATER_SOURCE_OCEAN:
        return {**out, **(await ocean_bundle())}

    # auto: compare nearest hydro level vs ocean level distance
    h_st = await _obs_nearest_station(session, HYDRO_BASE, 3, lat, lon, manual_id)
    o_st = await _obs_nearest_station(session, OCEAN_BASE, 6, lat, lon, manual_id)
    h_d = (h_st or {}).get("_distance_km", 9999) or 9999
    o_d = (o_st or {}).get("_distance_km", 9999) or 9999
    if h_st and h_d <= o_d:
        return {**out, **(await hydro_bundle())}
    if o_st:
        return {**out, **(await ocean_bundle())}
    if h_st:
        return {**out, **(await hydro_bundle())}
    return out


async def async_fetch_ice(
    session: ClientSession,
    lat: float,
    lon: float,
    manual_id: str | None,
    *,
    station_key: str | None = None,
    station_name: str | None = None,
    station_distance: float | None = None,
) -> dict[str, Any]:
    """Ice thickness from hydroobs (param 7); seasonal archive data."""
    out: dict[str, Any] = {
        "ice_thickness": None,
        "ice_station": None,
        "ice_station_distance": None,
        "ice_observed_at": None,
        "ice_status": "Ingen isdata",
        "station_id": None,
    }
    st = None
    key = manual_id or station_key
    if not key:
        st = await _obs_nearest_station(
            session, HYDRO_BASE, 7, lat, lon, manual_id
        )
        if not st:
            return out
        key = str(st.get("key"))
    thickness, date_ms = await _obs_latest_value(
        session, HYDRO_BASE, 7, key, allow_archive=True
    )
    out["ice_station"] = (st or {}).get("name") or station_name or key
    out["ice_station_distance"] = (st or {}).get("_distance_km", station_distance)
    out["station_id"] = key
    out["ice_thickness"] = thickness
    if date_ms:
        try:
            observed = dt_util.utc_from_timestamp(date_ms / 1000.0)
            local = dt_util.as_local(observed)
            out["ice_observed_at"] = local.strftime("%Y-%m-%d %H:%M")
            age_days = (dt_util.utcnow() - observed).total_seconds() / 86400
            if thickness is not None and age_days <= 120:
                out["ice_status"] = f"Istjocklek {thickness:g} cm"
            elif thickness is not None:
                out["ice_status"] = f"Senaste mätning {out['ice_observed_at']} ({thickness:g} cm)"
            else:
                out["ice_status"] = "Ingen aktuell isdata"
        except Exception:  # noqa: BLE001
            out["ice_observed_at"] = str(date_ms)
            out["ice_status"] = "Isdata tillgänglig"
    elif thickness is not None:
        out["ice_status"] = f"Istjocklek {thickness:g} cm"
    return out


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
    except Exception:  # noqa: BLE001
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
                dt = dt_util.parse_datetime(vt) if vt else None
                if dt is None:
                    continue
                diff = abs(dt.timestamp() - now_ts)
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
    except Exception:  # noqa: BLE001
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
    except Exception:  # noqa: BLE001
        logger.exception("SMHI warnings unexpected error")
        return None

async def async_collect_layers(
    *,
    lat: float,
    lon: float,
    url: str,
    fire_url: str,
    warnings_url: str,
    fetched_at: str,
    empty_fetch_result,
    fetch_snow1g,
    fetch_fire,
    fetch_warnings,
    fetch_water,
    fetch_ice,
    fetch_strang,
    enable_water: bool,
    water_source: str,
    water_station_id: str | None,
    water_source_off: str,
    enable_ice: bool,
    ice_station_id: str | None,
    report_error,
    logger=_LOGGER,
) -> dict[str, Any]:
    """Fetch all SMHI layers and return raw result with per-layer status.

    This function is intentionally orchestration-only; actual HTTP/parsing lives
    in the fetch_* helpers. Coordinator passes bound wrappers so monkeypatching
    coordinator methods still affects behavior.
    """
    import asyncio

    result = empty_fetch_result(lat=lat, lon=lon, fetched_at=fetched_at)

    async def _water_task() -> dict[str, Any] | None:
        if not enable_water or water_source == water_source_off:
            return None
        try:
            return await fetch_water(lat, lon, water_source, water_station_id)
        except (ClientError, TimeoutError) as ex:
            report_error("water", f"{type(ex).__name__}: {ex}")
        except Exception:  # noqa: BLE001
            logger.exception("SMHI water observations failed")
        return None

    async def _ice_task() -> dict[str, Any] | None:
        if not enable_ice:
            return None
        try:
            return await fetch_ice(lat, lon, ice_station_id)
        except (ClientError, TimeoutError) as ex:
            report_error("ice", f"{type(ex).__name__}: {ex}")
        except Exception:  # noqa: BLE001
            logger.exception("SMHI ice observations failed")
        return None

    snow_task = asyncio.create_task(fetch_snow1g(url))
    fire_task = asyncio.create_task(fetch_fire(fire_url))
    warnings_task = asyncio.create_task(fetch_warnings(warnings_url))
    strang_task = asyncio.create_task(fetch_strang(lat, lon))
    water_task = asyncio.create_task(_water_task())
    ice_task = asyncio.create_task(_ice_task())

    snow, fire, warnings, strang, water, ice = await asyncio.gather(
        snow_task, fire_task, warnings_task, strang_task, water_task, ice_task
    )

    snow_ok = False
    fire_ok = False
    warn_ok = False

    if snow:
        result.update(snow)
        snow_ok = True

    if fire:
        result["fire"] = fire
        fire_ok = True

    if warnings is not None:
        result["warnings"] = warnings
        warn_ok = True

    result["water"] = water
    water_ok = bool(water) and any(
        water.get(key) is not None
        for key in ("water_level", "water_temperature", "wave_height")
    )

    result["ice"] = ice
    ice_ok = bool(ice) and ice.get("ice_thickness") is not None

    # --- STRÅNG sunshine duration (analysis, optional/best-effort) ---
    # Best-effort only: do not preserve yesterday's value on failure.
    result["strang"] = strang

    result["_layer_ok"] = {
        "snow": snow_ok,
        "fire": fire_ok,
        "warnings": warn_ok,
        "water": water_ok,
        "ice": ice_ok,
    }
    return result
