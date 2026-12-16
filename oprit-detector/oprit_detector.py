#!/usr/bin/env python3
"""Oprit-detector: kleine HTTP-dienst die voertuigen in een foto zoekt met YOLO11s (VisDrone, ONNX).

Gebruik:
    python oprit_detector.py                 # luistert op poort 8099
    curl --data-binary @foto.jpg "http://127.0.0.1:8099/detect?min_score=0.25"

Antwoord (JSON):
    {"width":1280,"height":800,"ms":42,"detections":[
        {"label":"car","score":0.95,"box":[604,167,837,361]}]}

De dozen staan in pixels van de originele foto (x1, y1, x2, y2).
De Home Assistant-component (custom_components/oprit_detect) kiest de zone,
de drempel en wat er met de telling gebeurt.
"""
from __future__ import annotations

import io
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image

MODEL_PATH = os.environ.get(
    "OPRIT_MODEL",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "yolo11s_visdrone.onnx"),
)
LABELS_PATH = os.environ.get(
    "OPRIT_LABELS",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "labels.txt"),
)
HOST = os.environ.get("OPRIT_HOST", "0.0.0.0")
PORT = int(os.environ.get("OPRIT_PORT", "8099"))
IMGSZ = 640
MIN_CONF = 0.05  # lage drempel; de component filtert verder zelf
NMS_IOU = 0.45
PAD = 114

with open(LABELS_PATH, encoding="utf-8") as _f:
    LABELS = [line.strip() for line in _f if line.strip()]
assert LABELS, "labels.txt is leeg"

_session = ort.InferenceSession(MODEL_PATH, providers=["CPUExecutionProvider"])
_input_name = _session.get_inputs()[0].name


def _enhance(img: Image.Image) -> Image.Image:
    """Maak het beeld iets donkerder (tegen felle zon) en ontruis/verscherp licht."""
    lut = np.array([((i / 255.0) ** 1.4) * 255 for i in range(256)]).astype("uint8")
    bgr = cv2.LUT(cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR), lut)
    den = cv2.bilateralFilter(bgr, 9, 50, 50)
    blur = cv2.GaussianBlur(den, (0, 0), 2)
    sharp = cv2.addWeighted(den, 1.8, blur, -0.8, 0)
    return Image.fromarray(cv2.cvtColor(sharp, cv2.COLOR_BGR2RGB))


def _preprocess(data: bytes):
    img = _enhance(Image.open(io.BytesIO(data)).convert("RGB"))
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
    out = _session.run(None, {_input_name: x})[0]  # (1, 4 + aantal klassen, 8400)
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
            "label": LABELS[k],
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


class Handler(BaseHTTPRequestHandler):
    server_version = "OpritDetector/0.1"

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._json(200, {"ok": True, "model": os.path.basename(MODEL_PATH), "imgsz": IMGSZ})
        else:
            self._json(200, {"name": "Oprit detector", "endpoints": ["/health", "/detect (POST)"]})

    def do_POST(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        if url.path != "/detect":
            self._json(404, {"error": "gebruik POST /detect"})
            return
        try:
            min_score = float(parse_qs(url.query).get("min_score", [MIN_CONF])[0])
        except ValueError:
            min_score = MIN_CONF
        length = int(self.headers.get("Content-Length", "0"))
        data = self.rfile.read(length)
        if not data:
            self._json(400, {"error": "geen beeld ontvangen"})
            return
        try:
            self._json(200, detect(data, min_score))
        except Exception as exc:  # noqa: BLE001
            self._json(400, {"error": str(exc)})

    def log_message(self, fmt: str, *args) -> None:
        print("[%s] %s" % (time.strftime("%H:%M:%S"), fmt % args), flush=True)


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Oprit detector luistert op http://{HOST}:{PORT} (model {os.path.basename(MODEL_PATH)})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
