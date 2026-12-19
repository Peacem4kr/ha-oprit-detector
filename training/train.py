"""Train een proefmodel op de grafische kaart en exporteer het als ONNX.

Gebruik:  uv run python train.py [epochs]
Resultaat: runs/oprit/weights/best.onnx
"""
import sys
from pathlib import Path

from ultralytics import YOLO


def main() -> None:
    here = Path(__file__).parent
    epochs = int(sys.argv[1]) if len(sys.argv) > 1 else 80
    model = YOLO(str(here / "yolo11s.pt"))  # algemeen model (COCO): kent auto's van opzij en schuin
    model.train(
        data=str(here / "data" / "oprit" / "data.yaml"),
        imgsz=640,
        epochs=epochs,
        batch=16,
        patience=30,
        device=0,
        workers=2,
        project=str(here / "runs"),
        name="oprit",
        exist_ok=True,
        # beeld 's nachts en achter glas: extra variatie in helderheid en kleur
        hsv_v=0.5,
        hsv_s=0.6,
        fliplr=0.5,
        mosaic=1.0,
        plots=False,
    )
    best = here / "runs" / "oprit" / "weights" / "best.pt"
    YOLO(str(best)).export(format="onnx", imgsz=640, opset=12, simplify=True)
    print("Klaar:", best.with_suffix(".onnx"))


if __name__ == "__main__":  # nodig op Windows
    main()
