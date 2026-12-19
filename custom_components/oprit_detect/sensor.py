"""Sensoren van de Oprit-detectie."""
from __future__ import annotations

from typing import Any

from datetime import timedelta

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CONF_EXCLUDE, CONF_ZONE, DEFAULT_ZONE
from .coordinator import OpritHub
from .entity import OpritEntity
from .logboek import MELDING, TEGENGEHOUDEN


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    hub: OpritHub = hass.data["oprit_detect"][entry.entry_id]
    async_add_entities(
        [
            OpritCountSensor(hub),
            OpritLogSensor(hub, MELDING, "Meldingen", "mdi:bell-ring"),
            OpritLogSensor(hub, TEGENGEHOUDEN, "Tegengehouden meldingen", "mdi:bell-cancel"),
        ]
    )


class OpritCountSensor(OpritEntity, SensorEntity):
    """Laatste aantal voertuigen op de oprit."""

    _attr_name = "Aantal auto's"
    _attr_icon = "mdi:car"

    def __init__(self, hub: OpritHub) -> None:
        super().__init__(hub, "aantal")

    @property
    def native_value(self) -> int | None:
        return self.hub.count

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        hub = self.hub
        return {
            "zone": hub.cfg.get(CONF_ZONE) or DEFAULT_ZONE,
            "straatzone": hub.cfg.get(CONF_EXCLUDE) or "",
            "referentie": hub.reference,
            "laatste_scan": hub.last_scan.isoformat() if hub.last_scan else None,
            "bron": hub.last_source,
            "detector_ms": hub.last_ms,
            "voertuigen": [
                {
                    "label": d.get("label"),
                    "score": d.get("score"),
                    "box": d.get("box"),
                }
                for d in hub.last_found
            ],
            "fout": hub.last_error,
        }


class OpritLogSensor(OpritEntity, SensorEntity):
    """Aantal meldingen in het logboek (totaal; per dag in de attributen)."""

    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, hub: OpritHub, soort: str, naam: str, icoon: str) -> None:
        super().__init__(hub, f"logboek_{soort}")
        self._soort = soort
        self._attr_name = naam
        self._attr_icon = icoon

    @property
    def native_value(self) -> int:
        return self.hub.logboek.totaal[self._soort]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        log = self.hub.logboek
        vandaag = dt_util.now().date()
        dagen = [(vandaag - timedelta(days=i)).isoformat() for i in range(14)]
        laatste = log.laatste[self._soort] or {}
        return {
            "vandaag": log.vandaag(self._soort, dagen[0]),
            "per_dag": {d: log.vandaag(self._soort, d) for d in dagen},
            "laatste_tijd": laatste.get("tijd"),
            "laatste_van_naar": (
                f"{laatste.get('van')} -> {laatste.get('naar')}" if laatste else None
            ),
            "laatste_foto": laatste.get("foto"),
            "map": str(log.map),
        }
