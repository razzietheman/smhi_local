"""Pure derived/helper functions for SMHI Local."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .cache import round_location as _round_location
from .const import (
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


def _parse_dt(value: Any):
    """Parse a timestamp string to datetime, or None."""
    if not isinstance(value, str) or not value:
        return None
    return dt_util.parse_datetime(value)


def _entry_dt(entry: dict[str, Any]):
    """Return parsed datetime for a normalized/raw series entry."""
    return _parse_dt(entry.get("time"))


def _iter_series_points(series: list[dict[str, Any]]) -> list[tuple[Any, dict[str, Any]]]:
    """Return parsed (datetime, data) points from a raw time series."""
    points: list[tuple[Any, dict[str, Any]]] = []
    for e in series or []:
        if not e or "time" not in e or "data" not in e:
            continue
        dt = _entry_dt(e)
        if dt is None:
            continue
        points.append((dt, e.get("data") or {}))
    return points


def _interval_hours(points: list[tuple[Any, dict[str, Any]]], idx: int, dt: Any) -> float:
    """Return the interval length for a point, clamped to a sane range."""
    if idx + 1 < len(points):
        hours = (points[idx + 1][0] - dt).total_seconds() / 3600
    else:
        hours = 1.0
    if hours <= 0 or hours > 12:
        return 1.0
    return hours


def _daylight_fraction(start_dt: Any, hours: float, hass: Any, is_night_func) -> float:
    """Estimate daylight fraction for an interval by sampling start/mid/end."""
    sample_offsets = (0.0, hours / 2.0, max(hours - 0.01, 0.0))
    sun_samples = 0
    for off in sample_offsets:
        sample_dt = start_dt + timedelta(hours=off)
        if not is_night_func(sample_dt, hass):
            sun_samples += 1
    return sun_samples / len(sample_offsets)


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
    pcat = data.get("precipitation_category")
    try:
        code = int(pcat) if pcat is not None else None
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
    pcat = data.get("precipitation_category")
    try:
        code = int(pcat) if pcat is not None else None
    except (TypeError, ValueError):
        code = None
    try:
        temp = float(data.get("air_temperature") or 0)
    except (TypeError, ValueError):
        temp = 0.0

    # Snow share is only meaningful for snow/sleet categories.
    # Rain/drizzle/freezing rain categories are reported as not applicable to
    # avoid contradictory outputs like "Underkylt regn" + "71% snö".
    pure_rain = code in (3, 4, 5, 6, 8, 9) or (code in (1, 2) and temp > 2)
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
        if dt is None or "data" not in e:
            continue
        amount = _precip_event_value(e["data"])
        points.append((dt.timestamp(), e["time"], amount is not None))
    if not points:
        return "Ingen nederbörd"

    # Prefer an ongoing wet interval (covers now).
    start_idx = 0
    for i, (ts, _iso, wet) in enumerate(points):
        if not wet:
            continue
        next_ts = points[i + 1][0] if i + 1 < len(points) else ts + 3600
        if ts <= now_ts < next_ts:
            start_idx = i
            break
        if ts >= now_ts:
            start_idx = i
            break
    else:
        return "Ingen nederbörd"

    start_iso = None
    stop_iso = None
    raining = False
    last_wet_index: int | None = None

    def _step_seconds(index: int) -> float:
        ts_i = points[index][0]
        if index + 1 < len(points):
            delta = points[index + 1][0] - ts_i
            if 0 < delta <= 6 * 3600:
                return delta
        if index - 1 >= 0:
            delta = ts_i - points[index - 1][0]
            if 0 < delta <= 6 * 3600:
                return delta
        return 3600.0

    for i in range(start_idx, len(points)):
        ts, iso, wet = points[i]
        if ts < now_ts - 3600 and not wet:
            continue
        if wet and not raining:
            start_iso = iso
            stop_iso = iso
            raining = True
            last_wet_index = i
            continue
        if raining and wet:
            stop_iso = iso
            last_wet_index = i
            continue
        if raining and not wet:  # pragma: no branch - raining is always set before any dry point
            # End at start of first dry point (= end of previous wet interval).
            stop_iso = iso
            raining = False
            last_wet_index = None
            break

    if start_iso is None:  # pragma: no cover - start_idx is always a wet point
        return "Ingen nederbörd"
    if stop_iso is None:  # pragma: no cover - set together with start_iso
        stop_iso = start_iso

    # If the wet run reached end of series, stop_iso is the last wet point's
    # start time; extend by one interval length to represent the interval end.
    if raining and last_wet_index is not None:
        end_ts = points[last_wet_index][0] + _step_seconds(last_wet_index)
        stop_iso = dt_util.utc_from_timestamp(end_ts).isoformat()

    def parts(iso: str) -> tuple[str, str, str, str]:
        from .formatting import _MONTHS_SV, _WEEKDAYS_SV
        dt = _parse_dt(iso)
        if dt is None:  # pragma: no cover - iso comes from parsed series points
            return "??:??", "?", "?", "?"
        dtl = dt_util.as_local(dt)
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
        if v is None:
            return None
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
        dt = _parse_dt(e.get("time"))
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

def compute_derived(
    series: list[dict[str, Any]],
    *,
    hass: Any,
    strang_hours: float | None,
    strang_last_hour_end: str | None,
    today_observed_hours: float | None = None,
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
            today_observed_hours=today_observed_hours,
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

    for idx, (_dt, e, ts) in enumerate(points):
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
                    if (
                        now_ts - 3600 <= ts < now_ts
                        and (next_ts is None or next_ts >= now_ts)
                    ) or (
                        prev_ts is not None and now_ts - 3600 <= prev_ts < now_ts
                    ):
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
        except (ImportError, TypeError, ValueError, AttributeError, RuntimeError, KeyError):
            pass

    try:
        from homeassistant.helpers.sun import is_up  # HA core dependency

        return not is_up(hass, when)
    except (ImportError, TypeError, ValueError, AttributeError, RuntimeError, KeyError):
        pass

    hour = dt_util.as_local(dt).hour
    return hour < 6 or hour >= 21

# Longest gap between two samples that may count toward the running total.
# Prevents a long HA outage or restart from inventing a whole day of sunshine.
SUNSHINE_MAX_GAP_HOURS = 2.0


def accumulate_sunshine_hours(
    *,
    now: Any,
    total_hours: float | None,
    last_sample: Any,
    sample_date: Any,
    factor: float,
    daylight_fraction: float,
    max_gap_hours: float = SUNSHINE_MAX_GAP_HOURS,
) -> dict[str, Any]:
    """Accumulate estimated sunshine hours since the previous sample.

    Called once per coordinator update. The running total grows monotonically
    during the day and resets at local midnight. Only the interval between two
    samples is counted, so a restart cannot fabricate sunshine for the whole
    day: the first sample of a day only establishes a baseline.

    Returns ``hours`` (new total), ``last_sample`` (store for the next call),
    ``date`` (local date for reset detection) and ``added`` (this interval).
    """
    local_now = dt_util.as_local(now)
    today = local_now.date()
    total = max(0.0, float(total_hours or 0.0))
    previous = last_sample
    if sample_date != today:
        total = 0.0
        previous = None

    if previous is None:
        return {"hours": total, "last_sample": now, "date": today, "added": 0.0}

    try:
        elapsed = (now - previous).total_seconds() / 3600.0
    except (TypeError, AttributeError):
        return {"hours": total, "last_sample": now, "date": today, "added": 0.0}
    if elapsed < 0:
        elapsed = 0.0
    elapsed = min(elapsed, max_gap_hours)
    daylight = max(0.0, min(1.0, float(daylight_fraction)))
    sun = max(0.0, min(1.0, float(factor)))
    added = elapsed * daylight * sun
    return {"hours": total + added, "last_sample": now, "date": today, "added": added}


def compute_sunshine_hours_today(
    series: list[dict[str, Any]],
    hass: Any,
    strang_hours: float | None = None,
    strang_last_hour_end: str | None = None,
    *,
    today_observed_hours: float | None = None,
    is_night_func,
) -> dict[str, Any]:
    """Estimate today's sunshine hours.

    When ``today_observed_hours`` is given it becomes the sensor state: an
    accumulated estimate of sunshine so far today, kept monotonic by the
    coordinator. The remaining daylight is exposed as an attribute.

    The legacy STRÅNG blend is kept for backward compatibility, but STRÅNG
    (strang1g) is a historical analysis without data for the current day.
    """
    today = dt_util.now().date()
    now = dt_util.now()

    # Forecast cloud estimate for daylight intervals today.
    cloud_total = 0.0
    daylight_hours = 0.0
    counted = 0
    points = _iter_series_points(series)

    for idx, (dt, data) in enumerate(points):
        local = dt_util.as_local(dt)
        if local.date() != today:
            continue
        hours = _interval_hours(points, idx, dt)
        daylight_fraction = _daylight_fraction(dt, hours, hass, is_night_func)
        if daylight_fraction <= 0:
            continue

        factor = _sunshine_factor(data)
        daylight_hours += hours * daylight_fraction
        cloud_total += hours * daylight_fraction * factor
        counted += 1

    cloud_hours = round(cloud_total, 1) if counted > 0 else 0.0
    daylight_hours_r = round(daylight_hours, 1) if counted > 0 else 0.0

    # Running estimate accumulated poll by poll by the coordinator. This is the
    # only source that can grow monotonically through the day: the forecast
    # series starts at "now", so the morning cannot be reconstructed from it.
    if today_observed_hours is not None:
        future_cloud = 0.0
        for idx, (dt, data) in enumerate(points):
            local = dt_util.as_local(dt)
            if local.date() != today:
                continue
            hours = _interval_hours(points, idx, dt)
            interval_end = dt + timedelta(hours=hours)
            if interval_end <= now:
                continue
            start = dt if dt >= now else now
            rem_hours = (interval_end - start).total_seconds() / 3600
            if rem_hours <= 0:  # pragma: no cover - interval_end > now guarantees rem_hours > 0
                continue
            daylight_fraction = _daylight_fraction(start, rem_hours, hass, is_night_func)
            if daylight_fraction <= 0:
                continue
            future_cloud += rem_hours * daylight_fraction * _sunshine_factor(data)

        observed = max(0.0, float(today_observed_hours))
        return {
            "sunshine_hours_today": round(observed, 1),
            "sunshine_daylight_hours_today": daylight_hours_r,
            "sunshine_observed_hours": round(observed, 2),
            "sunshine_forecast_remaining_hours": round(max(0.0, future_cloud), 2),
            "sunshine_estimated_total_hours": round(observed + max(0.0, future_cloud), 1),
            "sunshine_source": "smhi_cloud_estimate",
            "sunshine_strang_last_hour": None,
        }

    # Legacy: if STRÅNG has data, use it for the observed part of today and keep
    # cloud estimate only for future daylight hours not yet covered by STRÅNG.
    if strang_hours is not None:
        # Start forecast remainder at the end of the last completed STRÅNG hour.
        # This prevents both gaps (STRÅNG lag) and double-counting (ongoing hour).
        # Note: todo text suggested max(now,last_end) but that would drop the lag
        # gap; using last_end (when known) is the correct boundary.
        forecast_from = now
        last_end_dt = _parse_dt(strang_last_hour_end)
        if last_end_dt is not None:
            forecast_from = dt_util.as_utc(last_end_dt)

        future_cloud = 0.0
        for idx, (dt, data) in enumerate(points):
            local = dt_util.as_local(dt)
            if local.date() != today:
                continue
            hours = _interval_hours(points, idx, dt)
            interval_end = dt + timedelta(hours=hours)
            if interval_end <= forecast_from:
                continue
            start = dt if dt >= forecast_from else forecast_from
            rem_hours = (interval_end - start).total_seconds() / 3600
            if rem_hours <= 0:  # pragma: no cover - interval_end > forecast_from guarantees rem_hours > 0
                continue
            daylight_fraction = _daylight_fraction(start, rem_hours, hass, is_night_func)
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
        dt = _parse_dt(e.get("time"))
        if dt is None:
            continue
        diff = abs(dt.timestamp() - now_ts)
        if diff < best_diff:
            best_diff = diff
            best = e
    return best

def round_location(lat: Any, lon: Any, *, decimals: int = 4) -> tuple[float, float]:
    """Round coordinates used for SMHI endpoints and cache keys."""
    return _round_location(lat, lon, decimals=decimals)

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
