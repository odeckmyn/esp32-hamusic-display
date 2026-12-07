"""ESP32 HAMusic Display: prepares in HA everything the music display shows.

The display only reads two entities (sensor.hamusic_now, sensor.hamusic_presets) and only
calls this domain's actions. Player selection, metadata cleanup, external sources and
images are all handled here.
"""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_entry_oauth2_flow, config_validation as cv
from homeassistant.helpers.typing import ConfigType
import logging

from .const import (
    DOMAIN,
    SERVICE_NEXT,
    SERVICE_PLAY_PAUSE,
    SERVICE_PLAY_PRESET,
    SERVICE_PREVIOUS,
    SERVICE_SET_VOLUME,
    SERVICE_TOGGLE_LIKE,
    SERVICE_TOGGLE_MUTE,
)
from .engine import HamusicEngine
from .spotify import SpotifyLibrary
from .view import ImageView

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type HamusicConfigEntry = ConfigEntry[HamusicEngine]


def _engine(hass: HomeAssistant) -> HamusicEngine:
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        return entry.runtime_data
    raise ServiceValidationError("ESP32 HAMusic Display is not configured")


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Actions called by the display and the image view (registered once for the domain)."""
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

    async def toggle_like(call: ServiceCall) -> None:
        await _engine(hass).toggle_like()

    async def toggle_mute(call: ServiceCall) -> None:
        await _engine(hass).toggle_mute()

    # `display`: reserved (several displays / rooms), ignored in v1.
    # ESPHome sends every value as text: convert it.
    base = {vol.Optional("display"): cv.string}
    simple = vol.Schema(base)
    hass.services.async_register(DOMAIN, SERVICE_PLAY_PAUSE, play_pause, schema=simple)
    hass.services.async_register(DOMAIN, SERVICE_NEXT, next_, schema=simple)
    hass.services.async_register(DOMAIN, SERVICE_PREVIOUS, previous, schema=simple)
    hass.services.async_register(DOMAIN, SERVICE_TOGGLE_LIKE, toggle_like, schema=simple)
    hass.services.async_register(DOMAIN, SERVICE_TOGGLE_MUTE, toggle_mute, schema=simple)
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
    engine.settings = _settings(entry)
    engine.spotify = await _spotify(hass, entry)
    entry.runtime_data = engine
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    engine.async_start()
    entry.async_on_unload(engine.async_stop)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _spotify(hass: HomeAssistant, entry: HamusicConfigEntry) -> SpotifyLibrary | None:
    """Spotify Liked Songs, if Spotify was connected (Reconfigure)."""
    if "token" not in entry.data:
        return None
    try:
        implementation = await config_entry_oauth2_flow.async_get_config_entry_implementation(hass, entry)
    except Exception as err:  # noqa: BLE001 - credentials removed: run without Spotify
        _LOGGER.warning("Spotify credentials unavailable (%s): like disabled", err)
        return None
    session = config_entry_oauth2_flow.OAuth2Session(hass, entry, implementation)

    async def get_token() -> str:
        await session.async_ensure_token_valid()
        return session.token["access_token"]

    return SpotifyLibrary(hass, get_token)


def _settings(entry: HamusicConfigEntry) -> dict:
    """What a reload is for: everything but the Spotify token, which is refreshed every hour."""
    return {**{k: v for k, v in entry.data.items() if k != "token"}, **entry.options}


async def _reload(hass: HomeAssistant, entry: HamusicConfigEntry) -> None:
    if _settings(entry) != entry.runtime_data.settings:
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: HamusicConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
