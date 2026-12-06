"""Vue HTTP qui sert les images préparées, sans authentification (l'ESP32 n'a pas de jeton).

Elle ne sert que des fichiers du cache dont le nom est un hachage : rien à énumérer, aucune adresse
fixe du type « pochette actuelle », et aucune requête ne déclenche de téléchargement vers l'extérieur.
"""

from __future__ import annotations

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN

CONTENT_TYPES = {"jpg": "image/jpeg", "png": "image/png"}


class ImageView(HomeAssistantView):
    url = f"/api/{DOMAIN}/img/{{name}}"
    name = f"api:{DOMAIN}:img"
    requires_auth = False

    async def get(self, request: web.Request, name: str) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        store = next((e.runtime_data.images for e in hass.config_entries.async_loaded_entries(DOMAIN)), None)
        path = store.path_for(name) if store else None
        if path is None:
            return web.Response(status=404)
        try:
            data = await hass.async_add_executor_job(path.read_bytes)
        except FileNotFoundError:
            return web.Response(status=404)
        return web.Response(
            body=data,
            content_type=CONTENT_TYPES[name.rsplit(".", 1)[1]],
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )
