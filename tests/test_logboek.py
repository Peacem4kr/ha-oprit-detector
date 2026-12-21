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


dt_mod = types.SimpleNamespace(now=_now, as_utc=lambda t: t)
sys.modules["homeassistant.util"].dt = dt_mod

from oprit_detect import coordinator  # noqa: E402
from oprit_detect.logboek import MELDING, TEGENGEHOUDEN, Logboek  # noqa: E402

coordinator.dt_util = dt_mod
coordinator.async_call_later = lambda *a, **k: (lambda: None)
coordinator.BURST_INTERVAL = 0.01
coordinator.BURST_LINGER = 0.05


class NepAntwoord:
    def __init__(self, status):
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class NepSessie:
    """Doet alsof hij de trainer is; status 404 = oude trainer."""

    def __init__(self, status=200):
        self.status = status
        self.ontvangen = []

    def post(self, url, data=None, **_k):
        if "/trainer/api/upload" in url:
            self.ontvangen.append((url, data))
        return NepAntwoord(self.status)


sessie = NepSessie()
coordinator.async_get_clientsession = lambda _hass: sessie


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
    entry.async_create_background_task = lambda _h, coro, _n: asyncio.ensure_future(coro)
    hub = coordinator.OpritHub(hass, entry)
    hub.cfg["camera_entity"] = "camera.x"
    return hub, hass


def auto(i):
    return {"label": "car", "score": 0.9, "box": [100 * i, 300, 100 * i + 80, 380]}


def zet_beelden(hub, aantallen):
    """Elke volgende foto toont het volgende aantal auto's uit de lijst."""
    rij = list(aantallen)

    async def img():
        return f"foto{rij.pop(0) if len(rij) > 1 else rij[0]}".encode()

    async def detect(image):
        n = int(image.decode()[4:])
        return {"detections": [auto(i) for i in range(n)], "width": 1280, "height": 800}

    hub._async_get_image = img
    hub._async_detect = detect


async def wacht_taken(hass):
    for _ in range(5):
        await asyncio.sleep(0)
        while hass.taken:
            await hass.taken.pop(0)
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    if pending:
        await asyncio.gather(*pending)


async def scan(hub, hass, aantal):
    zet_beelden(hub, [aantal])
    await hub.async_scan(source="beweging", notify=True)
    await wacht_taken(hass)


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

        # buiten een reeks: de laatste foto's (stijging + bevestiging) naar de trainer
        soorten = [u.split("soort=")[1] for u, _ in sessie.ontvangen]
        assert soorten == [TEGENGEHOUDEN] * 2 + [MELDING] * 2 + [TEGENGEHOUDEN] * 2, soorten

    # ---------- een echte reeks na beweging ----------
    with tempfile.TemporaryDirectory() as map_:
        sessie.ontvangen.clear()
        hub, hass = maak_hub(map_)
        hub.reference = 2
        zet_beelden(hub, [2, 2, 3, 3, 3, 3])
        hub._on_motion(types.SimpleNamespace(data={"new_state": types.SimpleNamespace(state="on")}))
        await hub._burst_task
        await wacht_taken(hass)
        assert hub.logboek.totaal[MELDING] == 1
        n = len(sessie.ontvangen)
        assert n >= 4 and all("soort=melding" in u for u, _ in sessie.ontvangen), sessie.ontvangen
        # alle foto's van de reeks, ook die van voor de auto er was
        assert sessie.ontvangen[0][1] == b"foto2", sessie.ontvangen[0]

        # een reeks zonder verandering stuurt niets
        sessie.ontvangen.clear()
        zet_beelden(hub, [3])
        hub._on_motion(types.SimpleNamespace(data={"new_state": types.SimpleNamespace(state="on")}))
        await hub._burst_task
        await wacht_taken(hass)
        assert sessie.ontvangen == []

        # trainer niet bereikbaar: foto's in logboek/training
        sessie.status = 404
        hub.reference = 3
        zet_beelden(hub, [3, 4, 4])
        hub._on_motion(types.SimpleNamespace(data={"new_state": types.SimpleNamespace(state="on")}))
        await hub._burst_task
        await wacht_taken(hass)
        reserve = list((hub.logboek.map / "training").glob("*_melding.jpg"))
        assert len(reserve) >= 3, reserve
        sessie.status = 200
    print("Logboek: alle controles OK")


asyncio.run(main())
