"""Pure-Python field boundary validation and area estimation helpers (NO AWS imports).

All areas computed here are ESTIMATES from user-drawn boundaries, NOT officially
surveyed land records. Uses a local equirectangular projection suitable for
small agricultural fields (sub-square-kilometer scale).
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple


EARTH_RADIUS_M = 6_371_000.0
SQM_PER_ACRE = 4_046.8564224
SQM_PER_HECTARE = 10_000.0


def normalize_boundary(raw: Any) -> Tuple[Optional[List[Dict[str, float]]], Optional[str]]:
    """Validate and normalize an optional field polygon boundary.

    Accepts a list of {"lat": float, "lng": float} dicts or [[lat, lng], ...] pairs.
    Returns (normalized_points, error_message). If raw is None or empty, returns (None, None).
    """
    if raw is None or raw == [] or raw == "":
        return None, None
    if not isinstance(raw, list):
        return None, "Field boundary must be a list of coordinate points."
    if len(raw) < 3:
        return None, "A field boundary needs at least 3 corner points."
    if len(raw) > 200:
        return None, "Field boundary has too many points (max 200)."

    points: List[Dict[str, float]] = []
    for item in raw:
        try:
            if isinstance(item, dict):
                lat = float(item["lat"])
                lng = float(item["lng"])
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                lat = float(item[0])
                lng = float(item[1])
            else:
                return None, "Invalid boundary coordinate format."
        except (KeyError, TypeError, ValueError):
            return None, "Boundary coordinates must be valid numbers."

        if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
            return None, "Boundary coordinates are out of range."
        points.append({"lat": round(lat, 6), "lng": round(lng, 6)})

    return points, None


def estimate_polygon_area_sqm(points: Optional[List[Dict[str, float]]]) -> float:
    """Estimate polygon area in square meters using local equirectangular shoelace."""
    if not points or len(points) < 3:
        return 0.0

    ref_lat = sum(p["lat"] for p in points) / len(points)
    ref_lng = sum(p["lng"] for p in points) / len(points)
    cos_lat = math.cos(math.radians(ref_lat))

    xy: List[Tuple[float, float]] = []
    for p in points:
        x = math.radians(p["lng"] - ref_lng) * EARTH_RADIUS_M * cos_lat
        y = math.radians(p["lat"] - ref_lat) * EARTH_RADIUS_M
        xy.append((x, y))

    area2 = 0.0
    n = len(xy)
    for i in range(n):
        x1, y1 = xy[i]
        x2, y2 = xy[(i + 1) % n]
        area2 += x1 * y2 - x2 * y1

    return round(abs(area2) * 0.5, 1)


def compute_area_estimates(points: Optional[List[Dict[str, float]]]) -> Dict[str, Optional[float]]:
    """Return estimated area in square meters, acres, and hectares."""
    sqm = estimate_polygon_area_sqm(points)
    if sqm <= 0.0:
        return {"areaSqm": None, "areaAcres": None, "areaHectares": None}
    return {
        "areaSqm": round(sqm, 1),
        "areaAcres": round(sqm / SQM_PER_ACRE, 2),
        "areaHectares": round(sqm / SQM_PER_HECTARE, 2),
    }


def polygon_centroid(points: List[Dict[str, float]]) -> Tuple[float, float]:
    """Simple average center of polygon vertices."""
    lat = sum(p["lat"] for p in points) / len(points)
    lng = sum(p["lng"] for p in points) / len(points)
    return round(lat, 6), round(lng, 6)
