"""ESP32 HAMusic Display : prépare dans HA tout ce qu'affiche l'écran musique.

L'écran ne lit que deux entités (sensor.hamusic_now, sensor.hamusic_presets) et n'appelle
que les actions de ce domaine. Le choix du lecteur, le nettoyage des métadonnées, les
sources externes et les images sont faits ici.
"""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import (
    DOMAIN,
    SERVICE_NEXT,
    SERVICE_PLAY_PAUSE,
    SERVICE_PLAY_PRESET,
    SERVICE_PREVIOUS,
    SERVICE_SET_VOLUME,
)
from .engine import HamusicEngine
from .view import ImageView

PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type HamusicConfigEntry = ConfigEntry[HamusicEngine]


def _engine(hass: HomeAssistant) -> HamusicEngine:
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        return entry.runtime_data
    raise ServiceValidationError("ESP32 HAMusic Display n'est pas configuré")


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Actions appelées par l'écran et vue des images (enregistrées une fois pour le domaine)."""
    hass.http.register_view(ImageView())

    async def play_pause(call: ServiceCall) -> None:
        await _engine(hass).play_pause()

    async def next_(call: ServiceCall) -> None:
        await _engine(hass).step(+1)

    async def previous(call: ServiceCall) -> None:
        await _engine(hass).step(-1)

    async def play_preset(call: ServiceCall) -> None:
        await _engine(hass).play_preset(call.data["id"])

    async def set_volume(call: ServiceCall) -> None:
        await _engine(hass).set_volume(call.data["level"])

    # `display` : réservé (plusieurs écrans / pièces), ignoré en v1.
    # ESPHome envoie toutes les valeurs en texte : on convertit.
    base = {vol.Optional("display"): cv.string}
    simple = vol.Schema(base)
    hass.services.async_register(DOMAIN, SERVICE_PLAY_PAUSE, play_pause, schema=simple)
    hass.services.async_register(DOMAIN, SERVICE_NEXT, next_, schema=simple)
    hass.services.async_register(DOMAIN, SERVICE_PREVIOUS, previous, schema=simple)
    hass.services.async_register(
        DOMAIN, SERVICE_PLAY_PRESET, play_preset, schema=vol.Schema({**base, vol.Required("id"): cv.string})
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_VOLUME,
        set_volume,
        schema=vol.Schema({**base, vol.Required("level"): vol.All(vol.Coerce(float), vol.Range(min=0, max=1))}),
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HamusicConfigEntry) -> bool:
    engine = HamusicEngine(hass, entry)
    entry.runtime_data = engine
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    engine.async_start()
    entry.async_on_unload(engine.async_stop)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: HamusicConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: HamusicConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
