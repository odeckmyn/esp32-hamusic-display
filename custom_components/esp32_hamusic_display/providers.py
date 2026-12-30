"""External metadata sources: Radio France (FIP...), Radio Meuh, cover search (iTunes, Deezer).

The caller ties each response to the station or track that requested it: a response that
arrives after a change is ignored by the engine.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import re
import time
from typing import Any
import unicodedata

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=10)
LIVEMETA_URL = "https://api.radiofrance.fr/livemeta/pull/{id}"
RADIOMEUH_URL = "https://www.radiomeuh.com/storage/curtrack.json"
ITUNES_URL = "https://itunes.apple.com/search"
DEEZER_URL = "https://api.deezer.com/search"


@dataclass
class LiveMeta:
    """What is on air on a station, according to its dedicated source."""

    title: str
    artist: str
    cover: str
    end: float | None  # expected end (Unix timestamp), to know when to ask again


def parse_station_ids(text: str) -> dict[str, int]:
    """Parse "fip=7, france_inter=1" into {"fip": 7, "france_inter": 1}."""
    result = {}
    for part in re.split(r"[,\n;]+", text or ""):
        if "=" in part:
            key, _, value = part.partition("=")
            if value.strip().isdigit() and key.strip():
                result[key.strip()] = int(value.strip())
    return result


def pick_livemeta(data: dict[str, Any], now: float) -> LiveMeta | None:
    """Current step in the livemeta response: a track if possible, otherwise the show.

    A stale response (no current step) yields nothing: this is the case for France Inter, whose
    livemeta feed is no longer kept up to date.
    """
    steps = data.get("steps") or {}
    current = [s for s in steps.values() if isinstance(s, dict) and s.get("start", 0) <= now < s.get("end", 0)]
    if not current:
        return None
    current.sort(key=lambda s: (s.get("embedType") == "song", s.get("depth") or 0), reverse=True)
    step = current[0]
    title = str(step.get("title") or "").strip()
    if not title:
        return None
    artist = str(step.get("authors") or step.get("performers") or "").strip()
    if not artist and step.get("highlightedArtists"):
        artist = ", ".join(str(a) for a in step["highlightedArtists"])
    visual = str(step.get("visual") or "")
    return LiveMeta(
        title=title,
        artist=artist,
        cover=visual if visual.startswith(("http://", "https://")) else "",
        end=float(step["end"]) if step.get("end") else None,
    )


async def fetch_livemeta(hass: HomeAssistant, station_id: int) -> LiveMeta | None:
    session = async_get_clientsession(hass)
    async with session.get(LIVEMETA_URL.format(id=station_id), timeout=TIMEOUT) as resp:
        if resp.status != 200:
            raise aiohttp.ClientResponseError(resp.request_info, (), status=resp.status)
        data = await resp.json(content_type=None)
    return pick_livemeta(data, time.time())


# ---------------------------------------------------------------------- Radio Meuh
# Radio Meuh sends an apostrophe it cannot encode as "?": "I Don?t Wanna Be Alone"
_LOST_APOSTROPHE = re.compile(r"(?<=[A-Za-z])\?(?=[A-Za-z])")


def pick_radiomeuh(data: Any, now: float) -> LiveMeta | None:
    """Track on air according to curtrack.json, the source of the radiomeuh.com player.

    The stream's ICY title is often wrong ("Force 02 - y I"). `expire` is the number of seconds
    left in the track; a feed far past its end is no longer kept up to date and yields nothing.
    """
    track = data[0] if isinstance(data, list) and data else None
    if not isinstance(track, dict):
        return None
    title = _LOST_APOSTROPHE.sub("'", str(track.get("titre") or "").strip())
    if not title:
        return None
    try:
        expire = float(track.get("expire"))
    except (TypeError, ValueError):
        expire = None
    if expire is not None and expire < -120:
        return None
    cover = str(track.get("imgSrc") or "")
    return LiveMeta(
        title=title,
        artist=_LOST_APOSTROPHE.sub("'", str(track.get("artist") or "").strip()),
        cover=cover if cover.startswith(("http://", "https://")) else "",
        end=now + expire if expire is not None else None,
    )


async def fetch_radiomeuh(hass: HomeAssistant) -> LiveMeta | None:
    session = async_get_clientsession(hass)
    async with session.get(RADIOMEUH_URL, timeout=TIMEOUT) as resp:
        if resp.status != 200:
            raise aiohttp.ClientResponseError(resp.request_info, (), status=resp.status)
        data = await resp.json(content_type=None)
    return pick_radiomeuh(data, time.time())


# ---------------------------------------------------------------------- cover search
def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"\(.*?\)|\[.*?\]", " ", text)  # "(Kaytranada Remix)", "[Live]"
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _same(a: str, b: str) -> bool:
    """Equal once normalized, spaces aside: "10 CC" = "10cc", "R.E.M." = "REM"."""
    a, b = _norm(a).replace(" ", ""), _norm(b).replace(" ", "")
    return bool(a) and a == b


def _first_artist(artist: str) -> str:
    return re.split(r",|&| feat\.? | ft\.? | x | et ", artist, flags=re.IGNORECASE)[0].strip()


def matches(want_artist: str, want_title: str, got_artist: str, got_title: str) -> bool:
    """Does the result match the track? (main artist and start of the title)"""
    wa, ga = _norm(_first_artist(want_artist)), _norm(got_artist)
    wt, gt = _norm(want_title), _norm(got_title)
    if not wa or not wt or not ga or not gt:
        return False
    artist_ok = wa in ga or ga in wa or _same(wa, ga)
    title_ok = wt in gt or gt in wt or wt.split()[:3] == gt.split()[:3] or _same(wt, gt)
    return artist_ok and title_ok


async def search_itunes(hass: HomeAssistant, artist: str, title: str) -> str:
    session = async_get_clientsession(hass)
    params = {"term": f"{_first_artist(artist)} {title}", "media": "music", "entity": "song", "limit": "8"}
    async with session.get(ITUNES_URL, params=params, timeout=TIMEOUT) as resp:
        if resp.status != 200:
            return ""
        data = await resp.json(content_type=None)
    for item in data.get("results", []):
        art = str(item.get("artworkUrl100") or "")
        if art and matches(artist, title, str(item.get("artistName", "")), str(item.get("trackName", ""))):
            return art.replace("100x100bb", "600x600bb")
    return ""


async def search_deezer(hass: HomeAssistant, artist: str, title: str) -> str:
    session = async_get_clientsession(hass)
    params = {"q": f'artist:"{_first_artist(artist)}" track:"{title}"', "limit": "8"}
    async with session.get(DEEZER_URL, params=params, timeout=TIMEOUT) as resp:
        if resp.status != 200:
            return ""
        data = await resp.json(content_type=None)
    for item in data.get("data", []) or []:
        cover = str((item.get("album") or {}).get("cover_xl") or "")
        name = str((item.get("artist") or {}).get("name") or "")
        if cover and matches(artist, title, name, str(item.get("title", ""))):
            return cover
    return ""


class CoverSearch:
    """Track cover from artist and title, with a cache (hits and misses)."""

    MAX_ENTRIES = 500

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._cache: dict[tuple[str, str], str] = {}  # "" = nothing found
        self._pending: set[tuple[str, str]] = set()

    @staticmethod
    def key(artist: str, title: str) -> tuple[str, str]:
        return _norm(artist), _norm(title)

    def lookup(self, artist: str, title: str) -> str | None:
        """URL found, "" if nothing, None if not searched yet."""
        return self._cache.get(self.key(artist, title))

    def pending(self, artist: str, title: str) -> bool:
        """Search in progress."""
        return self.key(artist, title) in self._pending

    def request(self, artist: str, title: str, on_done) -> None:
        key = self.key(artist, title)
        if key in self._cache or key in self._pending:
            return
        self._pending.add(key)
        self.hass.async_create_background_task(self._run(key, artist, title, on_done), "hamusic cover search")

    async def _run(self, key, artist: str, title: str, on_done) -> None:
        found = ""
        try:
            for search in (search_itunes, search_deezer):
                try:
                    found = await search(self.hass, artist, title)
                except Exception as err:  # noqa: BLE001 - a failing service must not break anything
                    _LOGGER.debug("Cover search (%s): %s", search.__name__, err)
                if found:
                    break
        finally:
            self._pending.discard(key)
        if len(self._cache) >= self.MAX_ENTRIES:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = found
        _LOGGER.debug("Cover for \"%s – %s\": %s", artist, title, found or "not found")
        on_done()
