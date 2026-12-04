"""Small geometry helpers: distances and "which district is this point in".

District shapes arrive as GeoJSON (Polygon / MultiPolygon, bare or as a Feature)
or as WKT text; both are reduced to lists of rings of (lon, lat) pairs. Planar
ray casting is accurate enough at the scale of one town.
"""

import math
import re
from typing import Any

Ring = list[tuple[float, float]]  # (lon, lat)
Shape = list[list[Ring]]  # polygons, each: outer ring + holes

EARTH_KM = 6371.0


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(a))


def _ring(coords: Any) -> Ring:
    return [(float(c[0]), float(c[1])) for c in coords if isinstance(c, (list, tuple)) and len(c) >= 2]


def _from_geojson(geom: dict[str, Any]) -> Shape | None:
    if geom.get("type") == "Feature":
        geom = geom.get("geometry") or {}
    kind, coords = geom.get("type"), geom.get("coordinates")
    if not isinstance(coords, list):
        return None
    if kind == "Polygon":
        return [[_ring(r) for r in coords]]
    if kind == "MultiPolygon":
        return [[_ring(r) for r in poly] for poly in coords]
    return None


_WKT_RING = re.compile(r"\(([^()]+)\)")


def _from_wkt(text: str) -> Shape | None:
    """POLYGON ((x y, ...), (hole)) and MULTIPOLYGON (((...)), ((...))). An SRID= prefix is ignored."""
    t = text.split(";", 1)[-1].strip().upper()
    if not t.startswith(("POLYGON", "MULTIPOLYGON")):
        return None
    body = t[t.index("("):]
    polys = re.split(r"\)\s*\)\s*,\s*\(\s*\(", body) if t.startswith("MULTI") else [body]
    shape = []
    for poly in polys:
        rings = []
        for m in _WKT_RING.finditer(poly if poly.startswith("(") else f"(({poly}))"):
            pts = [p.split() for p in m.group(1).split(",")]
            rings.append([(float(p[0]), float(p[1])) for p in pts if len(p) >= 2])
        if rings:
            shape.append(rings)
    return shape or None


def parse_shape(value: Any) -> Shape | None:
    if isinstance(value, dict):
        return _from_geojson(value)
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("{"):
            import json

            try:
                return _from_geojson(json.loads(stripped))
            except ValueError:
                return None
        return _from_wkt(stripped)
    return None


def _in_ring(lon: float, lat: float, ring: Ring) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def area_km2(shape: Shape) -> float:
    """Planar area (outer rings minus holes); accurate enough at the scale of one town."""

    def ring_area(ring: Ring) -> float:
        if len(ring) < 3:
            return 0.0
        scale = math.cos(math.radians(sum(lat for _, lat in ring) / len(ring)))
        points = [(math.radians(lon) * EARTH_KM * scale, math.radians(lat) * EARTH_KM) for lon, lat in ring]
        return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]))) / 2

    return sum(ring_area(rings[0]) - sum(map(ring_area, rings[1:])) for rings in shape if rings)


def contains(shape: Shape, lat: float, lon: float) -> bool:
    for rings in shape:
        if rings and _in_ring(lon, lat, rings[0]) and not any(_in_ring(lon, lat, h) for h in rings[1:]):
            return True
    return False
