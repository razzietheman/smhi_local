"""Pure derived/helper functions for SMHI Local."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .const import (
    CACHE_MAX_AGE_MINUTES,
    CLOUD_LOOKAHEAD_MINUTES,
    PARAM_MAP,
    PCAT_LABELS,
    PRECIP_PROBABILITY_THRESHOLD_PCT,
    PRECIP_THRESHOLD_MM,
)

# Wsymb2 → precip type label
_SYMBOL_PRECIP = {
    **{s: "Regnskurar" for s in (8, 9, 10)},
    11: "Åskskurar",
    **{s: "Snöblandade skurar" for s in (12, 13, 14)},
    **{s: "Snöskurar" for s in (15, 16, 17)},
    **{s: "Regn" for s in (18, 19, 20)},
    21: "Åska",
    **{s: "Snöblandat regn" for s in (22, 23, 24)},
    **{s: "Snö" for s in (25, 26, 27)},
}


def _normalize_entry(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize snow1g (flat data) or legacy pmp3g (parameters[]) entry."""
    # snow1g: time + data dict
    if "data" in raw and isinstance(raw.get("data"), dict):
        valid = raw.get("time") or raw.get("validTime")
        if not valid:
            return None
        data: dict[str, Any] = {}
        for name, val in raw["data"].items():
            key = PARAM_MAP.get(name, name)
            if val is None or val == 9999:
                continue
            if key in ("symbol_code", "precipitation_category"):
                try:
                    data[key] = int(val)
                except (TypeError, ValueError):
                    data[key] = val
            else:
                try:
                    data[key] = float(val)
                except (TypeError, ValueError):
                    data[key] = val
        return {"time": valid, "data": data}

    # pmp3g legacy
    valid = raw.get("validTime") or raw.get("time")
    params = raw.get("parameters") or []
    if not valid:
        return None
    data = {}
    for p in params:
        name = p.get("name")
        vals = p.get("values") or []
        if not name or not vals:
            continue
        key = PARAM_MAP.get(name, name)
        val = vals[0]
        if val is None or val == 9999:
            continue
        data[key] = val
    return {"time": valid, "data": data}


def _symbol_to_condition(symbol: int, night: bool) -> str:
    """Wsymb2 (1-27) to HA condition."""
    if symbol in (1, 2):
        return "clear-night" if night else "sunny"
    if symbol in (3, 4):
        return "partlycloudy"
    if symbol in (5, 6):
        return "cloudy"
    if symbol == 7:
        return "fog"
    if symbol in (8, 9, 10, 18, 19, 20):
        return "rainy"
    if symbol in (11, 21):
        return "lightning-rainy"
    if symbol in (12, 13, 14, 22, 23, 24):
        return "snowy-rainy"
    if symbol in (15, 16, 17, 25, 26, 27):
        return "snowy"
    return "cloudy"


def _feels_like(
    temp: float | None, wind: float | None, humidity: float | None
) -> float | None:
    """Apparent temperature (Australian formula)."""
    if temp is None:
        return None
    try:
        t = float(temp)
        e = (
            (float(humidity) / 100.0) * 6.105 * (2.71828 ** (17.27 * t / (237.7 + t)))
            if humidity is not None
            else 0.0
        )
        v = float(wind) if wind is not None else 0.0
        return round(t + 0.33 * e - 0.70 * v - 4.0, 1)
    except (TypeError, ValueError, OverflowError):
        return float(temp)


def _precip_type_label(data: dict[str, Any]) -> str:
    """Match template sensor.smhi_nasta_nederbord (pcat + temp override)."""
    try:
        code = int(data.get("precipitation_category"))
    except (TypeError, ValueError):
        code = None
    try:
        temp = float(data.get("air_temperature") or 0)
    except (TypeError, ValueError):
        temp = 0.0

    snow_codes = {1, 2, 7, 10, 11}
    if code is not None and code in snow_codes and temp > 2:
        return "Regn"
    if code is not None:
        return PCAT_LABELS.get(code, "Okänd nederbörd")
    # Fallback: Wsymb2
    symbol = int(data.get("symbol_code") or 0)
    return _SYMBOL_PRECIP.get(symbol, "Okänd nederbörd")


def _snow_share_text(data: dict[str, Any]) -> str:
    """Match template sensor.smhi_snoandel_nasta_nederbord."""
    try:
        code = int(data.get("precipitation_category"))
    except (TypeError, ValueError):
        code = None
    try:
        temp = float(data.get("air_temperature") or 0)
    except (TypeError, ValueError):
        temp = 0.0

    pure_rain = code in (3, 4, 8, 9) or (code in (1, 2) and temp > 2)
    if pure_rain:
        return "Ej tillämpligt"

    spp = data.get("precipitation_frozen_part")
    try:
        spp_i = int(spp) if spp is not None else -9
    except (TypeError, ValueError):
        spp_i = -9
    if spp_i == -9 or spp is None:
        return "Ej tillämpligt"
    if spp_i == 0:
        return "Allt regn"
    if spp_i == 100:
        return "Allt snö"
    return f"{spp_i}% snö"


