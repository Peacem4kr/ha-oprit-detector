"""Tellogica: wanneer is er een auto bijgekomen?

Een verandering van het aantal telt pas als twee scans na elkaar hetzelfde
zeggen (beide hoger, of beide lager dan de referentie). Zo geeft één foto
waarop het model een auto mist of er een te veel ziet, geen valse melding.

Deze module gebruikt alleen standaard Python, zodat hij los te testen is.
"""
from __future__ import annotations

from dataclasses import dataclass

UP = "omhoog"
DOWN = "omlaag"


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

    def set_reference(self, value: int | None) -> None:
        self.reference = value
        self.pending = None

    def update(self, count: int) -> Uitkomst:
        prev = self.reference
        if prev is None:
            self.reference = count
            self.pending = None
            return Uitkomst(False, None, False, None)
        if count == prev:
            self.pending = None
            return Uitkomst(False, prev, False, None)
        direction = UP if count > prev else DOWN
        if self.pending == direction:
            self.reference = count
            self.pending = None
            return Uitkomst(direction == UP, prev, False, None)
        self.pending = direction
        return Uitkomst(False, prev, True, direction)
