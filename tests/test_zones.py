"""Test van het tellen in zones, met de filter voor dubbele kaders.

Starten: python tests/test_zones.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "oprit_detect"))
from zones import count_vehicles, parse_zone  # noqa: E402

ZONE = parse_zone("0,285 250,255 500,225 700,205 980,200 1050,800 0,800")
STRAAT = parse_zone(
    "0,175 0,0 245,0 427,0 623,0 980,0 1280,0 1280,235 980,200 700,205 500,225 250,255 0,285"
)


def car(score, box):
    return {"label": "car", "score": score, "box": box}


# Valse melding van 19/12 23:48: de linkse auto werd ook een tweede keer gezien.
n, found = count_vehicles(
    [
        car(0.892, [664.5, 432.7, 973.4, 773.8]),
        car(0.807, [115.9, 470.8, 502.0, 751.3]),
        car(0.506, [-4.1, 306.8, 419.4, 788.1]),
    ],
    ZONE, STRAAT, 0.05, 1280, 800,
)
assert n == 2 and [d["score"] for d in found] == [0.892, 0.807], found

# Twee auto's naast elkaar die een beetje overlappen blijven er twee.
n, _ = count_vehicles(
    [car(0.9, [100, 450, 500, 790]), car(0.8, [420, 450, 820, 790])], ZONE, STRAAT, 0.05, 1280, 800
)
assert n == 2

# Een auto op straat filtert een auto op de oprit niet weg.
n, _ = count_vehicles(
    [car(0.95, [600, 150, 700, 230]), car(0.6, [560, 140, 900, 560])], ZONE, STRAAT, 0.05, 1280, 800
)
assert n == 1

# Bezorger van 28/12 14:28 (score 0.20): met drempel 0.5 telt hij niet,
# met de twijfeldrempel 0.05 wel (twijfel: foto's naar de trainer, geen melding).
POSTBODE = [
    car(0.946, [115.6, 468.6, 498.8, 795.1]),
    car(0.909, [363.0, 196.3, 630.5, 504.4]),
    car(0.204, [201.4, 146.1, 265.8, 369.1]),
]
assert count_vehicles(POSTBODE, ZONE, STRAAT, 0.5, 1280, 800)[0] == 2
assert count_vehicles(POSTBODE, ZONE, STRAAT, 0.05, 1280, 800)[0] == 3

print("Zones: alle controles OK")