def _as_float(value: Any) -> float:
    """Float or 0.0 for missing/invalid SMHI values."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _precip_event_value(data: dict[str, Any]) -> float | None:
    """Amount for a real precipitation event, or None when it is just risk.

    SMHI:s ensemble mean can be >= 0.1 mm with only a few percent probability
    (light drizzle in a small share of the members). Using the mean alone made
    "next precipitation" span five days. Prefer deterministic/median values and
    accept the mean only when probability is high enough.
    """
    det = _as_float(data.get("precipitation_amount_mean_deterministic"))
    med = _as_float(data.get("precipitation_amount_median"))
    if det >= PRECIP_THRESHOLD_MM:
        return det
    if med >= PRECIP_THRESHOLD_MM:
        return med
    mean = _as_float(data.get("precipitation_amount_mean"))
    prob = _as_float(data.get("probability_of_precipitation"))
    if mean >= PRECIP_THRESHOLD_MM and prob >= PRECIP_PROBABILITY_THRESHOLD_PCT:
        return mean
    return None


def _precip_period_text(series: list[dict[str, Any]], now_ts: float) -> str:
    """Start–stop range for ongoing or next precip event."""
    points: list[tuple[float, str, bool]] = []
    for e in series:
        if not e:
            continue
        dt = dt_util.parse_datetime(e.get("time", ""))
        if dt is None:
            continue
        points.append((dt.timestamp(), e["time"], _precip_event_value(e.get("data") or {}) is not None))
    if not points:
        return "Ingen nederbörd"

    # Include an ongoing event that started before "now".
    start_idx = None
    for i, (ts, _iso, wet) in enumerate(points):
        if ts >= now_ts:
            start_idx = i
            if wet:
                j = i - 1
                while j >= 0 and points[j][2]:
                    start_idx = j
                    j -= 1
            break
    if start_idx is None:
        return "Ingen nederbörd"

    start_iso = None
    stop_iso = None
    raining = False
    for ts, iso, wet in points[start_idx:]:
        if ts < now_ts - 3600 and not wet:
            continue
        if wet and not raining:
            start_iso = iso
            stop_iso = iso
            raining = True
            continue
        if raining and wet:
            stop_iso = iso
            continue
        if raining and not wet:
            break

    if start_iso is None:
        return "Ingen nederbörd"
    if stop_iso is None:
        stop_iso = start_iso

    def parts(iso: str) -> tuple[str, str, str, str]:
        from .formatting import _MONTHS_SV, _WEEKDAYS_SV
        dtl = dt_util.as_local(dt_util.parse_datetime(iso))
        wd = _WEEKDAYS_SV[dtl.weekday()]
        mon = _MONTHS_SV[dtl.month]
        return dtl.strftime("%H:%M"), wd, str(dtl.day), mon

    st, sw, sd, sm = parts(start_iso)
    et, ew, ed, em = parts(stop_iso)
    if sd == ed and sm == em:
        return f"{st} - {et} {sw} {sd} {sm}"
    return f"{st} {sw} {sd} {sm} - {et} {ew} {ed} {em}"


def _sunshine_factor(data: dict[str, Any]) -> float:
    """Estimate direct-sun fraction (0..1) for a forecast interval.

    Meteorological sunshine means the sun is above the horizon and direct sun
    reaches the ground without being blocked by thick clouds. SMHI snow1g does
    not provide sunshine duration, so we estimate it from cloud layers:
    low/medium clouds block direct sun strongly, high thin clouds less.
    Fog or active precipitation force the factor close to zero.
    """
    symbol = 0
    try:
        symbol = int(data.get("symbol_code") or 0)
    except (TypeError, ValueError):
        symbol = 0

    def octa(key: str) -> float | None:
        v = data.get(key)
        try:
            val = float(v)
        except (TypeError, ValueError):
            return None
        if val in (-8.0, 9999.0) or val < 0:
            return None
        return max(0.0, min(8.0, val))

    total = octa("cloud_area_fraction")
    low = octa("low_type_cloud_area_fraction")
    med = octa("medium_type_cloud_area_fraction")
    high = octa("high_type_cloud_area_fraction")

    if low is not None or med is not None or high is not None:
        block = ((low or 0.0) * 1.0 + (med or 0.0) * 0.9 + (high or 0.0) * 0.3) / 8.0
    elif total is not None:
        block = total / 8.0
    else:
        if symbol == 1:
            return 1.0
        if symbol in (2, 3):
            return 0.5
        if symbol in (4, 5, 6):
            return 0.1
        return 0.0

    factor = 1.0 - max(0.0, min(1.0, block))

    # Fog blocks direct sun.
    if symbol == 7:
        factor = min(factor, 0.05)

    # Active precipitation usually means no direct sunshine.
    precip_symbols = {
        8, 9, 10, 11, 18, 19, 20, 21,  # rain/drizzle/thunder
        12, 13, 14, 22, 23, 24,         # sleet
        15, 16, 17, 25, 26, 27,         # snow
    }
    pcat = data.get("precipitation_category")
    try:
        pcat_i = int(pcat) if pcat is not None else 0
    except (TypeError, ValueError):
        pcat_i = 0
    if symbol in precip_symbols or pcat_i not in (0,):
        factor = min(factor, 0.15)

    return round(max(0.0, min(1.0, factor)), 3)


def _cloud_type(data: dict[str, Any]) -> str:
    """Determine cloud type from layers and altitude (fallback to Swedish names)."""
    def f(key: str, default: float = 0.0) -> float:
        try:
            return float(data.get(key, default))
        except (TypeError, ValueError):
            return default

    low = f("low_type_cloud_area_fraction")
    med = f("medium_type_cloud_area_fraction")
    high = f("high_type_cloud_area_fraction")
    base = f("cloud_base_altitude", -1.0)
    top = f("cloud_top_altitude", -1.0)
    tstm = f("thunderstorm_probability")

    has_altitude = base > 0 and top > 0
    thickness = (top - base) if has_altitude else 0.0

    if low == 0 and med == 0 and high == 0:
        return "Klar himmel"

    # Extreme vertical extent
    if has_altitude and base < 3000 and thickness > 4000:
        if tstm > 0:
            return "Vertikala åsk- eller bymoln (Cumulonimbus, Cb)"
        return "Vertikala regn- eller snömoln (Nimbostratus, Ns)"

    # Low dominates
    if low >= med and low >= high and low > 0:
        if has_altitude and base < 2000:
            if thickness > 1500:
                return "Låga stackmoln (Cumulus, Cu)"
            if thickness > 500:
                return "Låga valkmoln (Stratocumulus, Sc)"
            return "Låga dimmoln (Stratus, St)"
        return "Låga moln"

    # Medium dominates
    if med >= low and med >= high and med > 0:
        if has_altitude and 2000 <= base < 6000:
            if thickness > 2000:
                return "Medelhöga skiktmoln (Altostratus, As)"
            return "Medelhöga böljemoln (Altocumulus, Ac)"
        return "Medelhöga moln"

    # High
    if high > 0:
        if has_altitude and base >= 6000:
            if thickness < 500:
                return "Höga fjädermoln (Cirrus, Ci)"
            if thickness < 1500:
                return "Höga slöjmoln (Cirrostratus, Cs)"
            return "Höga makrillmoln (Cirrocumulus, Cc)"
        return "Höga moln"

    return "Okänt"


def _point_in_ring(lon: float, lat: float, ring: list) -> bool:
    """Ray-casting point-in-polygon for one linear ring [[lon, lat], ...]."""
    n = len(ring)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        try:
            xi, yi = float(ring[i][0]), float(ring[i][1])
            xj, yj = float(ring[j][0]), float(ring[j][1])
        except (TypeError, ValueError, IndexError):
            j = i
            continue
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-30) + xi
        ):
            inside = not inside
        j = i
    return inside


def _point_in_geometry(lon: float, lat: float, geom: dict | None) -> bool:
    """True if (lon, lat) lies inside GeoJSON Polygon or MultiPolygon (EPSG:4326)."""
    if not geom or not isinstance(geom, dict):
        return False
    gtype = geom.get("type")
    coords = geom.get("coordinates") or []
    if gtype == "Polygon":
        if not coords or not coords[0]:
            return False
        if not _point_in_ring(lon, lat, coords[0]):
            return False
        # holes
        for hole in coords[1:]:
            if hole and _point_in_ring(lon, lat, hole):
                return False
        return True
    if gtype == "MultiPolygon":
        for poly in coords:
            if not poly or not poly[0]:
                continue
            if _point_in_ring(lon, lat, poly[0]):
                if any(_point_in_ring(lon, lat, h) for h in poly[1:] if h):
                    continue
                return True
        return False
    return False


def _valid_cloud_altitude(val: Any) -> float | None:
    """Return altitude in metres or None if missing/sentinel (9999, -1, -9, …)."""
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if f in (9999.0, -1.0, -9.0, -8.0) or f < 0:
        return None
    return f


def _cloud_altitude_from_series(
    series: list[dict[str, Any]],
    key: str,
    now_ts: float,
    window_seconds: float = CLOUD_LOOKAHEAD_MINUTES * 60,
) -> float | None:
    """Nearest timeSeries point within a limited window with a valid altitude."""
    best_val: float | None = None
    best_diff = float("inf")
    for e in series:
        if not e or "data" not in e:
            continue
        dt = dt_util.parse_datetime(e.get("time") or "")
        if dt is None:
            continue
        diff = abs(dt.timestamp() - now_ts)
        if diff > window_seconds:
            continue
        val = _valid_cloud_altitude((e.get("data") or {}).get(key))
        if val is None:
            continue
        if diff < best_diff:
            best_diff = diff
            best_val = val
    return best_val


def _data_is_stale(data: dict[str, Any] | None) -> bool:
    """True when no forecast exists or the last successful fetch is too old."""
    if not data or not data.get("timeSeries"):
        return True
    stamp = data.get("last_success_at") or data.get("fetched_at")
    if not stamp:
        return True
    dt = dt_util.parse_datetime(stamp)
    if dt is None:
        return True
    try:
        age = (dt_util.utcnow() - dt_util.as_utc(dt)).total_seconds()
    except Exception:  # noqa: BLE001
        return True
    return age > CACHE_MAX_AGE_MINUTES * 60


def _cache_age_minutes(data: dict[str, Any] | None) -> int | None:
    """Age of the last successful forecast fetch, in whole minutes."""
    if not data:
        return None
    stamp = data.get("last_success_at") or data.get("fetched_at")
    dt = dt_util.parse_datetime(stamp) if stamp else None
    if dt is None:
        return None
    try:
        return max(0, int((dt_util.utcnow() - dt_util.as_utc(dt)).total_seconds() // 60))
    except Exception:  # noqa: BLE001
        return None


def fetch_error_log_decision(
    *,
    last: Any,
    count: int,
    now: Any,
    interval_minutes: int,
) -> dict[str, Any]:
    """Decide whether a repeated fetch failure should be logged as warning."""
    next_count = int(count) + 1
    if last is not None and (now - last) < timedelta(minutes=interval_minutes):
        return {
            "should_warn": False,
            "hidden": 0,
            "last": last,
            "count": next_count,
        }
    return {
        "should_warn": True,
        "hidden": next_count - 1,
        "last": now,
        "count": 0,
    }



def _compute_meta(data: dict[str, Any], *, format_local_time) -> dict[str, Any]:
    """Compute forecast metadata."""
    created = data.get("createdTime")
    ref = data.get("referenceTime")
    geom = data.get("geometry") or {}
    coords = None
    try:
        c0 = geom.get("coordinates")
        # snow1g: [lon, lat] ; fire sometimes [[lon, lat]]
        if c0 and isinstance(c0[0], (int, float)):
            coords = c0
        elif c0 and isinstance(c0[0], (list, tuple)):
            coords = c0[0]
    except (TypeError, IndexError, KeyError):
        coords = None
    grid = None
    if coords and len(coords) >= 2:
        grid = f"{float(coords[1]):.4f}, {float(coords[0]):.4f}"
    return {
        "forecast_created": format_local_time(created) if created else None,
        "forecast_reference": format_local_time(ref) if ref else None,
        "grid_point": grid,
    }


def _compute_fire(data: dict[str, Any], *, fwi_index_sv: dict[int, str], grassfire_sv: dict[int, str]) -> dict[str, Any]:
    """Compute fire weather indices."""
    fire = data.get("fire") or {}
    d = dict(fire.get("data") or {})
    try:
        idx = int(float(d.get("fwiindex")))
    except (TypeError, ValueError):
        idx = -1
    try:
        gf = int(float(d.get("grassfire")))
    except (TypeError, ValueError):
        gf = -1
    d["fwi_index_sv"] = fwi_index_sv.get(idx, f"Okänd ({idx})")
    d["grassfire_sv"] = grassfire_sv.get(gf, f"Okänd ({gf})")
    return d


def _compute_warnings(data: dict[str, Any], *, lat: float, lon: float, area_opt: str | None, warning_area_all: str) -> dict[str, Any]:
    """Filter IBWW warnings.

    Default: only areas whose GeoJSON polygon contains lat/lon.
    warning_area=all: every active warning in Sweden.
    warning_area=<name>: geometry hit OR name match.
    """
    warnings = data.get("warnings") or []
    show_all = area_opt == warning_area_all
    name_filter = None if show_all or area_opt is None else area_opt.lower()

    if not warnings:
        return {
            "warnings_count": 0,
            "warnings_summary": "Inga aktiva varningar",
            "warnings_list": [],
            "filter_area": "geometry" if not show_all else "all",
            "filter_mode": "all" if show_all else "point_in_polygon",
        }

    items: list[dict[str, Any]] = []

    for w in warnings:
        event = (
            (w.get("event") or {}).get("sv")
            or (w.get("event") or {}).get("en")
            or "?"
        )
        for a in w.get("warningAreas") or []:
            area_name = (a.get("areaName") or {}).get("sv") or "?"
            affected = a.get("affectedAreas") or []
            affected_names = " ".join(
                (x.get("sv") or x.get("en") or "")
                for x in affected
                if isinstance(x, dict)
            )
            geom = (a.get("area") or {}).get("geometry")
            inside = bool(geom and _point_in_geometry(lon, lat, geom))

            if not show_all:
                name_hit = bool(
                    name_filter
                    and name_filter in f"{area_name} {affected_names}".lower()
                )
                if name_filter:
                    # Documented OR semantics: polygon hit or name match.
                    if not (inside or name_hit):
                        continue
                elif not inside:
                    # Default: strict point-in-polygon (no polygon → skip).
                    continue
            # show_all: keep every area

            lvl = a.get("warningLevel") or {}
            code = lvl.get("code") or "MESSAGE"
            label = lvl.get("sv") or lvl.get("en") or code
            items.append(
                {
                    "event": event,
                    "level": label,
                    "level_code": code,
                    "area": area_name,
                    "id": a.get("id"),
                    "in_polygon": inside,
                }
            )

    count = len(items)
    mode = "all" if show_all else "point_in_polygon"
    if count == 0:
        return {
            "warnings_count": 0,
            "warnings_summary": "Inga aktiva varningar för din plats",
            "warnings_list": [],
            "filter_area": area_opt or "geometry",
            "filter_mode": mode,
        }

    top = items[:3]
    bits = [f"{i['level']}: {i['event']} ({i['area']})" for i in top]
    extra = f" · +{count - 3} till" if count > 3 else ""
    summary = f"{count} aktiva · " + " · ".join(bits) + extra

    max_items = 20
    trimmed = len(items) > max_items
    return {
        "warnings_count": count,
        "warnings_summary": summary,
        "warnings_list": items[:max_items],
        "warnings_list_truncated": trimmed,
        "warnings_total": count,
        "filter_area": area_opt or "geometry",
        "filter_mode": mode,
    }


def compute_status(
    data: dict[str, Any],
    *,
    data_status_current: str,
    data_status_stale: str,
    data_status_none: str,
    cache_max_age_minutes: int,
    format_local_time,
) -> dict[str, Any]:
    """Compute data status, age and original success timestamps."""
    if not data.get("timeSeries"):
        status = data_status_none
    elif _data_is_stale(data):
        status = data_status_stale
    else:
        status = data_status_current
    return {
        "data_status": status,
        "data_status_last_success": format_local_time(data.get("last_success_at")),
        "data_status_fetched_at": format_local_time(data.get("fetched_at")),
        "data_status_age_minutes": _cache_age_minutes(data),
        "data_status_ttl_minutes": cache_max_age_minutes,
        "data_status_last_success_iso": data.get("last_success_at"),
        "data_status_fetched_at_iso": data.get("fetched_at"),
    }


# Backward-compatible alias
_compute_status = compute_status


def compute_bundles(data: dict[str, Any], compute_map: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Compute and store all entity bundles once per coordinator update."""
    return {name: fn(data) for name, fn in compute_map.items()}

