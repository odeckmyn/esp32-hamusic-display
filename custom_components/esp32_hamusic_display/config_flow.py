"""UI configuration: which player to follow, which station list; Spotify connection."""

from __future__ import annotations

from collections.abc import Mapping
import logging
import time
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers import config_entry_oauth2_flow, selector

from .const import (
    CONF_LOGOS_DIR,
    CONF_PLAY_SCRIPT,
    CONF_PLAYER,
    CONF_PREROLL,
    CONF_PRESETS,
    CONF_RADIO_FRANCE,
    CONF_VOLUME_MAX,
    CONF_VOLUME_MIN,
    CONF_VOLUME_PLAYERS,
    DEFAULT_LOGOS_DIR,
    DEFAULT_RADIO_FRANCE,
    DEFAULT_VOLUME_MAX,
    DEFAULT_VOLUME_MIN,
    DOMAIN,
)
from .spotify import SCOPES

_LOGGER = logging.getLogger(__name__)
CONF_AUTH_IMPLEMENTATION = "auth_implementation"


def _schema(d: dict[str, Any]) -> vol.Schema:
    volume = selector.NumberSelector(
        selector.NumberSelectorConfig(min=0, max=1, step=0.01, mode=selector.NumberSelectorMode.BOX)
    )

    def default(key: str, fallback: Any = vol.UNDEFINED) -> Any:
        return d.get(key, fallback)

    return vol.Schema(
        {
            vol.Required(CONF_PLAYER, default=default(CONF_PLAYER)): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="media_player")
            ),
            vol.Optional(CONF_VOLUME_PLAYERS, default=default(CONF_VOLUME_PLAYERS, [])): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="media_player", multiple=True)
            ),
            vol.Required(CONF_PRESETS, default=default(CONF_PRESETS)): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["input_select", "select"])
            ),
            vol.Required(CONF_PLAY_SCRIPT, default=default(CONF_PLAY_SCRIPT)): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="script")
            ),
            vol.Optional(CONF_PREROLL, description={"suggested_value": d.get(CONF_PREROLL)}): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["input_number", "number", "sensor"])
            ),
            vol.Required(CONF_LOGOS_DIR, default=default(CONF_LOGOS_DIR, DEFAULT_LOGOS_DIR)): selector.TextSelector(),
            vol.Optional(CONF_RADIO_FRANCE, default=default(CONF_RADIO_FRANCE, DEFAULT_RADIO_FRANCE)): selector.TextSelector(),
            vol.Required(CONF_VOLUME_MIN, default=default(CONF_VOLUME_MIN, DEFAULT_VOLUME_MIN)): volume,
            vol.Required(CONF_VOLUME_MAX, default=default(CONF_VOLUME_MAX, DEFAULT_VOLUME_MAX)): volume,
        }
    )


class HamusicConfigFlow(config_entry_oauth2_flow.AbstractOAuth2FlowHandler, domain=DOMAIN):
    """Setup form, then Spotify connection through "Reconfigure" (standard HA OAuth)."""

    DOMAIN = DOMAIN
    VERSION = 1

    @property
    def logger(self) -> logging.Logger:
        return _LOGGER

    @property
    def extra_authorize_data(self) -> dict[str, Any]:
        return {"scope": " ".join(SCOPES), "show_dialog": "true"}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="ESP32 HAMusic Display", data=user_input)
        return self.async_show_form(step_id="user", data_schema=_schema({}))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if CONF_TOKEN in self._get_reconfigure_entry().data:
            return self.async_show_menu(step_id="reconfigure", menu_options=["spotify_connect", "spotify_disconnect"])
        return await self.async_step_spotify_connect()

    async def async_step_spotify_connect(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="spotify_connect")
        return await self.async_step_pick_implementation()

    async def async_step_spotify_disconnect(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        data = {k: v for k, v in entry.data.items()
                if k not in (CONF_TOKEN, CONF_AUTH_IMPLEMENTATION, "spotify_authorized_at")}
        return self.async_update_and_abort(entry, data=data, reason="spotify_disconnected")

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self.async_step_pick_implementation()

    async def async_oauth_create_entry(self, data: dict[str, Any]) -> ConfigFlowResult:
        """Token received: store it in the existing entry (never a second entry)."""
        entry = self._get_reauth_entry() if self.source == SOURCE_REAUTH else self._get_reconfigure_entry()
        # The authorization time makes the update listener reload (a token refresh does not)
        data = {**data, "spotify_authorized_at": time.time()}
        return self.async_update_and_abort(entry, data_updates=data, reason="spotify_connected")

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return HamusicOptionsFlow()


class HamusicOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(step_id="init", data_schema=_schema(current))
