#!/usr/bin/env python3
"""Oprit-detector: HTTP-dienst die voertuigen in een foto zoekt met YOLO11s (VisDrone, ONNX).

Daarnaast bevat deze dienst een kleine trainer-webapp:
- foto's nemen uit een Home Assistant-camera (automatisch of met de knop);
- kaders tekenen en labels opslaan in YOLO-formaat;
- een gelabelde dataset als zip downloaden;
- een getraind ONNX-model terug uploaden.

Gebruik:
    python oprit_detector.py                 # luistert op poort 8099

Detector-API:
    curl --data-binary @foto.jpg "http://127.0.0.1:8099/detect?min_score=0.25"

Trainer:
    http://<home-assistant>:8099/trainer/
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import shutil
import threading
import time
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from urllib.request import Request as UrlRequest, urlopen

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BUNDLED_MODEL = os.path.join(BASE_DIR, "yolo11s_visdrone.onnx")
MODEL_PATH = os.environ.get("OPRIT_MODEL", BUNDLED_MODEL)
LABELS_PATH = os.environ.get(
    "OPRIT_LABELS",
    os.path.join(BASE_DIR, "labels.txt"),
)
HOST = os.environ.get("OPRIT_HOST", "0.0.0.0")
PORT = int(os.environ.get("OPRIT_PORT", "8099"))
IMGSZ = 640
MIN_CONF = 0.05  # lage drempel; de component filtert verder zelf
NMS_IOU = 0.45
PRELABEL_MIN_SCORE = 0.25  # voorstel-kaders in de trainer
PRELABEL_OVERLAP_DUBBEL = 0.7  # zelfde als de integratie
PAD = 114

with open(LABELS_PATH, encoding="utf-8") as _f:
    LABELS = [line.strip() for line in _f if line.strip()]
assert LABELS, "labels.txt is leeg"
VEHICLE_LABELS = {"car", "van", "truck", "bus", "motor", "motorcycle"}
PERSON_LABELS = {"people", "pedestrian"}

# ---------- trainer-opslag ----------
TRAIN_DIR = Path(
    os.environ.get("OPRIT_TRAIN_DIR")
    or ("/data/trainer" if os.path.isdir("/data") else os.path.join(BASE_DIR, "trainer_data"))
)
IMAGES_DIR = TRAIN_DIR / "images"
LABELS_DIR = TRAIN_DIR / "labels"
AUTO_LABELS_DIR = TRAIN_DIR / "auto_labels"
MODEL_DIR = TRAIN_DIR / "model"
SETTINGS_FILE = TRAIN_DIR / "settings.json"
CUSTOM_MODEL = MODEL_DIR / "custom.onnx"
TRAINER_UI = os.path.join(BASE_DIR, "trainer", "index.html")
SAMPLES_DIR = Path(BASE_DIR) / "trainer" / "samples"
SAMPLES_MARKER = TRAIN_DIR / ".samples_imported"

DEFAULT_SETTINGS = {
    "camera_entity": "camera.axis_m3204_00408cc5287b",
    "auto_enabled": False,
    "auto_interval": 60,
    "diff_threshold": 6.0,
    "prelabel": True,
}

_state_lock = threading.Lock()
_auto_stop = threading.Event()
_auto_thread: threading.Thread | None = None
_last_auto_capture = 0.0
_last_auto_skip = 0.0
_last_auto_error: str | None = None
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(jpg|jpeg|png)$")


def _ensure_dirs() -> None:
    for d in (TRAIN_DIR, IMAGES_DIR, LABELS_DIR, AUTO_LABELS_DIR, MODEL_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _load_settings() -> dict:
    _ensure_dirs()
    data = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            data.update({k: raw[k] for k in DEFAULT_SETTINGS if k in raw})
    except (OSError, ValueError):
        pass
    return data


def _save_settings(data: dict) -> dict:
    out = _load_settings()
    for key in DEFAULT_SETTINGS:
        if key in data:
            out[key] = data[key]
    out["camera_entity"] = str(out.get("camera_entity") or "").strip()
    out["auto_enabled"] = bool(out.get("auto_enabled"))
    try:
        out["auto_interval"] = max(10, min(3600, int(float(out.get("auto_interval", 60)))))
    except (TypeError, ValueError):
        out["auto_interval"] = 60
    try:
        out["diff_threshold"] = max(0.0, min(100.0, float(out.get("diff_threshold", 6.0))))
    except (TypeError, ValueError):
        out["diff_threshold"] = 6.0
    out["prelabel"] = bool(out.get("prelabel", True))
    _ensure_dirs()
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out


# ---------- model ----------
_session_lock = threading.Lock()


def _make_session(path: str) -> ort.InferenceSession:
    return ort.InferenceSession(path, providers=["CPUExecutionProvider"])


def _active_model_path() -> str:
    if os.environ.get("OPRIT_MODEL"):
        return os.environ["OPRIT_MODEL"]
    if CUSTOM_MODEL.exists():
        return str(CUSTOM_MODEL)
    return BUNDLED_MODEL


_session = _make_session(_active_model_path())
_input_name = _session.get_inputs()[0].name


def _use_model(path: str) -> None:
    """Laad een nieuw model en gebruik het meteen voor /detect."""
    global _session, _input_name
    new_session = _make_session(path)
    inputs = new_session.get_inputs()
    outputs = new_session.get_outputs()
    if len(inputs) != 1 or len(outputs) < 1:
        raise ValueError("ONNX-model heeft een onverwachte in- of uitvoer")
    shape = inputs[0].shape
    if len(shape) == 4 and isinstance(shape[1], int) and shape[1] != 3:
        raise ValueError("ONNX-model verwacht geen 3-kanaals afbeelding")
    with _session_lock:
        _session = new_session
        _input_name = inputs[0].name


# ---------- beeldbewerking ----------
def _preprocess(data: bytes):
    """Gebruik het camerabeeld ongewijzigd: alleen schalen en letterboxen."""
    img = Image.open(io.BytesIO(data)).convert("RGB")
    w, h = img.size
    scale = min(IMGSZ / w, IMGSZ / h)
    nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    resized = img.resize((nw, nh), Image.Resampling.BILINEAR)
    canvas = np.full((IMGSZ, IMGSZ, 3), PAD, dtype=np.uint8)
    dx, dy = (IMGSZ - nw) // 2, (IMGSZ - nh) // 2
    canvas[dy : dy + nh, dx : dx + nw] = np.asarray(resized)
    x = canvas.transpose(2, 0, 1)[None].astype(np.float32) / 255.0
    return np.ascontiguousarray(x), w, h, scale, dx, dy


def _iou(a, b) -> float:
    x1 = max(a[0], b[0]); y1 = max(a[1], b[1])
    x2 = min(a[2], b[2]); y2 = min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area = lambda r: max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])
    union = area(a) + area(b) - inter
    return inter / union if union > 0 else 0.0


def detect(data: bytes, min_score: float = MIN_CONF) -> dict:
    t0 = time.time()
    x, w, h, scale, dx, dy = _preprocess(data)
    with _session_lock:
        session = _session
        input_name = _input_name
    out = session.run(None, {input_name: x})[0]  # (1, 4 + aantal klassen, 8400)
    out = np.squeeze(out, 0).T  # (8400, 4 + aantal klassen)
    xywh = out[:, :4]
    scores = out[:, 4:]
    cls = scores.argmax(1)
    conf = scores[np.arange(len(out)), cls]

    idx = np.where(conf >= min_score)[0]
    order = idx[np.argsort(-conf[idx])]
    cand = []
    for i in order:
        cx, cy, bw, bh = [float(v) for v in xywh[i]]
        box = [
            (cx - bw / 2 - dx) / scale,
            (cy - bh / 2 - dy) / scale,
            (cx + bw / 2 - dx) / scale,
            (cy + bh / 2 - dy) / scale,
        ]
        cand.append((float(conf[i]), int(cls[i]), box))

    kept: list[tuple[float, int, list[float]]] = []
    for c, k, box in cand:
        if all(_iou(box, other[2]) < NMS_IOU for other in kept):
            kept.append((c, k, box))

    detections = [
        {
            "label": LABELS[k] if k < len(LABELS) else str(k),
            "score": round(c, 3),
            "box": [round(v, 1) for v in box],
        }
        for c, k, box in kept[:50]
    ]
    return {
        "width": w,
        "height": h,
        "ms": int((time.time() - t0) * 1000),
        "detections": detections,
    }


# ---------- trainer: foto's en labels ----------
def _image_path(name: str) -> Path:
    return IMAGES_DIR / name


def _label_path(name: str) -> Path:
    return LABELS_DIR / (Path(name).stem + ".txt")


def _auto_label_path(name: str) -> Path:
    return AUTO_LABELS_DIR / (Path(name).stem + ".txt")


def _valid_name(name: str) -> bool:
    return bool(_NAME_RE.match(name or ""))


def _read_boxes(path: Path) -> list[list[float]]:
    boxes: list[list[float]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return boxes
    for line in text.splitlines():
        bits = line.split()
        if len(bits) != 5:
            continue
        try:
            cls = int(float(bits[0]))
            vals = [float(v) for v in bits[1:]]
            if all(math.isfinite(v) for v in vals):
                boxes.append([cls, *vals])
        except ValueError:
            continue
    return boxes


def _write_boxes(path: Path, boxes: list[list[float]]) -> None:
    lines = []
    for box in boxes:
        try:
            cls = int(box[0])
            cx, cy, w, h = [float(v) for v in box[1:5]]
        except (IndexError, TypeError, ValueError):
            continue
        if cls < 0 or cls >= len(LABELS):
            continue
        cx = max(0.0, min(1.0, cx))
        cy = max(0.0, min(1.0, cy))
        w = max(0.0, min(1.0, w))
        h = max(0.0, min(1.0, h))
        if w <= 0 or h <= 0:
            continue
        lines.append(f"{cls} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def _overlap_kleinste(a, b) -> float:
    """Deel van het kleinste kader dat in het andere ligt."""
    iw = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    ih = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    m = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return iw * ih / m if m > 0 else 0.0


def _prelabel_boxes(data: bytes) -> list[list[float]]:
    """Voorstel-kaders van het huidige model (voertuigen en personen).

    Alleen kaders vanaf PRELABEL_MIN_SCORE, en van kaders die grotendeels
    over elkaar liggen blijft enkel het zekerste (zelfde regel als de integratie).
    """
    try:
        result = detect(data, PRELABEL_MIN_SCORE)
    except Exception:
        return []
    w = float(result.get("width") or 1)
    h = float(result.get("height") or 1)
    out: list[list[float]] = []
    kept: dict[str, list[list[float]]] = {"voertuig": [], "persoon": []}
    dets = sorted(result.get("detections") or [], key=lambda d: -float(d.get("score", 0)))
    for det in dets:
        label = str(det.get("label", ""))
        if label not in LABELS:
            continue
        if label in VEHICLE_LABELS:
            groep = "voertuig"
        elif label in PERSON_LABELS:
            groep = "persoon"
        else:
            continue
        try:
            x1, y1, x2, y2 = [float(v) for v in det["box"]]
        except (KeyError, TypeError, ValueError):
            continue
        x1, x2 = sorted((max(0.0, min(w, x1)), max(0.0, min(w, x2))))
        y1, y2 = sorted((max(0.0, min(h, y1)), max(0.0, min(h, y2))))
        bw, bh = x2 - x1, y2 - y1
        if bw < 4 or bh < 4:
            continue
        # Dubbele kaders alleen binnen dezelfde groep: een persoon naast een auto blijft.
        if any(_overlap_kleinste([x1, y1, x2, y2], k) >= PRELABEL_OVERLAP_DUBBEL for k in kept[groep]):
            continue
        kept[groep].append([x1, y1, x2, y2])
        out.append([LABELS.index(label), (x1 + x2) / 2 / w, (y1 + y2) / 2 / h, bw / w, bh / h])
    return out


def _image_mean_diff(a: bytes, b: bytes) -> float:
    try:
        ia = Image.open(io.BytesIO(a)).convert("L").resize((64, 64))
        ib = Image.open(io.BytesIO(b)).convert("L").resize((64, 64))
        return float(np.mean(np.abs(np.asarray(ia, dtype=np.float32) - np.asarray(ib, dtype=np.float32))))
    except Exception:
        return 255.0


def _latest_image() -> Path | None:
    files = sorted(
        (p for p in IMAGES_DIR.iterdir() if p.is_file() and _valid_name(p.name)),
        key=lambda p: p.stat().st_mtime,
    )
    return files[-1] if files else None


def _capture_from_ha(camera_entity: str) -> bytes:
    token = os.environ.get("SUPERVISOR_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "Geen SUPERVISOR_TOKEN. Zet homeassistant_api: true in config.yaml van de add-on."
        )
    entity = quote(camera_entity, safe="")
    url = f"http://supervisor/core/api/camera_proxy/{entity}"
    req = UrlRequest(url, headers={"Authorization": f"Bearer {token}"})
    with urlopen(req, timeout=20) as resp:
        data = resp.read()
    if not data:
        raise RuntimeError("Camera gaf een lege foto terug")
    return data


def _capture(auto: bool = False) -> dict:
    global _last_auto_capture, _last_auto_skip, _last_auto_error
    settings = _load_settings()
    entity = settings.get("camera_entity") or DEFAULT_SETTINGS["camera_entity"]
    data = _capture_from_ha(entity)
    if auto:
        previous = _latest_image()
        if previous is not None:
            try:
                old_bytes = previous.read_bytes()
            except OSError:
                old_bytes = b""
            if old_bytes:
                diff = _image_mean_diff(data, old_bytes)
                if diff < float(settings.get("diff_threshold", 6.0)):
                    _last_auto_skip = time.time()
                    return {"ok": True, "skipped": True, "diff": round(diff, 2)}
    now = datetime.now(timezone.utc)
    name = now.strftime("frame_%Y%m%d_%H%M%S_%f") + ".jpg"
    _ensure_dirs()
    (IMAGES_DIR / name).write_bytes(data)
    prelabel_n = 0
    if settings.get("prelabel", True):
        boxes = _prelabel_boxes(data)
        prelabel_n = len(boxes)
        if boxes:
            _write_boxes(_auto_label_path(name), boxes)
    if auto:
        _last_auto_capture = time.time()
    _last_auto_error = None
    return {"ok": True, "name": name, "prelabel": prelabel_n, "skipped": False}


_STAMP_RE = re.compile(r"^\d{8}_\d{6}_\d{6}$")
_TAG_RE = re.compile(r"^[a-z]{1,20}$")


def _upload(data: bytes, stamp: str = "", tag: str = "") -> dict:
    """Bewaar een foto die de integratie stuurt (bv. de scans rond een melding)."""
    if len(data) < 1024 or not data.startswith(b"\xff\xd8"):
        raise ValueError("geen JPEG-foto ontvangen")
    if not _STAMP_RE.match(stamp or ""):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    suffix = f"_{tag}" if _TAG_RE.match(tag or "") else ""
    name = f"frame_{stamp}{suffix}.jpg"
    _ensure_dirs()
    if _image_path(name).exists():
        return {"ok": True, "name": name, "bestond": True}
    _image_path(name).write_bytes(data)
    prelabel_n = 0
    if _load_settings().get("prelabel", True):
        boxes = _prelabel_boxes(data)
        prelabel_n = len(boxes)
        if boxes:
            _write_boxes(_auto_label_path(name), boxes)
    return {"ok": True, "name": name, "prelabel": prelabel_n}


def _list_images() -> list[dict]:
    _ensure_dirs()
    items = []
    for p in sorted(IMAGES_DIR.iterdir(), key=lambda q: q.stat().st_mtime, reverse=True):
        if not p.is_file() or not _valid_name(p.name):
            continue
        if p.name.startswith("."):
            continue
        label_file = _label_path(p.name)
        auto_file = _auto_label_path(p.name)
        boxes = _read_boxes(label_file) if label_file.exists() else []
        auto_boxes = _read_boxes(auto_file) if auto_file.exists() else []
        try:
            stat = p.stat()
        except OSError:
            continue
        items.append(
            {
                "name": p.name,
                "url": "/trainer/api/image/" + quote(p.name),
                "size": stat.st_size,
                "mtime": stat.st_mtime,
                "has_label": label_file.exists(),
                "label_count": len(boxes),
                "has_auto": auto_file.exists() and len(auto_boxes) > 0,
                "auto_count": len(auto_boxes),
                # Kaders voor de thumbnail: het label, anders het voorstel.
                "boxes": [
                    [int(b[0])] + [round(float(v), 4) for v in b[1:5]]
                    for b in (boxes if label_file.exists() else auto_boxes)
                ],
            }
        )
    return items


def _delete_image(name: str) -> bool:
    if not _valid_name(name):
        return False
    removed = False
    for p in (_image_path(name), _label_path(name), _auto_label_path(name)):
        try:
            p.unlink()
            removed = True
        except FileNotFoundError:
            pass
    return removed


def _split_name(name: str) -> bool:
    """Bepaal of een bestand in de validatieset gaat (ongeveer 20%)."""
    return (sum(name.encode("utf-8")) % 5) == 0


def _build_dataset_zip() -> bytes:
    images = [p for p in sorted(IMAGES_DIR.iterdir()) if p.is_file() and _valid_name(p.name)]
    labeled = [p for p in images if _label_path(p.name).exists()]
    if not labeled:
        raise ValueError("Er zijn nog geen gelabelde foto's. Sla eerst minstens één label op.")
    train = [p for p in labeled if not _split_name(p.name)]
    val = [p for p in labeled if _split_name(p.name)]
    if not train:
        train = [labeled[0]]
    if not val:
        val = [labeled[-1]] if len(labeled) > 1 else train[:]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for split, files in (("train", train), ("val", val)):
            for p in files:
                img_name = f"dataset/images/{split}/{p.name}"
                lbl_name = f"dataset/labels/{split}/{Path(p.name).stem}.txt"
                zf.write(p, img_name)
                label_file = _label_path(p.name)
                if label_file.exists():
                    zf.write(label_file, lbl_name)
                else:
                    zf.writestr(lbl_name, "")
        names_lines = "\n".join(f"  {i}: {label}" for i, label in enumerate(LABELS))
        data_yaml = (
            "path: .\n"
            "train: images/train\n"
            "val: images/val\n"
            f"nc: {len(LABELS)}\n"
            "names:\n"
            f"{names_lines}\n"
        )
        zf.writestr("dataset/data.yaml", data_yaml)
        zf.writestr("dataset/train_yolo.py", _TRAIN_SCRIPT)
        zf.writestr("dataset/LEESMIJ.txt", _README_TXT)
    return buf.getvalue()


_TRAIN_SCRIPT = '''#!/usr/bin/env python3
"""Train een YOLO11s-model op de geëxporteerde oprit-dataset.

