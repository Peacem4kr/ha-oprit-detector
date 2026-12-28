"""Zet de export van de trainer om naar een trainset en een eerlijke testset.

- Alle voertuigsoorten worden "car" (klasse 3), personen worden "people" (klasse 1),
  andere soorten vallen weg. De integratie telt alleen voertuigen, dus een persoon
  telt nooit mee; het model leert wel het verschil tussen een persoon en een auto.
- Testset = volledige dagen die het model nooit ziet tijdens het trainen.

Gebruik:  uv run python prepare.py data/dataset.zip 20261219
"""
import shutil
import sys
import zipfile
from pathlib import Path

VEHICLES = {3, 4, 5, 8, 9}  # car, van, truck, bus, motor
CAR = 3
PERSONS = {0, 1}  # pedestrian, people
PEOPLE = 1
NAMES = ["pedestrian", "people", "bicycle", "car", "van", "truck",
         "tricycle", "awning-tricycle", "bus", "motor"]

zip_path = Path(sys.argv[1])
test_days = set(sys.argv[2:]) or {"20261219"}
out = Path(__file__).parent / "data" / "oprit"
if out.exists():
    shutil.rmtree(out)

seen = set()
counts = {"train": 0, "test": 0, "people": 0}
with zipfile.ZipFile(zip_path) as zf:
    for name in zf.namelist():
        if not name.startswith("dataset/images/") or not name.lower().endswith((".jpg", ".jpeg", ".png")):
            continue
        img = Path(name).name
        if img in seen:
            continue
        seen.add(img)
        label_name = name.replace("/images/", "/labels/").rsplit(".", 1)[0] + ".txt"
        lines = []
        if label_name in zf.namelist():
            for line in zf.read(label_name).decode().splitlines():
                bits = line.split()
                if len(bits) != 5:
                    continue
                cls = int(float(bits[0]))
                if cls in VEHICLES:
                    lines.append(" ".join([str(CAR), *bits[1:]]))
                elif cls in PERSONS:
                    lines.append(" ".join([str(PEOPLE), *bits[1:]]))
                    counts["people"] += 1
        day = img[6:14] if img.startswith("frame_") else ""
        split = "test" if day in test_days else "train"
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        (out / "labels" / split).mkdir(parents=True, exist_ok=True)
        (out / "images" / split / img).write_bytes(zf.read(name))
        (out / "labels" / split / (Path(img).stem + ".txt")).write_text("\n".join(lines) + "\n" if lines else "")
        counts[split] += 1

names = "\n".join(f"  {i}: {n}" for i, n in enumerate(NAMES))
(out / "data.yaml").write_text(
    f"path: {out.as_posix()}\ntrain: images/train\nval: images/test\nnames:\n{names}\n"
)
print(f"Train: {counts['train']} foto's, test: {counts['test']} foto's (dagen {sorted(test_days)})")
print(f"Kaders met een persoon: {counts['people']}")
