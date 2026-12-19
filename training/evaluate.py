"""Vergelijk modellen op de testfoto's, zoals de integratie zou tellen.

Gebruikt dezelfde herkenningscode als de add-on (oprit_detector.py)
en dezelfde zones en telregels als de integratie (zones.py).

Gebruik:  uv run python evaluate.py oud.onnx nieuw.onnx [...]
"""
import os
import sys
import tempfile
from pathlib import Path

here = Path(__file__).parent
root = here.parent
os.environ["OPRIT_TRAIN_DIR"] = tempfile.mkdtemp()
os.environ["OPRIT_MODEL"] = str(root / "oprit-detector" / "yolo11s_visdrone.onnx")
sys.path.insert(0, str(root / "oprit-detector"))
sys.path.insert(0, str(root / "custom_components" / "oprit_detect"))

import oprit_detector as det  # noqa: E402
from zones import count_vehicles, parse_zone, point_in_poly  # noqa: E402

# Zones zoals nu ingesteld in HA test (sensor.oprit_aantal_auto_s)
ZONE = parse_zone("0,285 250,255 500,225 700,205 980,200 1050,800 0,800")
STRAAT = parse_zone("0,175 0,0 245,0 427,0 623,0 980,0 1280,0 1280,235 980,200 700,205 500,225 250,255 0,285")
THRESHOLDS = [0.05, 0.15, 0.25, 0.4]

test_dir = here / "data" / "oprit"
images = sorted((test_dir / "images" / "test").glob("*.jpg"))


def true_count(img_path: Path, w: int, h: int) -> int:
    lbl = test_dir / "labels" / "test" / (img_path.stem + ".txt")
    n = 0
    for line in lbl.read_text().splitlines():
        _, cx, cy, _, _ = (float(v) for v in line.split())
        x, y = cx * 1280, cy * 800  # zones staan in 1280x800
        if point_in_poly(x, y, ZONE) and not point_in_poly(x, y, STRAAT):
            n += 1
    return n


for model_path in sys.argv[1:]:
    det._use_model(model_path)
    results = {t: [0, 0, 0] for t in THRESHOLDS}  # juist, te weinig, te veel
    for img in images:
        data = img.read_bytes()
        out = det.detect(data, 0.05)
        truth = true_count(img, out["width"], out["height"])
        for t in THRESHOLDS:
            n, _ = count_vehicles(out["detections"], ZONE, STRAAT, t, out["width"], out["height"])
            results[t][0 if n == truth else 1 if n < truth else 2] += 1
    print(f"\n{Path(model_path).name}  ({len(images)} testfoto's)")
    for t, (ok, low, high) in results.items():
        print(f"  drempel {t:.2f}: juist {ok:3d} ({100*ok/len(images):3.0f}%)  te weinig {low:3d}  te veel {high:3d}")
