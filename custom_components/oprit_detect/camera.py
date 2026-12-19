"""Laatste foto van de Oprit-detectie."""
from __future__ import annotations

from typing import Any

from homeassistant.components.camera import Camera
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_CAMERA_ENTITY
from .coordinator import OpritHub
from .entity import OpritEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    hub: OpritHub = hass.data["oprit_detect"][entry.entry_id]
    async_add_entities([OpritLastImageCamera(hub)])


class OpritLastImageCamera(OpritEntity, Camera):
    """Camera-entiteit met de foto die de laatste scan gebruikte."""

    _attr_name = "Laatste foto"
    _attr_icon = "mdi:image"

    def __init__(self, hub: OpritHub) -> None:
        Camera.__init__(self)
        OpritEntity.__init__(self, hub, "laatste_foto")

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        return self.hub.last_image

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "camera": self.hub.cfg.get(CONF_CAMERA_ENTITY),
            "laatste_scan": (
                self.hub.last_scan.isoformat() if self.hub.last_scan else None
            ),
            "bron": self.hub.last_source,
        }