Gebruik op een pc met GPU (of Google Colab):
    pip install ultralytics
    python train_yolo.py yolo11s-visdrone.pt

Daarna staat er een bestand best.pt en een bestand best.onnx in de runs-map.
Upload die ONNX in de trainer van de Oprit add-on.
"""
import sys
from pathlib import Path
from ultralytics import YOLO

weights = sys.argv[1] if len(sys.argv) > 1 else "yolo11s.pt"
model = YOLO(weights)
model.train(
    data=str(Path(__file__).with_name("data.yaml")),
    imgsz=640,
    epochs=100,
    batch=8,
    patience=20,
    project="runs",
    name="oprit",
)
best = Path("runs/oprit/weights/best.pt")
model = YOLO(str(best))
model.export(format="onnx", imgsz=640, opset=12, simplify=True)
print("Klaar: upload runs/oprit/weights/best.onnx in de trainer.")
'''

_README_TXT = '''Oprit-trainer dataset
======================

In deze zip staan alle foto's waarvoor je een label hebt opgeslagen, inclusief
foto's met een leeg label (geen auto's) als negatieve voorbeelden.

Trainen op een pc of in Google Colab (niet op de Home Assistant-server):

1. Pak de zip uit.
2. Installeer Python 3.10+ en daarna:
       pip install ultralytics
3. Download eventueel een VisDrone YOLO11s-gewicht (.pt) en start:
       python train_yolo.py yolo11s.pt
   Of gebruik een VisDrone-gewicht, bijvoorbeeld:
       python train_yolo.py yolo11s-visdrone.pt
4. Na het trainen exporteert het script automatisch een ONNX-model:
       runs/oprit/weights/best.onnx
5. Upload die ONNX in de trainer van de add-on onder "Model uploaden".
   De detector gebruikt het nieuwe model daarna meteen voor /detect.
'''


def _start_auto_worker() -> None:
    global _auto_thread
    if _auto_thread and _auto_thread.is_alive():
        return

    def loop() -> None:
        global _last_auto_capture, _last_auto_error
        while not _auto_stop.wait(1.0):
            settings = _load_settings()
            if not settings.get("auto_enabled"):
                continue
            interval = float(settings.get("auto_interval", 60))
            now = time.time()
            if now - _last_auto_capture < interval:
                continue
            try:
                _capture(auto=True)
            except Exception as exc:  # noqa: BLE001
                _last_auto_error = str(exc)
            # Ook bij een fout of een overgeslagen frame niet elke seconde proberen.
            _last_auto_capture = now

    _auto_thread = threading.Thread(target=loop, name="oprit-auto-capture", daemon=True)
    _auto_thread.start()


def _import_samples_once() -> None:
    """Zet de meegeleverde voorbeeldfoto's eenmalig in de gewone fotolijst."""
    if SAMPLES_MARKER.exists() or not SAMPLES_DIR.is_dir():
        return
    _ensure_dirs()
    prelabel = bool(_load_settings().get("prelabel", True))
    for p in sorted(SAMPLES_DIR.iterdir()):
        if not p.is_file() or not _valid_name(p.name):
            continue
        target = IMAGES_DIR / p.name
        if target.exists():
            continue
        data = p.read_bytes()
        target.write_bytes(data)
        if prelabel:
            boxes = _prelabel_boxes(data)
            if boxes:
                _write_boxes(_auto_label_path(p.name), boxes)
    SAMPLES_MARKER.write_text("ok\n", encoding="utf-8")