def compute_derived(
    series: list[dict[str, Any]],
    *,
    hass: Any,
    strang_hours: float | None,
    strang_last_hour_end: str | None,
    sunshine_hours_today_func,
    now_ts: float,
    bad_visibility_km: float,
    format_local_time,
    visibility_text,
    relative_when_sv,
) -> dict[str, Any]:
    """Compute derived sensors from the full timeSeries."""
    horizon_12h = now_ts + 12 * 3600
    horizon_48h = now_ts + 48 * 3600

    result: dict[str, Any] = {
        "sunshine_hours_today": None,
        "sunshine_daylight_hours_today": None,
        "sunshine_source": "smhi_cloud_estimate",
        "sunshine_observed_hours": None,
        "sunshine_forecast_remaining_hours": None,
        "next_precip_type": "Ingen nederbörd väntas",
        "next_precip_amount": None,
        "next_precip_time": "Ingen nederbörd",
        "precip_next_12h": 0.0,
        "thunder_risk_12h": 0,
        "next_bad_visibility": "God sikt",
        "next_bad_visibility_time": None,
        "next_snow_share": "Ingen nederbörd väntas",
    }
    result.update(
        sunshine_hours_today_func(
            series,
            hass,
            strang_hours=strang_hours,
            strang_last_hour_end=strang_last_hour_end,
        )
    )

    found_precip = False
    found_bad_vis = False
    precip_sum = 0.0
    max_tstm = 0.0
    max_tstm_time: str | None = None
    thunder_symbol_seen = False

    points: list[tuple[Any, dict[str, Any], float]] = []
    for e in series:
        if not e or "time" not in e or "data" not in e:
            continue
        dt = dt_util.parse_datetime(e["time"])
        if dt is None:
            continue
        points.append((dt, e, dt.timestamp()))

    for idx, (dt, e, ts) in enumerate(points):
        d = e["data"]

        # 12h precip sum – same window as template: now .. now+12h
        if now_ts <= ts <= horizon_12h:
            amount = _precip_event_value(d)
            if amount is not None:
                next_ts = points[idx + 1][2] if idx + 1 < len(points) else None
                prev_ts = points[idx - 1][2] if idx - 1 >= 0 else None
                interval_hours = 1.0
                if next_ts is not None:
                    delta_h = (next_ts - ts) / 3600
                    if 0 < delta_h <= 6:
                        interval_hours = delta_h
                elif prev_ts is not None:
                    delta_h = (ts - prev_ts) / 3600
                    if 0 < delta_h <= 6:
                        interval_hours = delta_h
                remaining_hours = max(0.0, (horizon_12h - ts) / 3600)
                precip_sum += amount * min(interval_hours, remaining_hours)

            try:
                tstm = float(d.get("thunderstorm_probability") or 0)
                if tstm > max_tstm:
                    max_tstm = tstm
                    max_tstm_time = e["time"]
            except (TypeError, ValueError):
                pass
            # symbol 11/21 indicates thunder but does not invent a percentage.
            sym = int(d.get("symbol_code") or 0)
            if sym in (11, 21):
                thunder_symbol_seen = True
                if max_tstm_time is None:
                    max_tstm_time = e["time"]

        # Next real precipitation – include ongoing event.
        if not found_precip:
            amount = _precip_event_value(d)
            if amount is not None:
                if ts >= now_ts:
                    found_precip = True
                else:
                    # Ongoing: previous point was wet and this point is the nearest/just-before-now wet point.
                    prev_ts = points[idx - 1][2] if idx - 1 >= 0 else None
                    next_ts = points[idx + 1][2] if idx + 1 < len(points) else None
                    if now_ts - 3600 <= ts < now_ts and (next_ts is None or next_ts >= now_ts):
                        found_precip = True
                    elif prev_ts is not None and now_ts - 3600 <= prev_ts < now_ts:
                        found_precip = True
                if found_precip:
                    result["next_precip_type"] = _precip_type_label(d)
                    result["next_precip_amount"] = round(amount, 2)
                    result["next_precip_time_iso"] = e["time"]
                    result["next_snow_share"] = _snow_share_text(d)

        # Next moderate/bad visibility within 48h (template: vis < 10)
        if not found_bad_vis and now_ts <= ts <= horizon_48h:
            try:
                vis = float(d.get("visibility_in_air"))
            except (TypeError, ValueError):
                vis = None
            if vis is not None and vis < bad_visibility_km:
                found_bad_vis = True
                result["next_bad_visibility"] = visibility_text(vis, e["time"])
                result["next_bad_visibility_time"] = format_local_time(e["time"])
                result["next_bad_visibility_time_iso"] = e["time"]
                result["next_bad_visibility_km"] = vis

    result["next_precip_time"] = _precip_period_text(series, now_ts)
    result["precip_next_12h"] = round(precip_sum, 1)
    risk_pct = int(round(max_tstm))
    result["thunder_risk_12h"] = risk_pct
    if risk_pct == 0:
        if thunder_symbol_seen:
            when = relative_when_sv(max_tstm_time)
            result["thunder_risk_text"] = f"Åska möjlig {when}".strip()
        else:
            result["thunder_risk_text"] = "Ingen åskrisk"
    else:
        when = relative_when_sv(max_tstm_time)
        if risk_pct < 25:
            level = "Liten åskrisk"
        elif risk_pct < 50:
            level = "Måttlig åskrisk"
        else:
            level = "Hög åskrisk"
        result["thunder_risk_text"] = (
            f"{level} {risk_pct}% {when}".strip()
        )
    return result


