"""Zone-rekenwerk: punten in een veelhoek en voertuigen tellen.

Deze module gebruikt alleen standaard Python, zodat hij los te testen is.
"""
from __future__ import annotations

try:  # binnen de component
    from .const import REF_HEIGHT, REF_WIDTH, VEHICLE_LABELS
except ImportError:  # los testen buiten Home Assistant
    REF_WIDTH, REF_HEIGHT = 1280, 800
    VEHICLE_LABELS = ("car", "van", "truck", "bus", "motor", "motorcycle")

Point = tuple[float, float]


def parse_zone(text: str) -> list[Point]:
    """Lees 'x,y x,y ...' als een lijst punten. Fout bij minder dan 3 punten."""
    points: list[Point] = []
    for part in (text or "").replace(";", " ").split():
        bits = part.split(",")
        if len(bits) != 2:
            raise ValueError(f"Punt '{part}' is geen x,y")
        points.append((float(bits[0]), float(bits[1])))
    if len(points) < 3:
        raise ValueError("Een zone heeft minstens 3 punten nodig")
    return points


def point_in_poly(x: float, y: float, poly: list[Point]) -> bool:
    """Stralenmethode: is het punt binnen de veelhoek?"""
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def _scale(poly: list[Point], sx: float, sy: float) -> list[Point]:
    return [(x * sx, y * sy) for x, y in poly]


def count_vehicles(
    detections: list[dict],
    zone: list[Point] | None,
    exclude: list[Point] | None,
    min_score: float,
    width: int | None = None,
    height: int | None = None,
) -> tuple[int, list[dict]]:
    """Tel voertuigen waarvan het midden in de zone valt en niet in de uitsluitzone."""
    sx = (width or REF_WIDTH) / REF_WIDTH
    sy = (height or REF_HEIGHT) / REF_HEIGHT
    zone_s = _scale(zone, sx, sy) if zone else None
    excl_s = _scale(exclude, sx, sy) if exclude else None
    found: list[dict] = []
    for det in detections or []:
        if str(det.get("label", "")).lower() not in VEHICLE_LABELS:
            continue
        try:
            score = float(det.get("score", 0))
            x1, y1, x2, y2 = [float(v) for v in det["box"]]
        except (KeyError, TypeError, ValueError):
            continue
        if score < min_score:
            continue
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        if zone_s and not point_in_poly(cx, cy, zone_s):
            continue
        if excl_s and point_in_poly(cx, cy, excl_s):
            continue
        found.append(det)
    return len(found), found