def _trainer_state() -> dict:
    settings = _load_settings()
    images = _list_images()
    return {
        "settings": settings,
        "images": images,
        "labeled": sum(1 for i in images if i["has_label"]),
        "total": len(images),
        "auto_running": bool(_auto_thread and _auto_thread.is_alive()),
        "last_auto_error": _last_auto_error,
        "model": os.path.basename(_active_model_path()),
        "custom_model": CUSTOM_MODEL.exists(),
        "classes": LABELS,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "OpritDetector/0.3"

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _bytes(self, code: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        return self.rfile.read(length) if length > 0 else b""

    def _read_json(self) -> dict:
        raw = self._read_body()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ValueError("Ongeldige JSON")
        if not isinstance(data, dict):
            raise ValueError("JSON moet een object zijn")
        return data

    def _serve_trainer_file(self, rel: str) -> None:
        base = os.path.join(BASE_DIR, "trainer")
        target = os.path.abspath(os.path.join(base, rel))
        if not target.startswith(os.path.abspath(base) + os.sep) or not os.path.isfile(target):
            self._json(404, {"error": "bestand niet gevonden"})
            return
        ctype = "application/octet-stream"
        if target.endswith(".html"):
            ctype = "text/html; charset=utf-8"
        elif target.endswith(".js"):
            ctype = "application/javascript; charset=utf-8"
        elif target.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        self._bytes(200, open(target, "rb").read(), ctype)

    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        path = url.path
        try:
            if path == "/health":
                self._json(200, {"ok": True, "model": os.path.basename(_active_model_path()), "imgsz": IMGSZ})
                return
            if path in ("/trainer", "/trainer/"):
                if not os.path.isfile(TRAINER_UI):
                    self._json(500, {"error": "trainer-interface ontbreekt"})
                    return
                self._serve_trainer_file("index.html")
                return
            if path == "/trainer/static/app.js":
                self._serve_trainer_file("app.js")
                return
            if path == "/trainer/static/style.css":
                self._serve_trainer_file("style.css")
                return
            if path == "/trainer/api/state":
                self._json(200, _trainer_state())
                return
            if path == "/trainer/api/images":
                self._json(200, {"images": _list_images()})
                return
            if path.startswith("/trainer/api/image/"):
                name = unquote(urlparse(self.path).path[len("/trainer/api/image/"):])
                name = os.path.basename(name)
                if not _valid_name(name) or not _image_path(name).is_file():
                    self._json(404, {"error": "foto niet gevonden"})
                    return
                self._bytes(200, _image_path(name).read_bytes(), "image/jpeg")
                return
            if path.startswith("/trainer/api/labels/"):
                name = os.path.basename(unquote(path[len("/trainer/api/labels/"):]))
                if not _valid_name(name):
                    self._json(400, {"error": "ongeldige naam"})
                    return
                final = _label_path(name)
                auto = _auto_label_path(name)
                boxes = _read_boxes(final) if final.exists() else _read_boxes(auto)
                self._json(
                    200,
                    {
                        "name": name,
                        "boxes": boxes,
                        "saved": final.exists(),
                        "auto": (not final.exists()) and auto.exists(),
                    },
                )
                return
            if path == "/trainer/api/export":
                try:
                    blob = _build_dataset_zip()
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                    return
                self._bytes(
                    200,
                    blob,
                    "application/zip",
                    {"Content-Disposition": 'attachment; filename="oprit-dataset.zip"'},
                )
                return
            if path == "/":
                self._json(
                    200,
                    {
                        "name": "Oprit detector",
                        "endpoints": ["/health", "/detect (POST)", "/trainer/"],
                    },
                )
                return
            self._json(404, {"error": "niet gevonden"})
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        path = url.path
        try:
            if path == "/detect":
                try:
                    min_score = float(parse_qs(url.query).get("min_score", [MIN_CONF])[0])
                except ValueError:
                    min_score = MIN_CONF
                data = self._read_body()
                if not data:
                    self._json(400, {"error": "geen beeld ontvangen"})
                    return
                try:
                    self._json(200, detect(data, min_score))
                except Exception as exc:  # noqa: BLE001
                    self._json(400, {"error": str(exc)})
                return
            if path == "/trainer/api/settings":
                try:
                    data = self._read_json()
                    out = _save_settings(data)
                    self._json(200, {"ok": True, "settings": out})
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                return
            if path == "/trainer/api/capture":
                try:
                    self._read_json()
                    result = _capture(auto=False)
                    self._json(200, result)
                except Exception as exc:  # noqa: BLE001
                    self._json(400, {"error": str(exc)})
                return
            if path == "/trainer/api/upload":
                query = parse_qs(url.query)
                try:
                    result = _upload(
                        self._read_body(),
                        query.get("tijd", [""])[0],
                        query.get("soort", [""])[0],
                    )
                    self._json(200, result)
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                return
            if path.startswith("/trainer/api/labels/"):
                name = os.path.basename(unquote(path[len("/trainer/api/labels/"):]))
                if not _valid_name(name) or not _image_path(name).is_file():
                    self._json(400, {"error": "foto niet gevonden"})
                    return
                try:
                    data = self._read_json()
                    boxes = data.get("boxes") or []
                    if not isinstance(boxes, list):
                        raise ValueError("boxes moet een lijst zijn")
                    clean: list[list[float]] = []
                    for box in boxes:
                        if not isinstance(box, (list, tuple)) or len(box) < 5:
                            continue
                        cls = int(box[0])
                        cx, cy, w, h = [float(v) for v in box[1:5]]
                        if not all(math.isfinite(v) for v in (cx, cy, w, h)):
                            continue
                        if cls < 0 or cls >= len(LABELS):
                            continue
                        clean.append([cls, cx, cy, w, h])
                    _write_boxes(_label_path(name), clean)
                    self._json(200, {"ok": True, "count": len(clean)})
                except (ValueError, TypeError) as exc:
                    self._json(400, {"error": str(exc)})
                return
            if path.startswith("/trainer/api/delete/"):
                name = os.path.basename(unquote(path[len("/trainer/api/delete/"):]))
                if not _valid_name(name):
                    self._json(400, {"error": "ongeldige naam"})
                    return
                self._json(200, {"ok": _delete_image(name)})
                return
            if path == "/trainer/api/model":
                data = self._read_body()
                if not data or len(data) < 1024:
                    self._json(400, {"error": "geen ONNX-bestand ontvangen"})
                    return
                _ensure_dirs()
                tmp = MODEL_DIR / "upload_tmp.onnx"
                tmp.write_bytes(data)
                try:
                    _use_model(str(tmp))
                except Exception as exc:  # noqa: BLE001
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                    self._json(400, {"error": f"Model ongeldig: {exc}"})
                    return
                shutil.move(str(tmp), str(CUSTOM_MODEL))
                _use_model(str(CUSTOM_MODEL))
                self._json(200, {"ok": True, "model": "custom.onnx"})
                return
            self._json(404, {"error": "niet gevonden"})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"error": str(exc)})

    def log_message(self, fmt: str, *args) -> None:
        print("[%s] %s" % (time.strftime("%H:%M:%S"), fmt % args), flush=True)


def main() -> None:
    _ensure_dirs()
    _load_settings()
    _import_samples_once()
    _start_auto_worker()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Oprit detector luistert op http://{HOST}:{PORT} (model {os.path.basename(_active_model_path())})", flush=True)
    print(f"Trainer: http://{HOST}:{PORT}/trainer/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        _auto_stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
