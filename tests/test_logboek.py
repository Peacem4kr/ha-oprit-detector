"""Test van het logboek, met een nagebootste Home Assistant.

Starten: python tests/test_logboek.py
"""
from __future__ import annotations

import asyncio
import csv
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components"))

# ---------- nep-Home Assistant ----------
for naam in [
    "aiohttp",
    "homeassistant",
    "homeassistant.config_entries",
    "homeassistant.core",
    "homeassistant.helpers",
    "homeassistant.helpers.aiohttp_client",
    "homeassistant.helpers.event",
    "homeassistant.util",
]:
    sys.modules[naam] = MagicMock()
sys.modules["homeassistant.core"].callback = lambda f: f
# het pakket zelf niet laden (dat heeft HA nodig), enkel de losse modules
pakket = types.ModuleType("oprit_detect")
pakket.__path__ = [str(ROOT / "custom_components" / "oprit_detect")]
sys.modules["oprit_detect"] = pakket
from datetime import datetime, timedelta  # noqa: E402

klok = {"t": datetime(2026, 12, 19, 10, 0, 0)}


def _now():
    klok["t"] += timedelta(seconds=1)
    return klok["t"]


dt_mod = types.SimpleNamespace(now=_now)
sys.modules["homeassistant.util"].dt = dt_mod

from oprit_detect import coordinator  # noqa: E402
from oprit_detect.logboek import MELDING, TEGENGEHOUDEN, Logboek  # noqa: E402

coordinator.dt_util = dt_mod
coordinator.async_call_later = lambda *a, **k: (lambda: None)


class NepHass:
    def __init__(self, map_):
        self.config = types.SimpleNamespace(path=lambda n: str(Path(map_) / n))
        self.bus = MagicMock()
        self.taken = []

    def async_create_task(self, coro):
        self.taken.append(coro)

    async def async_add_executor_job(self, fn, *args):
        return fn(*args)


def maak_hub(map_):
    hass = NepHass(map_)
    entry = MagicMock()
    entry.data = {"zone": "0,0 1280,0 1280,800 0,800"}
    entry.options = {}
    hub = coordinator.OpritHub(hass, entry)
    hub.cfg["camera_entity"] = "camera.x"
    return hub, hass


def auto(i):
    return {"label": "car", "score": 0.9, "box": [100 * i, 300, 100 * i + 80, 380]}


async def scan(hub, hass, aantal):
    async def img():
        return f"foto{aantal}".encode()

    async def detect(_image):
        return {"detections": [auto(i) for i in range(aantal)], "width": 1280, "height": 800}

    hub._async_get_image = img
    hub._async_detect = detect
    await hub.async_scan(source="beweging", notify=True)
    while hass.taken:
        await hass.taken.pop(0)


async def main():
    with tempfile.TemporaryDirectory() as map_:
        hub, hass = maak_hub(map_)
        hub.reference = 1
        # 1 -> 2 maar meteen terug naar 1: tegengehouden
        await scan(hub, hass, 2)
        await scan(hub, hass, 1)
        # 1 -> 2 -> 2: echte melding
        await scan(hub, hass, 2)
        await scan(hub, hass, 2)
        # 2 -> 3 -> 1: tegengehouden (bij daling niet nog eens)
        await scan(hub, hass, 3)
        await scan(hub, hass, 1)
        await scan(hub, hass, 1)
        log = hub.logboek
        assert log.totaal == {MELDING: 1, TEGENGEHOUDEN: 2}, log.totaal
        assert hass.bus.async_fire.call_count == 1

        rijen = list(csv.DictReader(open(log.csv, encoding="utf-8"), delimiter=";"))
        assert [r["soort"] for r in rijen] == [TEGENGEHOUDEN, MELDING, TEGENGEHOUDEN]
        assert (rijen[0]["van"], rijen[0]["naar"]) == ("1", "2")
        assert (rijen[2]["van"], rijen[2]["naar"]) == ("2", "3")
        assert all((log.fotos / r["foto"]).exists() for r in rijen)
        # de foto van een tegengehouden melding is die van de scan met de stijging
        assert (log.fotos / rijen[0]["foto"]).read_bytes() == b"foto2"

        # na een herstart zijn de tellers er nog
        opnieuw = Logboek(log.map)
        opnieuw.laad()
        assert opnieuw.totaal == log.totaal
        assert opnieuw.vandaag(MELDING, "2026-12-19") == 1
    print("Logboek: alle controles OK")


asyncio.run(main())
