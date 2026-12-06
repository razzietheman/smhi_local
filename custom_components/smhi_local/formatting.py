"""Formatting helpers for SMHI Local."""
from __future__ import annotations

from homeassistant.util import dt as dt_util

CONDITION_SV = {
    "clear-night": "Klar natt",
    "sunny": "Klart",
    "partlycloudy": "Växlande molnighet",
    "cloudy": "Mulet",
    "rainy": "Regn",
    "snowy-rainy": "Snöblandat regn",
    "snowy": "Snö",
    "lightning-rainy": "Åska",
    "fog": "Dimma",
}

_MONTHS_SV = {
    1: "januari",
    2: "februari",
    3: "mars",
    4: "april",
    5: "maj",
    6: "juni",
    7: "juli",
    8: "augusti",
    9: "september",
    10: "oktober",
    11: "november",
    12: "december",
}
_WEEKDAYS_SV = {
    0: "måndag",
    1: "tisdag",
    2: "onsdag",
    3: "torsdag",
    4: "fredag",
    5: "lördag",
    6: "söndag",
}


def _format_local_time(iso: str | None) -> str | None:
    """Format ISO to local 'YYYY-MM-DD HH:MM'."""
    if not iso:
        return None
    dt = dt_util.parse_datetime(iso)
    if dt is None:
        return iso
    return dt_util.as_local(dt).strftime("%Y-%m-%d %H:%M")


def _wind_direction_sv(degrees: float | None) -> str:
    """Bearing → Swedish compass label (16-point)."""
    if degrees is None:
        return "Okänt"
    try:
        d = float(degrees) % 360
    except (TypeError, ValueError):
        return "Okänt"
    if d >= 348.75 or d < 11.25:
        return "Nord"
    if d < 33.75:
        return "Nord-Nordost"
    if d < 56.25:
        return "Nordost"
    if d < 78.75:
        return "Ost-Nordost"
    if d < 101.25:
        return "Ost"
    if d < 123.75:
        return "Ost-Sydost"
    if d < 146.25:
        return "Sydost"
    if d < 168.75:
        return "Syd-Sydost"
    if d < 191.25:
        return "Syd"
    if d < 213.75:
        return "Syd-Sydväst"
    if d < 236.25:
        return "Sydväst"
    if d < 258.75:
        return "Väst-Sydväst"
    if d < 281.25:
        return "Väst"
    if d < 303.75:
        return "Väst-Nordväst"
    if d < 326.25:
        return "Nordväst"
    return "Nord-Nordväst"


def _relative_when_sv(iso: str | None) -> str:
    """Relative time phrase matching premium weather report style.

    Day parts: natt 00–06, morgon/bitti 06–09, förmiddag 09–12,
    eftermiddag 12–18, kväll 18–24. 06:00 is *not* förmiddag.
    """
    if not iso:
        return ""
    dt = dt_util.parse_datetime(iso)
    if dt is None:
        return ""
    dtl = dt_util.as_local(dt)
    today = dt_util.now().date()
    days = (dtl.date() - today).days
    h = dtl.hour
    hh = dtl.strftime("%H")
    wd = _WEEKDAYS_SV[dtl.weekday()]

    if h < 6:
        part = "natt"
    elif h < 9:
        part = "bitti"
    elif h < 12:
        part = "förmiddag"
    elif h < 18:
        part = "eftermiddag"
    else:
        part = "kväll"

    if days == 0:
        if part == "natt":
            return f"i natt klockan {hh}"
        if part == "bitti":
            return f"på morgonen klockan {hh}"
        if part == "kväll":
            return f"i kväll klockan {hh}"
        return f"på {part}en klockan {hh}"
    if days == 1:
        if part == "bitti":
            return f"i morgon bitti klockan {hh}"
        if part == "natt":
            return f"i morgon natt klockan {hh}"
        return f"i morgon {part} klockan {hh}"
    if part == "bitti":
        return f"på {wd} bitti klockan {hh}"
    return f"på {wd} {part} klockan {hh}"


def _visibility_label(vis: float) -> str:
    """Classify visibility like template sensor.smhi_nasta_daliga_sikt."""
    if vis < 1:
        return "Mycket dålig sikt"
    if vis < 4:
        return "Dålig sikt"
    if vis < 10:
        return "Måttlig sikt"
    return "God sikt"


def _format_datum_kl(iso: str) -> str:
    """'onsdag 21 oktober kl 19:00'."""
    dt = dt_util.parse_datetime(iso)
    if dt is None:
        return ""
    local = dt_util.as_local(dt)
    wd = _WEEKDAYS_SV[local.weekday()]
    month = _MONTHS_SV[local.month]
    return f"{wd} {local.day} {month} kl {local.strftime('%H:%M')}"


def _visibility_text(vis: float, iso: str) -> str:
    label = _visibility_label(vis)
    # Match template style: integers without decimals, fractions with one.
    vis_s = f"{vis:g}" if vis == int(vis) else f"{vis:.1f}"
    return f"{label} ({vis_s} km), {_format_datum_kl(iso)}"