def is_night(
    dt: Any,
    hass: Any,
    *,
    latitude: float | None = None,
    longitude: float | None = None,
) -> bool:
    """Night for *this forecast timestamp*.

    When coordinates are provided, use astral for the entry location instead of
    Home Assistant's home location.
    """
    if dt is None:
        hour = dt_util.now().hour
        return hour < 6 or hour >= 21

    when = dt_util.as_utc(dt)

    if latitude is not None and longitude is not None:
        try:
            from astral import LocationInfo
            from astral.sun import elevation

            loc = LocationInfo(latitude=float(latitude), longitude=float(longitude))
            return elevation(loc.observer, when) <= 0
        except Exception:  # noqa: BLE001
            pass

    try:
        from homeassistant.helpers.sun import is_up  # HA core dependency

        return not is_up(hass, when)
    except Exception:  # noqa: BLE001
        pass

    hour = dt_util.as_local(dt).hour
    return hour < 6 or hour >= 21


def compute_sunshine_hours_today(
    series: list[dict[str, Any]],
    hass: Any,
    strang_hours: float | None = None,
    strang_last_hour_end: str | None = None,
    *,
    is_night_func,
) -> dict[str, Any]:
    """Estimate today's sunshine hours.

    Uses SMHI STRÅNG (param 119, sunshine duration minutes/hour) when available
    for the completed part of today. For remaining/future daylight intervals it
    falls back to a cloud-cover estimate from the snow1g forecast.

    STRÅNG is an analysis product and may lag or be missing; cloud estimate is
    then used for the full day.
    """
    today = dt_util.now().date()
    now = dt_util.now()

    # Forecast cloud estimate for daylight intervals today.
    cloud_total = 0.0
    daylight_hours = 0.0
    counted = 0
    points: list[tuple[Any, dict[str, Any]]] = []
    for e in series or []:
        if not e or "time" not in e or "data" not in e:
            continue
        dt = dt_util.parse_datetime(e.get("time"))
        if dt is None:
            continue
        points.append((dt, e.get("data") or {}))

    for idx, (dt, data) in enumerate(points):
        local = dt_util.as_local(dt)
        if local.date() != today:
            continue
        if idx + 1 < len(points):
            next_dt = points[idx + 1][0]
            hours = (next_dt - dt).total_seconds() / 3600
        else:
            hours = 1.0
        if hours <= 0 or hours > 12:
            hours = 1.0

        sample_offsets = (0.0, hours / 2.0, max(hours - 0.01, 0.0))
        sun_samples = 0
        from datetime import timedelta
        for off in sample_offsets:
            sample_dt = dt + timedelta(hours=off)
            if not is_night_func(sample_dt, hass):
                sun_samples += 1
        daylight_fraction = sun_samples / len(sample_offsets)
        if daylight_fraction <= 0:
            continue

        factor = _sunshine_factor(data)
        daylight_hours += hours * daylight_fraction
        cloud_total += hours * daylight_fraction * factor
        counted += 1

    cloud_hours = round(cloud_total, 1) if counted > 0 else 0.0
    daylight_hours_r = round(daylight_hours, 1) if counted > 0 else 0.0

    # If STRÅNG has data, use it for the observed part of today and keep cloud
    # estimate only for future daylight hours not yet covered by STRÅNG.
    if strang_hours is not None:
        # Start forecast remainder at the end of the last completed STRÅNG hour.
        # This prevents both gaps (STRÅNG lag) and double-counting (ongoing hour).
        # Note: todo text suggested max(now,last_end) but that would drop the lag
        # gap; using last_end (when known) is the correct boundary.
        forecast_from = now
        last_end_dt = dt_util.parse_datetime(strang_last_hour_end) if strang_last_hour_end else None
        if last_end_dt is not None:
            forecast_from = dt_util.as_utc(last_end_dt)

        future_cloud = 0.0
        for idx, (dt, data) in enumerate(points):
            local = dt_util.as_local(dt)
            if local.date() != today:
                continue
            if idx + 1 < len(points):
                next_dt = points[idx + 1][0]
                hours = (next_dt - dt).total_seconds() / 3600
            else:
                hours = 1.0
            if hours <= 0 or hours > 12:
                hours = 1.0
            interval_end = dt + timedelta(hours=hours)
            if interval_end <= forecast_from:
                continue
            start = dt if dt >= forecast_from else forecast_from
            rem_hours = (interval_end - start).total_seconds() / 3600
            if rem_hours <= 0:
                continue
            sample_offsets = (0.0, rem_hours / 2.0, max(rem_hours - 0.01, 0.0))
            sun_samples = 0
            for off in sample_offsets:
                sample_dt = start + timedelta(hours=off)
                if not is_night_func(sample_dt, hass):
                    sun_samples += 1
            daylight_fraction = sun_samples / len(sample_offsets)
            if daylight_fraction <= 0:
                continue
            future_cloud += rem_hours * daylight_fraction * _sunshine_factor(data)

        total = float(strang_hours) + future_cloud
        return {
            "sunshine_hours_today": round(max(0.0, total), 1),
            "sunshine_daylight_hours_today": daylight_hours_r,
            "sunshine_source": "smhi_strang_plus_forecast",
            "sunshine_observed_hours": round(float(strang_hours), 2),
            "sunshine_forecast_remaining_hours": round(max(0.0, future_cloud), 2),
            "sunshine_strang_last_hour": strang_last_hour_end,
        }

    return {
        "sunshine_hours_today": cloud_hours,
        "sunshine_daylight_hours_today": daylight_hours_r,
        "sunshine_source": "smhi_cloud_estimate",
    }


