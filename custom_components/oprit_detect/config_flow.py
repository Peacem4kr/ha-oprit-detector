"""Configuratie en opties voor de Oprit-detectie."""
from __future__ import annotations

import logging
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_AUTO_REFERENCE,
    CONF_CAMERA_ENTITY,
    CONF_DELAY,
    CONF_DETECTOR_URL,
    CONF_EXCLUDE,
    CONF_MIN_SCORE,
    CONF_MOTION_ENTITY,
    CONF_NAME,
    CONF_REFERENCE_IDLE,
    CONF_REFERENCE_INTERVAL,
    CONF_ZONE,
    DEFAULT_DELAY,
    DEFAULT_DETECTOR_URL,
    DEFAULT_EXCLUDE,
    DEFAULT_MIN_SCORE,
    DEFAULT_NAME,
    DEFAULT_REFERENCE_IDLE,
    DEFAULT_REFERENCE_INTERVAL,
    DEFAULT_ZONE,
    DOMAIN,
)
from .zones import parse_zone

_LOGGER = logging.getLogger(__name__)


def _clean(user_input: dict[str, Any]) -> dict[str, Any]:
    """Laat lege tekstvelden weg."""
    out: dict[str, Any] = {}
    for key, value in user_input.items():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        out[key] = value.strip() if isinstance(value, str) else value
    return out


def _schema(src: dict[str, Any]) -> vol.Schema:
    def opt(key: str, default: Any = None) -> Any:
        value = src.get(key, default)
        if value not in (None, ""):
            return vol.Optional(key, description={"suggested_value": value})
        return vol.Optional(key)

    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=str(src.get(CONF_NAME, DEFAULT_NAME))): str,
            vol.Required(
                CONF_DETECTOR_URL,
                default=str(src.get(CONF_DETECTOR_URL, DEFAULT_DETECTOR_URL)),
            ): str,
            opt(CONF_CAMERA_ENTITY): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="camera")
            ),
            opt(CONF_MOTION_ENTITY): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor")
            ),
            vol.Required(
                CONF_DELAY, default=int(float(src.get(CONF_DELAY, DEFAULT_DELAY)))
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0,
                    max=300,
                    step=1,
                    unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_MIN_SCORE,
                default=float(src.get(CONF_MIN_SCORE, DEFAULT_MIN_SCORE)),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.05,
                    max=0.95,
                    step=0.05,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_AUTO_REFERENCE, default=bool(src.get(CONF_AUTO_REFERENCE, True))
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_REFERENCE_INTERVAL,
                default=int(float(src.get(CONF_REFERENCE_INTERVAL, DEFAULT_REFERENCE_INTERVAL))),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=5, max=720, step=5, unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_REFERENCE_IDLE,
                default=int(float(src.get(CONF_REFERENCE_IDLE, DEFAULT_REFERENCE_IDLE))),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=720, step=5, unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        }
    )


async def _async_validate(hass: HomeAssistant, data: dict[str, Any]) -> str | None:
    try:
        parse_zone(str(data.get(CONF_ZONE) or DEFAULT_ZONE))
        if data.get(CONF_EXCLUDE):
            parse_zone(str(data[CONF_EXCLUDE]))
    except ValueError:
        return "invalid_zone"

    url = str(data.get(CONF_DETECTOR_URL) or DEFAULT_DETECTOR_URL).rstrip("/") + "/health"
    session = async_get_clientsession(hass)
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp:
            if resp.status != 200:
                return "cannot_connect"
    except Exception:  # noqa: BLE001
        return "cannot_connect"
    return None


class OpritDetectConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Eerste instelling."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        src: dict[str, Any] = {}
        if user_input is not None:
            data = _clean(user_input)
            data.setdefault(CONF_ZONE, DEFAULT_ZONE)
            data.setdefault(CONF_EXCLUDE, DEFAULT_EXCLUDE)
            error = await _async_validate(self.hass, data)
            if error:
                errors["base"] = error
                src = data
            else:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=str(data.get(CONF_NAME, DEFAULT_NAME)), data=data
                )
        return self.async_show_form(
            step_id="user", data_schema=_schema(src), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return OpritDetectOptionsFlow()


class OpritDetectOptionsFlow(config_entries.OptionsFlow):
    """Instellingen wijzigen."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        old = {**self.config_entry.data, **self.config_entry.options}
        if user_input is not None:
            data = _clean(user_input)
            # Zones staan niet meer in het formulier; behoud de getekende zones.
            for key in (CONF_ZONE, CONF_EXCLUDE):
                if key in old:
                    data[key] = old[key]
            error = await _async_validate(self.hass, data)
            if error:
                errors["base"] = error
                src = data
            else:
                return self.async_create_entry(data=data)
        else:
            src = old
        return self.async_show_form(
            step_id="init", data_schema=_schema(src), errors=errors
        )
