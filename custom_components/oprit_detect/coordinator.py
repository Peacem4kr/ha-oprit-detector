"""De hub van de Oprit-detectie: foto nemen, detector bellen, tellen, melden."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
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
    DEFAULT_EXCLUDE,
    DEFAULT_MIN_SCORE,
    DEFAULT_REFERENCE_IDLE,
    DEFAULT_REFERENCE_INTERVAL,
    DEFAULT_ZONE,
    DETECTOR_MIN_SCORE,
    DETECTOR_TIMEOUT,
    DOMAIN,
    DROP_CONFIRM_DELAY,
    EVENT_ARRIVED,
    IMAGE_TIMEOUT,
)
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
        self._unsub_timer: Callable[[], None] | None = None
        self._drop_unsub: Callable[[], None] | None = None
        self._drop_pending = False
        self._unsubs: list[Callable[[], None]] = []

        self.count: int | None = None
        self.reference: int | None = None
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
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None
        self._cancel_drop_check()
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    # ---------- helpers ----------
    def set_reference(self, value: int | None) -> None:
        self._cancel_drop_check()
        self.reference = int(value) if value is not None else None
        self._notify()

    def _cancel_drop_check(self) -> None:
        if self._drop_unsub:
            self._drop_unsub()
            self._drop_unsub = None
        self._drop_pending = False

    def _schedule_drop_check(self) -> None:
        if self._drop_unsub:
            self._drop_unsub()
            self._drop_unsub = None

        @callback
        def _fire(_now: datetime) -> None:
            self._drop_unsub = None
            self.hass.async_create_task(
                self.async_scan(source="controle", notify=True)
            )

        self._drop_unsub = async_call_later(
            self.hass, DROP_CONFIRM_DELAY, _fire
        )

    # ---------- beweging ----------
    @callback
    def _on_motion(self, event: Event) -> None:
        new_state = event.data.get("new_state")
        if new_state is None or new_state.state != "on":
            return
        self.last_motion = dt_util.now()
        self._schedule_scan()

    @callback
    def _schedule_scan(self) -> None:
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None
        delay = max(0, int(float(self.cfg.get(CONF_DELAY, DEFAULT_DELAY))))

        @callback
        def _fire(_now: datetime) -> None:
            self._unsub_timer = None
            self.hass.async_create_task(self._async_motion_scan())

        if delay == 0:
            self.hass.async_create_task(self._async_motion_scan())
        else:
            self._unsub_timer = async_call_later(self.hass, delay, _fire)

    async def _async_motion_scan(self) -> None:
        await self.async_scan(source="beweging", notify=True)

    # ---------- referentie ----------
    async def _async_reference_tick(self, _now: datetime) -> None:
        idle = float(self.cfg.get(CONF_REFERENCE_IDLE, DEFAULT_REFERENCE_IDLE))
        if self.last_motion and (dt_util.now() - self.last_motion) < timedelta(minutes=idle):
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
            previous = self.reference
            arrival = previous is not None and count > previous
            self.count = count
            self.last_found = found
            self.last_scan = dt_util.now()
            self.last_source = source
            self.last_ms = result.get("ms")
            self.last_error = None
            # De referentie is het laatst getelde aantal. Een daling accepteren
            # we pas na een tweede scan, zodat een enkele gemiste detectie geen
            # valse melding geeft bij de volgende scan.
            if previous is not None and count < previous:
                if self._drop_pending:
                    self._cancel_drop_check()
                    self.reference = count
                else:
                    self._drop_pending = True
                    self._schedule_drop_check()
            else:
                self._cancel_drop_check()
                self.reference = count

            if notify and arrival:
                self.hass.bus.async_fire(
                    EVENT_ARRIVED,
                    {
                        "entry_id": self.entry.entry_id,
                        "count": count,
                        "previous": previous,
                        "source": source,
                        "found": found,
                    },
                )
            self._notify()
            return {
                "ok": True,
                "count": count,
                "reference": self.reference,
                "previous": previous,
                "arrival": arrival,
                "found": found,
                "ms": result.get("ms"),
                "width": result.get("width"),
                "height": result.get("height"),
            }

