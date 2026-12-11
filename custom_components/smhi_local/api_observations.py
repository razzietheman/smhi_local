"""SMHI observation API helpers (station lookup, hydro/ocean/ice/water)."""
from __future__ import annotations

import logging
import math
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout
from homeassistant.util import dt as dt_util

from .const import HYDRO_BASE, OCEAN_BASE, WATER_SOURCE_HYDRO, WATER_SOURCE_OCEAN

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
    except (TimeoutError, ClientError, ValueError, TypeError) as ex:
        _LOGGER.warning("SMHI station periods %s failed: %s", st_url, ex)
        return []
    if not isinstance(st, dict):
        return []
    periods = st.get("period") or []
    if not isinstance(periods, list):
        return []
    keys: list[str] = []
    for period in periods:
        if isinstance(period, dict):
            key = period.get("key")
            if key:
                keys.append(str(key))
    return keys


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
    except (TimeoutError, ClientError, ValueError, TypeError) as ex:
        _LOGGER.warning("SMHI station list %s failed: %s", url, ex)
        return None
    if not isinstance(payload, dict):
        return None
    stations = payload.get("station") or []
    if not isinstance(stations, list):
        return None
    if manual_id:
        mid = str(manual_id).strip()
        for s in stations:
            if not isinstance(s, dict):
                continue
            if str(s.get("key")) == mid or str(s.get("id")) == mid:
                chosen = dict(s)
                try:
                    chosen["_distance_km"] = round(
                        _haversine_km(
                            lat, lon, float(chosen["latitude"]), float(chosen["longitude"])
                        ),
                        1,
                    )
                except (KeyError, TypeError, ValueError):
                    chosen["_distance_km"] = None
                return chosen
        # Never silently substitute another station for an explicit user choice.
        _LOGGER.warning(
            "SMHI station ID %s not found for parameter %s at %s", mid, parameter, base
        )
        return None

    def _collect_candidates(*, include_inactive: bool) -> list[tuple[float, dict[str, Any]]]:
        found: list[tuple[float, dict[str, Any]]] = []
        for station in stations:
            if not isinstance(station, dict):
                continue
            if not include_inactive and station.get("active") is False:
                continue
            try:
                slat = float(station["latitude"])
                slon = float(station["longitude"])
            except (KeyError, TypeError, ValueError):
                continue
            found.append((_haversine_km(lat, lon, slat, slon), station))
        return found

    candidates = _collect_candidates(include_inactive=False)
    if not candidates:
        # last resort: include inactive (archive-only networks)
        candidates = _collect_candidates(include_inactive=True)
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
            if (
                any(p in periods for p in ("latest-hour", "latest-day", "latest-months"))
                and d < live_d
            ):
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
    except (TimeoutError, ClientError, ValueError, TypeError) as ex:
        _LOGGER.warning("SMHI observation %s failed: %s", st_url, ex)
        return None, None
    if not isinstance(st, dict):
        return None, None
    periods_raw = st.get("period") or []
    periods = []
    if isinstance(periods_raw, list):
        for period in periods_raw:
            if isinstance(period, dict):
                key = period.get("key")
                if key:
                    periods.append(str(key))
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
        except (TimeoutError, ClientError, ValueError, TypeError) as ex:
            _LOGGER.warning("SMHI observation data %s failed: %s", data_url, ex)
            continue
        if not isinstance(payload, dict):
            continue
        values = payload.get("value") or []
        if not isinstance(values, list) or not values:
            continue
        last = values[-1]
        if not isinstance(last, dict):
            continue
        raw_val = last.get("value")
        if raw_val is None:
            continue
        try:
            val = float(raw_val)
        except (TypeError, ValueError):
            continue
        raw_date = last.get("date")
        date_ms: int | None
        try:
            date_ms = int(raw_date) if raw_date is not None else None
        except (TypeError, ValueError):
            date_ms = None
        return val, date_ms
    return None, None


async def _resolve_station_identity(
    session: ClientSession,
    base: str,
    parameter: int,
    lat: float,
    lon: float,
    manual_id: str | None,
    *,
    station_key: str | None = None,
    station_name: str | None = None,
    station_distance: float | None = None,
    prefer_live: bool = True,
    fallback_parameters: tuple[int, ...] = (),
) -> tuple[str | None, str | None, float | None]:
    """Resolve station key/label/distance for an observation source."""
    st = None
    key = manual_id or station_key
    if not key:
        for param in (parameter, *fallback_parameters):
            st = await _obs_nearest_station(
                session, base, param, lat, lon, manual_id, prefer_live=prefer_live
            )
            if st:
                break
        if not st:
            return None, None, None
        key = str(st.get("key"))
    return (
        key,
        (st or {}).get("name") or station_name or key,
        (st or {}).get("_distance_km", station_distance),
    )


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

    async def _fallback_latest_value(
        base: str,
        parameter: int,
        *,
        prefer_live: bool = False,
    ) -> float | None:
        station = await _obs_nearest_station(
            session, base, parameter, lat, lon, None, prefer_live=prefer_live
        )
        if not station:
            return None
        value, _ = await _obs_latest_value(
            session,
            base,
            parameter,
            str(station.get("key")),
            allow_archive=True,
        )
        return value

    async def hydro_bundle() -> dict[str, Any]:
        key, station_label, station_dist = await _resolve_station_identity(
            session,
            HYDRO_BASE,
            3,
            lat,
            lon,
            manual_id,
            station_key=station_key,
            station_name=station_name,
            station_distance=station_distance,
            prefer_live=True,
        )
        if not key:
            return {}
        # Prefer live; fall back to corrected-archive (many lake stations)
        level, level_date = await _obs_latest_value(
            session, HYDRO_BASE, 3, key, allow_archive=True
        )
        # Hydro water temperature network is sparse/inactive – try same station,
        # then nearest temp station including archive.
        temp, _ = await _obs_latest_value(
            session, HYDRO_BASE, 4, key, allow_archive=True
        )
        if temp is None:
            temp = await _fallback_latest_value(HYDRO_BASE, 4, prefer_live=True)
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
        key, station_label, station_dist = await _resolve_station_identity(
            session,
            OCEAN_BASE,
            6,
            lat,
            lon,
            manual_id,
            station_key=station_key,
            station_name=station_name,
            station_distance=station_distance,
            prefer_live=True,
            fallback_parameters=(5,),
        )
        if not key:
            return {}
        level, _ = await _obs_latest_value(session, OCEAN_BASE, 6, key, allow_archive=True)
        temp, _ = await _obs_latest_value(session, OCEAN_BASE, 5, key, allow_archive=True)
        if temp is None:
            temp = await _fallback_latest_value(OCEAN_BASE, 5)
        wave, _ = await _obs_latest_value(session, OCEAN_BASE, 1, key, allow_archive=True)
        if wave is None:
            wave = await _fallback_latest_value(OCEAN_BASE, 1)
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
    key, station_label, station_dist = await _resolve_station_identity(
        session,
        HYDRO_BASE,
        7,
        lat,
        lon,
        manual_id,
        station_key=station_key,
        station_name=station_name,
        station_distance=station_distance,
    )
    if not key:
        return out
    thickness, date_ms = await _obs_latest_value(
        session, HYDRO_BASE, 7, key, allow_archive=True
    )
    out["ice_station"] = station_label
    out["ice_station_distance"] = station_dist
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
        except (TypeError, ValueError, OSError):
            out["ice_observed_at"] = str(date_ms)
            out["ice_status"] = "Isdata tillgänglig"
    elif thickness is not None:
        out["ice_status"] = f"Istjocklek {thickness:g} cm"
    return out

