"""Oprit-detectie: telt auto's op de oprit met een YOLO-detector (via HTTP)."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import frontend
from homeassistant.components.panel_custom import async_register_panel
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError

from .const import CONF_EXCLUDE, CONF_ZONE, DOMAIN, PLATFORMS
from .coordinator import OpritHub
from .zones import parse_zone

_LOGGER = logging.getLogger(__name__)
PANEL_URL_PATH = "oprit-zones"

SERVICE_SET_ZONES = "set_zones"

SET_ZONES_SCHEMA = vol.Schema(
    {
        vol.Optional("zone"): str,
        vol.Optional("exclude_zone"): str,
    }
)


async def _async_register_panel(hass: HomeAssistant) -> None:
    """Zet de zone-editor klaar op /oprit-zones, zonder zijbalkknop."""
    panels = hass.data.get(frontend.DATA_PANELS, {})
    if PANEL_URL_PATH in panels:
        return
    await async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name="oprit-zones-panel",
        sidebar_title=None,
        module_url="/local/oprit-zones-panel.js",
        require_admin=False,
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hub = OpritHub(hass, entry)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = hub
    await _async_register_panel(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    hub.start()
    _async_register_services(hass)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hub: OpritHub | None = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        if hub is not None:
            await hub.async_stop()
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unload_ok


def _first_hub(hass: HomeAssistant) -> OpritHub:
    hubs = list(hass.data.get(DOMAIN, {}).values())
    if not hubs:
        raise ServiceValidationError("De Oprit-detectie is niet ingesteld")
    return hubs[0]


def _async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_SET_ZONES):
        return

    async def handle_set_zones(call: ServiceCall) -> dict[str, Any]:
        hub = _first_hub(hass)
        options = dict(hub.entry.options)
        if "zone" in call.data:
            zone_text = str(call.data["zone"]).strip()
            try:
                parse_zone(zone_text)
            except ValueError as exc:
                raise ServiceValidationError(f"Zone ongeldig: {exc}") from exc
            options[CONF_ZONE] = zone_text
        if "exclude_zone" in call.data:
            excl_text = str(call.data["exclude_zone"]).strip()
            if excl_text:
                try:
                    parse_zone(excl_text)
                except ValueError as exc:
                    raise ServiceValidationError(
                        f"Straatzone ongeldig: {exc}"
                    ) from exc
                options[CONF_EXCLUDE] = excl_text
            else:
                options.pop(CONF_EXCLUDE, None)
        hass.config_entries.async_update_entry(hub.entry, options=options)
        return {
            "ok": True,
            "zone": options.get(CONF_ZONE),
            "exclude_zone": options.get(CONF_EXCLUDE),
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_ZONES,
        handle_set_zones,
        schema=SET_ZONES_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
