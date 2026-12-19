"""Gedeelde basis voor de entiteiten."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import CONF_NAME, DEFAULT_NAME, DOMAIN
from .coordinator import OpritHub


class OpritEntity(Entity):
    """Entiteit met een gedeeld apparaat."""

    _attr_has_entity_name = True

    def __init__(self, hub: OpritHub, key: str) -> None:
        self.hub = hub
        self._attr_unique_id = f"{hub.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, hub.entry.entry_id)},
            name=str(hub.cfg.get(CONF_NAME, DEFAULT_NAME)),
            manufacturer="Lokaal",
            model="YOLOv8n (ONNX)",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.hub.add_listener(self.async_write_ha_state))
