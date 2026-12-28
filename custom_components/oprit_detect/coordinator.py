"""De hub van de Oprit-detectie: foto nemen, detector bellen, tellen, melden."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
import time
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .const import (
    BURST_INTERVAL,
    BURST_LINGER,
    BURST_MAX,
    CONF_AUTO_REFERENCE,
    CONF_CAMERA_ENTITY,
    CONF_DELAY,
    CONF_DETECTOR_URL,
    CONF_EXCLUDE,
    CONF_MIN_SCORE,
    CONF_MOTION_ENTITY,
    CONF_REFERENCE_IDLE,
    CONF_REFERENCE_INTERVAL,
    CONF_ZONE,
    DEFAULT_DELAY,
    DEFAULT_DETECTOR_URL,
    DEFAULT_MIN_SCORE,
    DEFAULT_REFERENCE_IDLE,
    DEFAULT_REFERENCE_INTERVAL,
    DEFAULT_ZONE,
    DETECTOR_MIN_SCORE,
    DETECTOR_TIMEOUT,
    DROP_CONFIRM_DELAY,
    EVENT_ARRIVED,
    IMAGE_TIMEOUT,
    RISE_CONFIRM_DELAY,
    TRAINING_MAX_FOTOS,
    TWIJFEL_MAX_FOTOS,
    TWIJFEL_MIN_SCORE,
    TWIJFEL_PAUZE,
)
from .logboek import MELDING, TEGENGEHOUDEN, TWIJFEL, Logboek
from .teller import DOWN, UP, Teller
from .zones import count_vehicles, parse_zone

_LOGGER = logging.getLogger(__name__)


class OpritHub:
    """Houdt de stand bij en doet de scans."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.cfg: dict[str, Any] = {**entry.data, **entry.options}
        self._listeners: list[Callable[[], None]] = []
        self._lock = asyncio.Lock()
        self._confirm_unsub: Callable[[], None] | None = None
        self._burst_task: asyncio.Task | None = None
        self._last_motion_mono = 0.0
        self._unsubs: list[Callable[[], None]] = []
        self.teller = Teller()
        self.logboek = Logboek(hass.config.path("oprit_detect_logboek"))
        # De scan die een stijging zag die nog bevestigd moet worden.
        self._rise: dict[str, Any] | None = None
        # Foto's van de huidige reeks scans; na een (tegengehouden) melding
        # gaan ze allemaal naar de trainer.
        self._reeks: list[tuple[datetime, bytes]] = []
        self._reeks_soort: str | None = None
        # Twijfel: was er bij de vorige scan een twijfelkader, en wanneer
        # gingen er voor het laatst twijfelfoto's naar de trainer.
        self._twijfel_na_elkaar = 0
        self._twijfel_laatst = 0.0
        self._twijfel_idx = 0

        self.count: int | None = None
        self.last_scan: datetime | None = None
        self.last_motion: datetime | None = None
        self.last_source: str | None = None
        self.last_ms: int | None = None
        self.last_found: list[dict] = []
        self.last_error: str | None = None
        self.last_image: bytes | None = None

        try:
            self.zone = parse_zone(self.cfg.get(CONF_ZONE) or DEFAULT_ZONE)
        except ValueError as exc:
            _LOGGER.error("Oprit: zone ongeldig (%s), standaardzone wordt gebruikt", exc)
            self.zone = parse_zone(DEFAULT_ZONE)
        try:
            excl = self.cfg.get(CONF_EXCLUDE)
            self.exclude = parse_zone(excl) if excl else None
        except ValueError as exc:
            _LOGGER.error("Oprit: uitsluitzone ongeldig (%s), geen uitsluitzone", exc)
            self.exclude = None

    # ---------- referentie (het bevestigde aantal) ----------
    @property
    def reference(self) -> int | None:
        return self.teller.reference

    @reference.setter
    def reference(self, value: int | None) -> None:
        self.teller.set_reference(value)

    def set_reference(self, value: int | None) -> None:
        self._cancel_confirm()
        self._rise = None
        self.teller.set_reference(int(value) if value is not None else None)
        self._notify()

    # ---------- luisteraars ----------
    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)

        def _remove() -> None:
            if cb in self._listeners:
                self._listeners.remove(cb)

        return _remove

    @callback
    def _notify(self) -> None:
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Oprit: fout bij bijwerken van entiteit")

    # ---------- start en stop ----------
    @callback
    def start(self) -> None:
        self.entry.async_create_background_task(
            self.hass, self._async_load_logboek(), "oprit_detect_logboek_laden"
        )
        motion = self.cfg.get(CONF_MOTION_ENTITY)
        if motion:
            self._unsubs.append(
                async_track_state_change_event(self.hass, [motion], self._on_motion)
            )
        if self.cfg.get(CONF_AUTO_REFERENCE, True):
            minutes = float(self.cfg.get(CONF_REFERENCE_INTERVAL, DEFAULT_REFERENCE_INTERVAL))
            if minutes > 0:
                self._unsubs.append(
                    async_track_time_interval(
                        self.hass, self._async_reference_tick, timedelta(minutes=minutes)
                    )
                )

    async def async_stop(self) -> None:
        self._cancel_confirm()
        if self._burst_task and not self._burst_task.done():
            self._burst_task.cancel()
        self._burst_task = None
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    # ---------- logboek ----------
    async def _async_load_logboek(self) -> None:
        try:
            await self.hass.async_add_executor_job(self.logboek.laad)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Oprit: logboek kon niet gelezen worden")
        self._notify()

    async def _async_log(self, soort: str, data: dict[str, Any]) -> None:
        try:
            await self.hass.async_add_executor_job(
                lambda: self.logboek.schrijf(
                    soort,
                    data["tijd"],
                    data["van"],
                    data["naar"],
                    data["bron"],
                    data["found"],
                    data["image"],
                )
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Oprit: schrijven in logboek mislukt")
        self._notify()

    # ---------- foto's voor de trainer ----------
    def _markeer_reeks(self, soort: str) -> None:
        """Bewaar de foto's van deze reeks; buiten een reeks meteen."""
        rang = {TWIJFEL: 1, TEGENGEHOUDEN: 2, MELDING: 3}
        if rang.get(soort, 0) > rang.get(self._reeks_soort, 0):
            self._reeks_soort = soort
        if not self._burst_running():
            self._flush_reeks()

    @callback
    def _flush_reeks(self) -> None:
        fotos, soort = self._reeks, self._reeks_soort
        self._reeks, self._reeks_soort = [], None
        if not soort or not fotos:
            return
        if soort == TWIJFEL:
            # Alleen de foto's rond het twijfelmoment.
            begin = max(0, self._twijfel_idx - (TWIJFEL_MAX_FOTOS - 2))
            fotos = fotos[begin:begin + TWIJFEL_MAX_FOTOS]
        self.entry.async_create_background_task(
            self.hass,
            self._async_stuur_fotos(fotos[:TRAINING_MAX_FOTOS], soort),
            "oprit_detect_fotos_naar_trainer",
        )

    async def _async_stuur_fotos(self, fotos: list[tuple[datetime, bytes]], soort: str) -> None:
        base = str(self.cfg.get(CONF_DETECTOR_URL) or DEFAULT_DETECTOR_URL).rstrip("/")
        session = async_get_clientsession(self.hass)
        verstuurd = 0
        for tijd, image in fotos:
            stempel = dt_util.as_utc(tijd).strftime("%Y%m%d_%H%M%S_%f")
            try:
                async with session.post(
                    f"{base}/trainer/api/upload?tijd={stempel}&soort={soort}",
                    data=image,
                    headers={"Content-Type": "image/jpeg"},
                    timeout=aiohttp.ClientTimeout(total=DETECTOR_TIMEOUT),
                ) as resp:
                    if resp.status != 200:
                        raise RuntimeError(f"trainer antwoord {resp.status}")
                verstuurd += 1
            except Exception as exc:  # noqa: BLE001
                # Trainer niet bereikbaar of te oud: bewaar de foto in het logboek.
                _LOGGER.debug("Oprit: foto niet naar trainer (%s), lokaal bewaard", exc)
                await self.hass.async_add_executor_job(
                    self.logboek.bewaar_trainingsfoto,
                    f"frame_{stempel}_{soort}.jpg",
                    image,
                )
        _LOGGER.info(
            "Oprit: %s van %s foto's (%s) naar de trainer gestuurd",
            verstuurd, len(fotos), soort,
        )

    # ---------- bevestigingsscan buiten een reeks ----------
    def _cancel_confirm(self) -> None:
        if self._confirm_unsub:
            self._confirm_unsub()
            self._confirm_unsub = None

    def _schedule_confirm(self, delay: float) -> None:
        self._cancel_confirm()

        @callback
        def _fire(_now: datetime) -> None:
            self._confirm_unsub = None
            self.hass.async_create_task(self.async_scan(source="controle", notify=True))

        self._confirm_unsub = async_call_later(self.hass, delay, _fire)

    def _burst_running(self) -> bool:
        return self._burst_task is not None and not self._burst_task.done()

    # ---------- beweging: meteen scannen en enkele seconden herhalen ----------
    @callback
    def _on_motion(self, event: Event) -> None:
        new_state = event.data.get("new_state")
        if new_state is None or new_state.state != "on":
            return
        self.last_motion = dt_util.now()
        self._last_motion_mono = time.monotonic()
        if not self._burst_running():
            self._burst_task = self.entry.async_create_background_task(
                self.hass, self._async_burst(), "oprit_detect_scanreeks"
            )

    async def _async_burst(self) -> None:
        self._reeks = []
        self._reeks_soort = None
        try:
            await self._async_burst_loop()
        finally:
            self._flush_reeks()
            # Een daling die nog loopt, krijgt na de wachttijd een controlescan.
            if self.teller.pending == DOWN:
                self._schedule_confirm(DROP_CONFIRM_DELAY)

    async def _async_burst_loop(self) -> None:
        start = time.monotonic()
        delay = max(0.0, float(self.cfg.get(CONF_DELAY, DEFAULT_DELAY)))
        if delay:
            await asyncio.sleep(delay)
        while True:
            t0 = time.monotonic()
            await self.async_scan(source="beweging", notify=True)
            now = time.monotonic()
            # Alleen een stijging houdt de reeks gaande; een daling wacht 2 minuten.
            pending = self.teller.pending == UP
            quiet = now - self._last_motion_mono > BURST_LINGER
            too_long = now - start > BURST_MAX
            # Stop als het stil is, of als de reeks te lang duurt; een
            # verandering die nog bevestigd moet worden krijgt altijd nog een scan.
            if (quiet or too_long) and not pending:
                return
            if too_long and now - start > BURST_MAX + 3 * BURST_INTERVAL:
                return
            await asyncio.sleep(max(0.0, BURST_INTERVAL - (now - t0)))

    # ---------- referentie ----------
    async def _async_reference_tick(self, _now: datetime) -> None:
        idle = float(self.cfg.get(CONF_REFERENCE_IDLE, DEFAULT_REFERENCE_IDLE))
        if self.last_motion and (dt_util.now() - self.last_motion) < timedelta(minutes=idle):
            return
        if self._burst_running():
            return
        await self.async_scan(source="referentie", notify=True)

    # ---------- scan ----------
    async def _async_get_image(self) -> bytes:
        camera = self.cfg.get(CONF_CAMERA_ENTITY)
        if camera:
            from homeassistant.components.camera import async_get_image

            img = await async_get_image(self.hass, camera, timeout=IMAGE_TIMEOUT)
            return img.content

        raise RuntimeError("Geen camera-entiteit ingesteld")

    async def _async_detect(self, image: bytes) -> dict:
        base = str(self.cfg.get(CONF_DETECTOR_URL) or DEFAULT_DETECTOR_URL).rstrip("/")
        url = f"{base}/detect?min_score={DETECTOR_MIN_SCORE}"
        session = async_get_clientsession(self.hass)
        async with session.post(
            url,
            data=image,
            headers={"Content-Type": "image/jpeg"},
            timeout=aiohttp.ClientTimeout(total=DETECTOR_TIMEOUT),
        ) as resp:
            if resp.status != 200:
                text = await resp.text()
                raise RuntimeError(f"Detector antwoord {resp.status}: {text[:200]}")
            return await resp.json()

    async def async_scan(
        self,
        source: str = "handmatig",
        notify: bool = False,
    ) -> dict[str, Any]:
        async with self._lock:
            try:
                image = await self._async_get_image()
                self.last_image = image
                self.last_source = source
                result = await self._async_detect(image)
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)
                self.last_source = source
                _LOGGER.warning("Oprit: scan mislukt: %s", exc)
                self._notify()
                return {"ok": False, "error": str(exc)}

            min_score = float(self.cfg.get(CONF_MIN_SCORE, DEFAULT_MIN_SCORE))
            count, found = count_vehicles(
                result.get("detections") or [],
                self.zone,
                self.exclude,
                min_score,
                result.get("width"),
                result.get("height"),
            )
            # Twijfel: met een lage drempel zien we meer voertuigen in de zone.
            count_laag, _ = count_vehicles(
                result.get("detections") or [],
                self.zone,
                self.exclude,
                min(TWIJFEL_MIN_SCORE, min_score),
                result.get("width"),
                result.get("height"),
            )
            twijfel = count_laag > count
            pending_before = self.teller.pending
            uitkomst = self.teller.update(count)
            self.count = count
            self.last_found = found
            self.last_scan = dt_util.now()
            self.last_source = source
            self.last_ms = result.get("ms")
            self.last_error = None
            self._reeks.append((self.last_scan, image))
            if not self._burst_running():
                del self._reeks[:-3]

            # Buiten een reeks scans zorgen we zelf voor een tweede scan.
            if uitkomst.bevestigen and not self._burst_running():
                self._schedule_confirm(
                    RISE_CONFIRM_DELAY if uitkomst.richting == UP else DROP_CONFIRM_DELAY
                )
            elif not uitkomst.bevestigen:
                self._cancel_confirm()

            # Logboek: een stijging die niet bevestigd werd, telt als tegengehouden.
            rise = self._rise
            self._rise = None
            if uitkomst.bevestigen and uitkomst.richting == UP:
                self._rise = {
                    "tijd": self.last_scan,
                    "van": uitkomst.vorige,
                    "naar": count,
                    "bron": source,
                    "found": list(found),
                    "image": image,
                }
            elif (
                notify
                and pending_before == UP
                and rise is not None
                and not uitkomst.aankomst
            ):
                self.hass.async_create_task(self._async_log(TEGENGEHOUDEN, rise))
                self._markeer_reeks(TEGENGEHOUDEN)

            if notify and uitkomst.aankomst:
                self.hass.bus.async_fire(
                    EVENT_ARRIVED,
                    {
                        "entry_id": self.entry.entry_id,
                        "count": count,
                        "previous": uitkomst.vorige,
                        "source": source,
                        "found": found,
                    },
                )
                self.hass.async_create_task(
                    self._async_log(
                        MELDING,
                        {
                            "tijd": self.last_scan,
                            "van": uitkomst.vorige,
                            "naar": count,
                            "bron": source,
                            "found": list(found),
                            "image": image,
                        },
                    )
                )
                self._markeer_reeks(MELDING)
            # Een nieuw twijfelkader: geen melding, wel foto's voor de trainer.
            # Twee scans na elkaar, en hoogstens één keer per TWIJFEL_PAUZE.
            self._twijfel_na_elkaar = self._twijfel_na_elkaar + 1 if twijfel else 0
            nu_mono = time.monotonic()
            if (
                notify
                and self._twijfel_na_elkaar == 2
                and nu_mono - self._twijfel_laatst > TWIJFEL_PAUZE
            ):
                self._twijfel_laatst = nu_mono
                self._twijfel_idx = len(self._reeks) - 1
                self._markeer_reeks(TWIJFEL)
            self._notify()
            return {
                "ok": True,
                "count": count,
                "reference": self.reference,
                "previous": uitkomst.vorige,
                "arrival": uitkomst.aankomst,
                "pending": self.teller.pending,
                "found": found,
                "ms": result.get("ms"),
                "width": result.get("width"),
                "height": result.get("height"),
            }
