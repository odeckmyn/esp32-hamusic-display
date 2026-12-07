"""Spotify "Liked Songs": find the track on air, tell whether it is liked, like/unlike it.

Uses only the generic library endpoints of the Web API (PUT/DELETE /me/library,
GET /me/library/contains): since February 2026 the per-type ones (/me/tracks...) answer
403 to Development Mode apps. Needs the user-library-read and user-library-modify scopes.

The access token comes from a callable, so this module does not know about OAuth.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import logging
import re
import time
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .providers import TIMEOUT, _first_artist, _norm, matches

_LOGGER = logging.getLogger(__name__)

API_URL = "https://api.spotify.com/v1"
AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
SCOPES = ["user-library-read", "user-library-modify"]

_URI_RE = re.compile(r"spotify[^:/]*:(?://)?track[:/]([A-Za-z0-9]{22})")


class SpotifyError(Exception):
    """A Spotify call failed (network, quota, refusal)."""


class SpotifyAuthError(SpotifyError):
    """The token is no longer accepted: the user has to connect Spotify again."""


def track_uri_from(content_id: str) -> str:
    """spotify:track:<id> if the player plays a Spotify track (spotify:track:..., spotify://track/...)."""
    found = _URI_RE.search(content_id or "")
    return f"spotify:track:{found.group(1)}" if found else ""


def _base_title(title: str) -> str:
    """"Song - Remastered 2011" -> "Song" (Spotify's way of naming versions)."""
    return title.split(" - ")[0]


def _is_live(title: str) -> bool:
    return bool(re.search(r"\blive\b", title, re.IGNORECASE))


def _query_title(title: str) -> str:
    return re.sub(r"\(.*?\)|\[.*?\]", " ", _base_title(title)).strip() or title


def pick_track(artist: str, title: str, items: list[dict[str, Any]]) -> str:
    """URI of the best search result for this track, "" if none matches.

    A result must match the main artist and the title. Among those, the exact title wins,
    and a live version only when the wanted title says so.
    """
    want_title = _norm(_base_title(title))
    want_artist = _norm(_first_artist(artist))
    wants_live = _is_live(title)
    best, best_score = "", None
    for rank, item in enumerate(items or []):
        if not isinstance(item, dict) or not str(item.get("uri", "")).startswith("spotify:track:"):
            continue
        name = str(item.get("name") or "")
        names = [str(a.get("name") or "") for a in item.get("artists") or [] if isinstance(a, dict)]
        if not any(matches(artist, _base_title(title), n, _base_title(name)) for n in names):
            continue
        score = 0
        if _norm(name) == _norm(title):
            score += 5
        elif _norm(_base_title(name)) == want_title:
            score += 4
        if any(_norm(n) == want_artist for n in names):
            score += 2
        if _is_live(name) and not wants_live:
            score -= 3
        score -= rank * 0.1  # Spotify's own order breaks ties
        if best_score is None or score > best_score:
            best, best_score = item["uri"], score
    return best


class SpotifyLibrary:
    """Track URI and liked state per track (artist, title), with a cache of the searches."""

    MAX_ENTRIES = 500

    def __init__(self, hass: HomeAssistant, get_token: Callable[[], Awaitable[str]]) -> None:
        self.hass = hass
        self._get_token = get_token
        self._uris: dict[tuple[str, str], str] = {}  # "" = not on Spotify
        self._liked: dict[str, bool] = {}
        self._pending: set[tuple[str, str]] = set()
        self._backoff_until = 0.0
        self._last_error: list[str] | None = None
        self.auth_failed = False

    @staticmethod
    def key(artist: str, title: str) -> tuple[str, str]:
        return _norm(artist), _norm(title)

    def uri(self, artist: str, title: str) -> str | None:
        """Track URI, "" if not on Spotify, None if not searched yet."""
        return self._uris.get(self.key(artist, title))

    def liked(self, artist: str, title: str) -> bool | None:
        """Liked or not; None when unknown (not found, not checked yet, error)."""
        uri = self.uri(artist, title)
        return self._liked.get(uri) if uri else None

    def pending(self, artist: str, title: str) -> bool:
        return self.key(artist, title) in self._pending

    def request(self, artist: str, title: str, on_done: Callable[[], None], hint: str = "") -> None:
        """Find the track (unless known) and read its liked state again, in the background.

        Called when the track starts: the state may have changed elsewhere (phone, computer).
        `hint` is the player's content id, used as is when it is a Spotify track.
        """
        key = self.key(artist, title)
        if key in self._pending or not key[0] or not key[1]:
            return
        hinted = track_uri_from(hint)
        if hinted:
            self._store_uri(key, hinted)
        self._pending.add(key)
        self.hass.async_create_background_task(self._run(key, artist, title, on_done), "hamusic spotify like")

    async def _run(self, key: tuple[str, str], artist: str, title: str, on_done) -> None:
        try:
            uri = self._uris.get(key)
            if uri is None:
                uri = await self._search(artist, title)
                self._store_uri(key, uri)
                _LOGGER.debug("Spotify track for \"%s – %s\": %s", artist, title, uri or "not found")
            if uri:
                data = await self._api("GET", "/me/library/contains", {"uris": uri})
                if isinstance(data, list) and data:
                    self._liked[uri] = bool(data[0])
        except SpotifyError as err:
            # Each new kind of failure once in the log, the repeats in debug
            message = str(err).split(":", 2)[:2]
            if message != self._last_error:
                self._last_error = message
                _LOGGER.warning("Spotify (%s – %s): %s", artist, title, err)
            else:
                _LOGGER.debug("Spotify (%s – %s): %s", artist, title, err)
        except Exception as err:  # noqa: BLE001 - a failing service must not break anything
            _LOGGER.debug("Spotify (%s – %s): %s", artist, title, err)
        finally:
            self._pending.discard(key)
        on_done()

    async def toggle(self, artist: str, title: str) -> bool:
        """Like the track, or unlike it if it is liked. Returns the new state.

        Raises SpotifyError (SpotifyAuthError if the user has to reconnect).
        """
        uri = self.uri(artist, title)
        if not uri:
            raise SpotifyError("track not found on Spotify")
        liked = self._liked.get(uri)
        if liked is None:
            data = await self._api("GET", "/me/library/contains", {"uris": uri})
            liked = bool(data[0]) if isinstance(data, list) and data else False
        await self._api("DELETE" if liked else "PUT", "/me/library", {"uris": uri})
        self._liked[uri] = not liked
        _LOGGER.debug("Spotify %s: %s", "unliked" if liked else "liked", uri)
        return not liked

    def _store_uri(self, key: tuple[str, str], uri: str) -> None:
        if key not in self._uris and len(self._uris) >= self.MAX_ENTRIES:
            old = self._uris.pop(next(iter(self._uris)))
            self._liked.pop(old, None)
        self._uris[key] = uri

    async def _search(self, artist: str, title: str) -> str:
        first = _first_artist(artist)
        # market=from_token needs the user-read-private scope (403 "Insufficient client scope"):
        # use HA's country instead.
        market = {"market": self.hass.config.country} if self.hass.config.country else {}
        for query in (f"track:{_query_title(title)} artist:{first}", f"{first} {_query_title(title)}"):
            data = await self._api("GET", "/search", {"q": query, "type": "track", "limit": "10", **market})
            items = ((data or {}).get("tracks") or {}).get("items") or []
            found = pick_track(artist, title, items)
            if found:
                return found
        return ""

    async def _api(self, method: str, path: str, params: dict[str, str]) -> Any:
        if time.monotonic() < self._backoff_until:
            raise SpotifyError("rate limited")
        try:
            token = await self._get_token()
        except Exception as err:
            self.auth_failed = True
            raise SpotifyAuthError(f"no token: {err}") from err
        session = async_get_clientsession(self.hass)
        headers = {"Authorization": f"Bearer {token}"}
        try:
            async with session.request(method, API_URL + path, params=params, headers=headers, timeout=TIMEOUT) as resp:
                if resp.status == 401:
                    self.auth_failed = True
                    raise SpotifyAuthError(f"{method} {path}: 401")
                if resp.status == 429:
                    try:
                        wait = float(resp.headers.get("Retry-After", "60"))
                    except ValueError:
                        wait = 60.0
                    self._backoff_until = time.monotonic() + min(max(wait, 1.0), 3600.0)
                    raise SpotifyError(f"{method} {path}: 429, retry in {wait:.0f} s")
                if resp.status >= 400:
                    raise SpotifyError(f"{method} {path}: {resp.status} {(await resp.text())[:200]}")
                self.auth_failed = False
                if method != "GET":
                    return None
                return await resp.json(content_type=None)
        except aiohttp.ClientError as err:
            raise SpotifyError(f"{method} {path}: {err}") from err