def nearest_entry(series: list[dict[str, Any]], now_ts: float) -> dict[str, Any] | None:
    """Pick timeSeries entry closest to now."""
    best: dict[str, Any] | None = None
    best_diff = float("inf")
    for e in series:
        if not e or "time" not in e:
            continue
        dt = dt_util.parse_datetime(e["time"])
        if dt is None:
            continue
        diff = abs(dt.timestamp() - now_ts)
        if diff < best_diff:
            best_diff = diff
            best = e
    return best


def restore_cache_state(data: dict[str, Any] | None) -> dict[str, Any]:
    """Restore persisted coordinator cache state."""
    if not data or not isinstance(data, dict):
        return {"last_good": None, "last_cloud_base": None, "last_cloud_top": None}
    last_good = data.get("last_good")
    if not (isinstance(last_good, dict) and last_good.get("timeSeries")):
        last_good = None
    def _f(val: Any) -> float | None:
        try:
            return float(val) if val is not None else None
        except (TypeError, ValueError):
            return None
    return {
        "last_good": last_good,
        "last_cloud_base": _f(data.get("last_cloud_base")),
        "last_cloud_top": _f(data.get("last_cloud_top")),
        "saved_at": data.get("saved_at"),
    }


def build_cache_payload(
    *,
    saved_at: str,
    last_good: dict[str, Any] | None,
    last_cloud_base: float | None,
    last_cloud_top: float | None,
) -> dict[str, Any] | None:
    """Build persistent cache payload (without derived bundles)."""
    if last_good is None and last_cloud_base is None and last_cloud_top is None:
        return None
    clean_last_good = (
        {key: value for key, value in last_good.items() if key != "_bundles"}
        if last_good
        else None
    )
    return {
        "saved_at": saved_at,
        "last_good": clean_last_good,
        "last_cloud_base": last_cloud_base,
        "last_cloud_top": last_cloud_top,
    }


