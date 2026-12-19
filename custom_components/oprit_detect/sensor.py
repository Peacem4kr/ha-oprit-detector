"""Sensoren van de Oprit-detectie."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_EXCLUDE, CONF_ZONE, DEFAULT_ZONE
from .coordinator import OpritHub
from .entity import OpritEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    hub: OpritHub = hass.data["oprit_detect"][entry.entry_id]
    async_add_entities([OpritCountSensor(hub)])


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
