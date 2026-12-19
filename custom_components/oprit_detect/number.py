"""Getal: de referentie (aantal auto's dat normaal op de oprit staat)."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .coordinator import OpritHub
from .entity import OpritEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    hub: OpritHub = hass.data["oprit_detect"][entry.entry_id]
    async_add_entities([OpritReferenceNumber(hub)])


class OpritReferenceNumber(OpritEntity, RestoreEntity, NumberEntity):
    """Referentiegetal. Wordt bewaard na een herstart."""

    _attr_name = "Referentie"
    _attr_icon = "mdi:counter"
    _attr_native_min_value = 0
    _attr_native_max_value = 10
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, hub: OpritHub) -> None:
        super().__init__(hub, "referentie")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state not in ("unknown", "unavailable"):
            try:
                self.hub.reference = int(float(last.state))
            except ValueError:
                pass

    @property
    def native_value(self) -> int | None:
        return self.hub.reference

    async def async_set_native_value(self, value: float) -> None:
        self.hub.set_reference(int(round(value)))