def resolve_warning_area_filter(options: dict[str, Any], data: dict[str, Any], *, warning_area_all: str) -> str | None:
    """Optional name filter. None = geometry-only (default). 'all' = no filter."""
    opt = options.get("warning_area")
    if opt is None:
        opt = data.get("warning_area")
    if opt is not None and str(opt).strip().lower() in (
        warning_area_all,
        "*",
        "alla",
        "all",
    ):
        return warning_area_all
    if opt is not None and str(opt).strip():
        return str(opt).strip()
    return None


def empty_fetch_result(*, lat: float, lon: float, fetched_at: str) -> dict[str, Any]:
    """Build the initial result skeleton for a coordinator update."""
    return {
        "timeSeries": [],
        "fetched_at": fetched_at,
        "latitude": lat,
        "longitude": lon,
        "createdTime": None,
        "referenceTime": None,
        "geometry": None,
        "fire": None,
        "warnings": [],
        "last_success_at": None,
    }


def merge_fetch_result(
    *,
    previous: dict[str, Any] | None,
    result: dict[str, Any],
    snow_ok: bool,
    layer_ok: dict[str, bool],
    lat: float,
    lon: float,
) -> dict[str, Any] | None:
    """Merge a new fetch result with previous cache.

    Returns the final data dict, or None when forecast failed and there is no
    previous cache to fall back to.
    """
    previous = dict(previous or {})
    for key, ok in layer_ok.items():
        if ok:
            result[f"last_{key}_success_at"] = result["fetched_at"]
        else:
            result[key] = previous.get(key, result.get(key))
            result[f"last_{key}_success_at"] = previous.get(f"last_{key}_success_at")

    if snow_ok:
        final = dict(result)
        final["last_success_at"] = result["fetched_at"]
        return final

    if not previous:
        return None
    final = dict(previous)
    for key, ok in layer_ok.items():
        if ok:
            final[key] = result[key]
            final[f"last_{key}_success_at"] = result[f"last_{key}_success_at"]
    # STRÅNG is best-effort and date-specific; never carry old values.
    final["strang"] = result.get("strang")
    # last_success_at deliberately stays at the last snow1g success.
    final["fetched_at"] = result["fetched_at"]
    final["latitude"] = lat
    final["longitude"] = lon
    return final

