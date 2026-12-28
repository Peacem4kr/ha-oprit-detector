"""Logboek van meldingen, om valse meldingen te kunnen tellen.

Elke melding ("melding") en elke stijging die bij de tweede scan niet
bevestigd werd ("tegengehouden") krijgt een regel in logboek.csv en een foto.
Deze code gebruikt geen Home Assistant, zodat ze los te testen is.
"""
from __future__ import annotations

import csv
from datetime import datetime
import io
import json
from pathlib import Path
import threading

MELDING = "melding"
TEGENGEHOUDEN = "tegengehouden"
# Alleen voor de trainer, niet in het logboek.
TWIJFEL = "twijfel"
SOORTEN = (MELDING, TEGENGEHOUDEN)
KOLOMMEN = ["tijd", "soort", "van", "naar", "bron", "scores", "foto", "voertuigen"]


def teken_kaders(image: bytes, found: list[dict]) -> bytes:
    """Zet een kader rond elke getelde auto. Lukt dat niet: de foto zoals ze was."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return image
    try:
        img = Image.open(io.BytesIO(image)).convert("RGB")
        draw = ImageDraw.Draw(img)
        dikte = max(2, img.width // 400)
        for d in found:
            box = d.get("box") or []
            if len(box) != 4:
                continue
            x1, y1, x2, y2 = (float(v) for v in box)
            draw.rectangle([x1, y1, x2, y2], outline=(255, 40, 40), width=dikte)
            draw.text((x1 + 4, max(0, y1 - 14)), f"{d.get('score', 0):.2f}", fill=(255, 40, 40))
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=85)
        return out.getvalue()
    except Exception:  # noqa: BLE001
        return image


class Logboek:
    """Schrijft regels en foto's weg en houdt de tellers bij."""

    def __init__(self, map_pad: str | Path) -> None:
        self.map = Path(map_pad)
        self.csv = self.map / "logboek.csv"
        self.fotos = self.map / "fotos"
        self.totaal = {s: 0 for s in SOORTEN}
        self.per_dag: dict[str, dict[str, int]] = {}
        self.laatste: dict[str, dict | None] = {s: None for s in SOORTEN}
        self._slot = threading.Lock()

    # ---------- tellers ----------
    def vandaag(self, soort: str, dag: str) -> int:
        return self.per_dag.get(dag, {}).get(soort, 0)

    def _tel(self, rij: dict) -> None:
        soort = rij.get("soort")
        if soort not in SOORTEN:
            return
        dag = str(rij.get("tijd", ""))[:10]
        self.totaal[soort] += 1
        self.per_dag.setdefault(dag, {s: 0 for s in SOORTEN})[soort] += 1
        self.laatste[soort] = rij

    def laad(self) -> None:
        """Lees een bestaand logboek in, zodat de tellers een herstart overleven."""
        with self._slot:
            self.totaal = {s: 0 for s in SOORTEN}
            self.per_dag = {}
            self.laatste = {s: None for s in SOORTEN}
            if not self.csv.exists():
                return
            with self.csv.open(newline="", encoding="utf-8") as f:
                for rij in csv.DictReader(f, delimiter=";"):
                    self._tel(rij)

    # ---------- schrijven ----------
    def schrijf(
        self,
        soort: str,
        tijd: datetime,
        van: int | None,
        naar: int,
        bron: str,
        found: list[dict],
        image: bytes | None,
    ) -> dict:
        with self._slot:
            self.fotos.mkdir(parents=True, exist_ok=True)
            naam = ""
            if image:
                naam = f"{tijd:%Y%m%d_%H%M%S}_{soort}.jpg"
                (self.fotos / naam).write_bytes(teken_kaders(image, found))
            rij = {
                "tijd": tijd.isoformat(timespec="seconds"),
                "soort": soort,
                "van": "" if van is None else van,
                "naar": naar,
                "bron": bron,
                "scores": " ".join(f"{d.get('score', 0):.2f}" for d in found),
                "foto": naam,
                "voertuigen": json.dumps(
                    [{"score": d.get("score"), "box": d.get("box")} for d in found]
                ),
            }
            nieuw = not self.csv.exists()
            with self.csv.open("a", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=KOLOMMEN, delimiter=";")
                if nieuw:
                    w.writeheader()
                w.writerow(rij)
            self._tel(rij)
            return rij

    def bewaar_trainingsfoto(self, naam: str, image: bytes) -> None:
        """Reserve als de trainer niet bereikbaar is: map training/ in het logboek."""
        map_ = self.map / "training"
        map_.mkdir(parents=True, exist_ok=True)
        (map_ / naam).write_bytes(image)
