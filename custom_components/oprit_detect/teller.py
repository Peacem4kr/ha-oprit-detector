"""Tellogica: wanneer is er een auto bijgekomen?

Een stijging telt pas als twee scans na elkaar hoger zijn dan de referentie.
Een daling telt pas als het aantal minstens DROP_HOLD seconden lager blijft:
zo verlaagt een weerkaatsing in het raam (licht binnen aan) de referentie niet,
en geeft het terug zichtbaar worden van de eigen auto's geen valse melding.

Deze module gebruikt alleen standaard Python, zodat hij los te testen is.
"""
from __future__ import annotations

from dataclasses import dataclass
import time

UP = "omhoog"
DOWN = "omlaag"
# Zo lang moet het aantal lager blijven voor een daling telt (seconden).
DROP_HOLD = 120.0


@dataclass
class Uitkomst:
    aankomst: bool  # er is een auto bijgekomen (bevestigd)
    vorige: int | None  # referentie voor deze scan
    bevestigen: bool  # er is een verandering die nog een scan nodig heeft
    richting: str | None  # UP of DOWN als er iets te bevestigen is


class Teller:
    """Houdt de referentie bij (het bevestigde aantal auto's)."""

    def __init__(self, reference: int | None = None) -> None:
        self.reference = reference
        self.pending: str | None = None
        self._down_since: float | None = None

    def set_reference(self, value: int | None) -> None:
        self.reference = value
        self.pending = None
        self._down_since = None

    def update(self, count: int, now: float | None = None) -> Uitkomst:
        now = time.monotonic() if now is None else now
        prev = self.reference
        if prev is None:
            self.set_reference(count)
            return Uitkomst(False, None, False, None)
        if count == prev:
            self.pending = None
            self._down_since = None
            return Uitkomst(False, prev, False, None)
        if count > prev:
            self._down_since = None
            if self.pending == UP:
                self.reference = count
                self.pending = None
                return Uitkomst(True, prev, False, None)
            self.pending = UP
            return Uitkomst(False, prev, True, UP)
        # Lager: pas na DROP_HOLD seconden (en minstens twee scans) bevestigd.
        if self.pending == DOWN and self._down_since is not None:
            if now - self._down_since >= DROP_HOLD:
                self.set_reference(count)
                return Uitkomst(False, prev, False, None)
        else:
            self.pending = DOWN
            self._down_since = now
        return Uitkomst(False, prev, True, DOWN)