def resolve_fetch_update(
    *,
    previous: dict[str, Any] | None,
    result: dict[str, Any],
    lat: float,
    lon: float,
) -> dict[str, Any] | None:
    """Resolve a collected layer result into final coordinator data.

    Pops `_layer_ok` from *result* (same contract as coordinator fetch flow).
    Returns None when forecast failed and there is no previous cache.
    """
    layer_ok = result.pop("_layer_ok")
    snow_ok = bool(layer_ok.get("snow"))
    return merge_fetch_result(
        previous=previous,
        result=result,
        snow_ok=snow_ok,
        layer_ok={k: bool(v) for k, v in layer_ok.items() if k != "snow"},
        lat=lat,
        lon=lon,
    )


def compute_water(data: dict[str, Any]) -> dict[str, Any]:
    """Compute water observation fields."""
    return dict(data.get("water") or {})


def compute_ice(data: dict[str, Any]) -> dict[str, Any]:
    """Compute ice observation fields."""
    return dict(data.get("ice") or {})


def resolve_observation_options(
    options: dict[str, Any],
    *,
    enable_key: str,
    source_key: str | None = None,
    station_key: str,
    default_source: str | None = None,
) -> dict[str, Any]:
    """Resolve common observation options from config entry options."""
    enabled = bool(options.get(enable_key, False))
    source = options.get(source_key, default_source) if source_key else None
    station_id = str(options.get(station_key) or "").strip() or None
    return {"enabled": enabled, "source": source, "station_id": station_id}

