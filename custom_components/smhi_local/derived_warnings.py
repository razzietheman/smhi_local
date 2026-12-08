"""Pure derived/helper functions for SMHI Local."""
from __future__ import annotations

from typing import Any

from .cache import build_cache_payload as _build_cache_payload
from .cache import restore_cache_state as _restore_cache_state

build_cache_payload = _build_cache_payload
restore_cache_state = _restore_cache_state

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
