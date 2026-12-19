"""Knop om meteen te scannen."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import OpritHub
from .entity import OpritEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    hub: OpritHub = hass.data["oprit_detect"][entry.entry_id]
    async_add_entities([OpritScanButton(hub)])


class OpritScanButton(OpritEntity, ButtonEntity):
    """Maakt een foto en telt de auto's."""

    _attr_name = "Nu scannen"
    _attr_icon = "mdi:camera"

    def __init__(self, hub: OpritHub) -> None:
        super().__init__(hub, "scan")

    async def async_press(self) -> None:
        await self.hub.async_scan(source="knop", notify=True)