def round_location(lat: Any, lon: Any, *, decimals: int = 4) -> tuple[float, float]:
    """Round coordinates used for SMHI endpoints and cache keys."""
    return round(float(lat), decimals), round(float(lon), decimals)


def compute_current(
    series: list[dict[str, Any]],
    entry: dict[str, Any] | None,
    *,
    hass: Any,
    now_ts: float,
    last_cloud_base: float | None,
    last_cloud_top: float | None,
    is_night_func,
    condition_sv: dict[str, str],
    wind_direction_sv,
) -> tuple[dict[str, Any], float | None, float | None]:
    """Compute current values + condition from nearest point.

    Returns (bundle, new_last_cloud_base, new_last_cloud_top).
    """
    if not entry:
        return {}, last_cloud_base, last_cloud_top

    raw_data = dict(entry.get("data") or {})
    symbol = int(raw_data.get("symbol_code") or 6)
    dt = dt_util.parse_datetime(entry["time"])
    night = is_night_func(dt, hass) if dt else False
    condition = _symbol_to_condition(symbol, night)
    raw_data["condition"] = condition
    raw_data["condition_sv"] = condition_sv.get(condition, condition)
    raw_data["time"] = entry["time"]
    raw_data["feels_like"] = _feels_like(
        raw_data.get("air_temperature"),
        raw_data.get("wind_speed"),
        raw_data.get("relative_humidity"),
    )
    # Molnmängd % – snow1g: cloud_area_fraction (0–8 oktas) same as old template
    caf = raw_data.get("cloud_area_fraction")
    if caf is not None:
        try:
            raw_data["cloud_cover_pct"] = int(round(float(caf) / 8 * 100))
        except (TypeError, ValueError):
            raw_data["cloud_cover_pct"] = None
    elif raw_data.get("cloud_cover") is not None:
        try:
            # already oktas 0–8
            raw_data["cloud_cover_pct"] = int(round(float(raw_data["cloud_cover"]) / 8 * 100))
        except (TypeError, ValueError):
            raw_data["cloud_cover_pct"] = None
    else:
        raw_data["cloud_cover_pct"] = None
    # Cloud levels % (oktas 0–8 → percent)
    for src, dst in (
        ("low_type_cloud_area_fraction", "low_cloud_pct"),
        ("medium_type_cloud_area_fraction", "medium_cloud_pct"),
        ("high_type_cloud_area_fraction", "high_cloud_pct"),
    ):
        raw = raw_data.get(src)
        if raw is not None:
            try:
                v = float(raw)
                if v in (-8.0, 9999.0):
                    raw_data[dst] = None
                else:
                    raw_data[dst] = int(round(v / 8 * 100))
            except (TypeError, ValueError):
                raw_data[dst] = None
        else:
            raw_data[dst] = None

    def _resolve(key: str, held: float | None) -> tuple[float | None, str]:
        val = _valid_cloud_altitude(raw_data.get(key))
        if val is not None:
            return val, "current"
        val = _cloud_altitude_from_series(series, key, now_ts)
        if val is not None:
            return val, "series"
        if held is not None:
            return held, "cache"
        return None, "none"

    base, base_source = _resolve("cloud_base_altitude", last_cloud_base)
    top, top_source = _resolve("cloud_top_altitude", last_cloud_top)
    raw_data["cloud_base_altitude"] = base
    raw_data["cloud_top_altitude"] = top
    raw_data["cloud_base_altitude_estimated"] = base_source != "current"
    raw_data["cloud_top_altitude_estimated"] = top_source != "current"
    raw_data["cloud_altitude_source"] = f"{base_source}/{top_source}"
    if base is not None:
        last_cloud_base = base
    if top is not None:
        last_cloud_top = top

    raw_data["cloud_type"] = _cloud_type(raw_data)
    raw_data["wind_direction_sv"] = wind_direction_sv(
        raw_data.get("wind_from_direction")
    )
    return raw_data, last_cloud_base, last_cloud_top
