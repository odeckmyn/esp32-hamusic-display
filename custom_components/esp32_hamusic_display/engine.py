"""Player tracking and commands: the core of the integration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
import hashlib
import json
import logging
import time
from typing import Any

from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, ATTR_SUPPORTED_FEATURES, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, State, callback
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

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
    LOADING_TIMEOUT,
)
from .images import BADGE, LOGO, TILE, ImageStore
from .providers import CoverSearch, LiveMeta, fetch_livemeta, fetch_radiomeuh, parse_station_ids
from .spotify import SpotifyError, SpotifyLibrary
from .display import DOC_VERSION, ERROR_UNREACHABLE, NowPlaying, PlayerSnapshot, Station, build_now, presets_items

_LOGGER = logging.getLogger(__name__)

LIVE_GRACE = 120  # seconds a dedicated source's track is trusted past its expected end

LAUNCH_FAILED = ERROR_UNREACHABLE
META_WATCH = timedelta(seconds=10)  # stations.json watch
# New track whose cover is being prepared: wait up to 2 s to publish title and cover together,
# rather than showing the logo for a split second.
COVER_HOLD = 2.0


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _timestamp(value: Any) -> float | None:
    if value is None:
        return None
    if hasattr(value, "timestamp"):
        return value.timestamp()
    parsed = dt_util.parse_datetime(str(value))
    return parsed.timestamp() if parsed else None


@dataclass
class _Launch:
    """Launch in progress: what the player was playing when the request was made."""

    content_id: str
    title: str
    was_playing: bool
    interrupted: bool = False  # the player left "playing" since the request


class HamusicEngine:
    """Reads the player and the station list, publishes the two documents, runs the actions."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.settings: dict = {}  # entry settings at load time (see _reload in __init__)
        conf = {**entry.data, **entry.options}
        self.player: str = conf[CONF_PLAYER]
        self.volume_players: list[str] = conf.get(CONF_VOLUME_PLAYERS) or [self.player]
        self.presets_entity: str = conf[CONF_PRESETS]
        self.play_script: str = conf[CONF_PLAY_SCRIPT]
        self.preroll: str | None = conf.get(CONF_PREROLL) or None
        self.volume_min: float = conf.get(CONF_VOLUME_MIN, DEFAULT_VOLUME_MIN)
        self.volume_max: float = conf.get(CONF_VOLUME_MAX, DEFAULT_VOLUME_MAX)
        self.logos_dir = Path(hass.config.path(conf.get(CONF_LOGOS_DIR) or DEFAULT_LOGOS_DIR))
        self.images = ImageStore(hass, Path(hass.config.path(DOMAIN, "cache")))
        # Content of stations.json: name -> {"logo": file, "bg": ..., "placeholder_title": ...}
        self._station_meta: dict[str, dict] = {}
        # External sources
        self.radio_france = parse_station_ids(conf.get(CONF_RADIO_FRANCE, DEFAULT_RADIO_FRANCE))
        self.covers = CoverSearch(hass)
        self._live: tuple[str, LiveMeta] | None = None      # (station, metadata) from the dedicated source
        self._live_station = ""                             # station followed by the dedicated source
        self._live_cancel: CALLBACK_TYPE | None = None
        self._meta_mtime: float | None = None
        # Spotify Liked Songs (None: not connected)
        self.spotify: SpotifyLibrary | None = None
        self._like_key: tuple[str, str] | None = None
        self._reauth_started = False

        self.stations: list[Station] = []
        self.now: NowPlaying = build_now(PlayerSnapshot())
        # Published documents (JSON) and their revision
        self.now_doc = ""
        self.now_rev = 0
        self._now_content = ""
        self._published_track: tuple | None = None
        self._hold_track: tuple | None = None
        self._hold_until = 0.0
        self._hold_cancel: CALLBACK_TYPE | None = None
        self.presets_doc = ""
        self.presets_rev = ""

        self._launch: _Launch | None = None
        self._error = ""
        self._cancel_timeout: CALLBACK_TYPE | None = None
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[CALLBACK_TYPE] = []

    # ------------------------------------------------------------------ lifecycle
    @callback
    def async_start(self) -> None:
        watched = [self.player, self.presets_entity]
        if self.preroll:
            watched.append(self.preroll)
        # Mute state is read on every speaker that receives the volume
        watched += [p for p in self.volume_players if p not in watched]
        self._unsubs.append(async_track_state_change_event(self.hass, watched, self._on_change))
        self._unsubs.append(async_track_time_interval(self.hass, self._periodic, timedelta(minutes=10)))
        # The logo sync rewrites stations.json a few seconds after a list change:
        # watch its modification time rather than guess when it is done.
        self._unsubs.append(async_track_time_interval(self.hass, self._watch_meta, META_WATCH))
        self._refresh()
        self.hass.async_create_background_task(self._load_station_meta(), f"{DOMAIN} stations")

    @callback
    def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._end_launch()
        self._stop_live()
        if self._hold_cancel:
            self._hold_cancel()
            self._hold_cancel = None

    @callback
    def add_listener(self, update: Callable[[], None]) -> CALLBACK_TYPE:
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    # ------------------------------------------------------------------ reading HA
    def _get(self, entity_id: str | None) -> State | None:
        return self.hass.states.get(entity_id) if entity_id else None

    def _attr(self, entity_id: str | None, name: str) -> Any:
        state = self._get(entity_id)
        return state.attributes.get(name) if state else None

    def _state(self, entity_id: str | None) -> str:
        state = self._get(entity_id)
        if state is None or state.state == STATE_UNKNOWN:
            return ""
        return state.state

    def _read_stations(self) -> list[Station]:
        names = self._attr(self.presets_entity, "options") or []
        stations = []
        for name in names:
            meta = self._station_meta.get(name, {})
            st = Station(name, bg=str(meta.get("bg") or ""), placeholder_title=str(meta.get("placeholder_title") or ""))
            logo_file = meta.get("logo")
            if logo_file:
                bg = st.colors()[0]
                source = self.logos_dir / Path(str(logo_file)).name
                st.logo = self._station_image(source, LOGO, bg)
                st.badge = self._station_image(source, BADGE, bg)
                st.tile = self._station_image(source, TILE, bg)
            stations.append(st)
        return stations

    def _station_image(self, source: Path, size: int, bg: str) -> str:
        """URL of a ready logo, or "" (preparation started, the document will be republished)."""
        key = (str(source), size, bg, self._meta_mtime)
        url = self.images.lookup(key)
        if url is None:
            self.images.request(key, lambda: self.images.make_logo(source, size, bg), self._refresh_soon)
        return url or ""

    # ------------------------------------------------------------------ stations.json (current logo sync)
    async def _load_station_meta(self) -> None:
        """Read stations.json and republish if its content or date changed. The file is small
        and read every META_WATCH: comparing the date alone missed a rewrite caught half-way
        at startup (the display kept fallback colors until the next reload)."""
        path = self.logos_dir / "stations.json"

        def _read() -> tuple[float | None, dict] | None:
            try:
                mtime = path.stat().st_mtime
                data = json.loads(path.read_text(encoding="utf-8"))
            except OSError:
                return None, {}
            except ValueError:
                return None  # file being written or invalid: keep the known version
            return mtime, {s["name"]: s for s in data.get("stations", []) if isinstance(s, dict) and s.get("name")}

        result = await self.hass.async_add_executor_job(_read)
        if result is None:
            return
        mtime, meta = result
        if mtime != self._meta_mtime or meta != self._station_meta:
            self._meta_mtime, self._station_meta = mtime, meta
            self._refresh()

    async def _watch_meta(self, _now: Any) -> None:
        await self._load_station_meta()

    async def _periodic(self, _now: Any) -> None:
        await self._load_station_meta()
        keep = {url.rsplit("/", 1)[-1] for url in (self.now.cover, self.now.logo, self.now.badge) if url}
        keep |= {url.rsplit("/", 1)[-1] for s in self.stations for url in (s.logo, s.badge, s.tile) if url}
        await self.images.async_prune(keep)

    def snapshot(self) -> PlayerSnapshot:
        player = self._get(self.player)
        state = self._state(self.player) or "off"
        features = int(self._attr(self.player, ATTR_SUPPORTED_FEATURES) or 0)
        preroll = self._get(self.preroll)
        ad_volume = _float(preroll.state) if preroll else None
        return PlayerSnapshot(
            state=state,
            title=self._attr(self.player, "media_title") or "",
            artist=self._attr(self.player, "media_artist") or "",
            album=self._attr(self.player, "media_album_name") or "",
            picture=self._attr(self.player, "entity_picture") or "",
            duration=_float(self._attr(self.player, "media_duration")),
            position=_float(self._attr(self.player, "media_position")),
            position_at=_timestamp(self._attr(self.player, "media_position_updated_at")),
            volume=_float(self._attr(self.player, "volume_level")),
            station=self._state(self.presets_entity),
            stations=self.stations,
            ad_volume=ad_volume,
            ad_since=preroll.last_changed.timestamp() if preroll and ad_volume else None,
            loading=self._launch is not None,
            error=self._error,
            can_next_track=bool(features & MediaPlayerEntityFeature.NEXT_TRACK),
            can_prev_track=bool(features & MediaPlayerEntityFeature.PREVIOUS_TRACK),
            can_volume=player is not None and bool(features & MediaPlayerEntityFeature.VOLUME_SET),
            can_mute=player is not None and bool(features & MediaPlayerEntityFeature.VOLUME_MUTE),
            muted=self._muted(),
            volume_min=self.volume_min,
            volume_max=self.volume_max,
            **self._live_fields(),
        )

    def _live_fields(self) -> dict[str, str]:
        """Metadata from the dedicated source, only if it concerns the current station.

        Metadata long past its end is dropped: it comes from an earlier visit to the station,
        kept until the first answer of the new one.
        """
        station = self._state(self.presets_entity)
        if self._live is None or self._live[0] != station:
            return {}
        meta = self._live[1]
        if meta.end is not None and time.time() > meta.end + LIVE_GRACE:
            return {}
        return {"extra_title": meta.title, "extra_artist": meta.artist, "extra_cover": meta.cover}

    # ------------------------------------------------------------------ computing and publishing
    @callback
    def _on_change(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        if entity_id == self.player:
            self._check_launch()
        elif entity_id == self.presets_entity:
            # List changed: the logo sync will rewrite stations.json, read it again
            self.hass.async_create_background_task(self._load_station_meta(), f"{DOMAIN} stations")
        self._refresh()

    @callback
    def _refresh_soon(self) -> None:
        """Refresh on the next loop turn. Background tasks start eagerly: a search or image that
        ends without waiting would otherwise refresh inside the refresh that requested it."""
        self.hass.loop.call_soon(self._refresh)

    @callback
    def _refresh(self, force: bool = False) -> None:
        """Recompute and publish. `force` publishes a new revision even if nothing changed:
        the display then drops what it showed ahead of HA (a like that failed)."""
        self.stations = self._read_stations()
        items = json.dumps(presets_items(self.stations), ensure_ascii=False, separators=(",", ":"))
        rev = hashlib.sha1(items.encode()).hexdigest()[:10]
        changed = False
        if rev != self.presets_rev:
            self.presets_rev = rev
            self.presets_doc = f'{{"v":{DOC_VERSION},"rev":"{rev}","items":{items}}}'
            changed = True

        self._follow_live()
        snap = self.snapshot()
        self.now = build_now(snap)
        # Search by artist and title (iTunes, then Deezer) when there is no cover, and on a radio
        # whose picture comes from the player: Music Assistant often shows the station artwork
        # there (SomaFM...), which would hide the track cover. The player's picture stays the
        # fallback when nothing is found. A dedicated source's cover (Radio France, Radio Meuh) is
        # kept, unless it could not be loaded: then it is searched for like any other.
        extra_cover = snap.extra_cover.strip()
        if extra_cover and self.images.failed(("cover", extra_cover)):
            extra_cover = ""
            self.now.cover = snap.picture.strip()
        searchable = self._cover_allowed() and (
            not self.now.cover or (self.now.kind == "radio" and not extra_cover)
        )
        cover_pending = False
        if searchable:
            artist, title = self.now.artist, self.now.title
            found = self.covers.lookup(artist, title)
            if found is None:
                self.covers.request(artist, title, self._refresh_soon)
                self.now.cover = ""  # do not fetch the player's picture before knowing
            elif found:
                self.now.cover = found
            cover_pending = found is None or self.covers.pending(artist, title)
        self._apply_like()
        # Cover: published only once it is ready; the logo stays on screen meanwhile
        if self.now.cover:
            source = self.now.cover
            key = ("cover", source)
            ready = self.images.lookup(key)
            if ready is None:
                self.images.request(key, lambda: self.images.make_cover(source), self._refresh_soon)
                cover_pending = cover_pending or self.images.pending(key)
            self.now.cover = ready or ""
        content = json.dumps(self.now.content(), ensure_ascii=False, separators=(",", ":"))
        if force or (content != self._now_content and not self._hold_for_cover(cover_pending)):
            self._published_track = self._track()
            self._now_content = content
            self.now_rev += 1
            self.now_doc = json.dumps(
                {"v": DOC_VERSION, "rev": self.now_rev, **self.now.content()}, ensure_ascii=False, separators=(",", ":")
            )
            changed = True

        if changed:
            for update in list(self._listeners):
                update()

    def _track(self) -> tuple:
        return (self.now.state, self.now.context, self.now.title, self.now.artist)

    def _hold_for_cover(self, cover_pending: bool) -> bool:
        """True while it is better to keep the published document: new track, cover about to be ready."""
        track = self._track()
        if (
            not self.now_doc  # first document: published right away
            or self.now.state != "playing"
            or not cover_pending
            or track == self._published_track
        ):
            self._hold_track = None
            return False
        now = self.hass.loop.time()
        if track != self._hold_track:
            self._hold_track, self._hold_until = track, now + COVER_HOLD
            if self._hold_cancel:
                self._hold_cancel()
            self._hold_cancel = async_call_later(self.hass, COVER_HOLD, self._hold_expired)
        return now < self._hold_until

    @callback
    def _hold_expired(self, _now: Any) -> None:
        self._hold_cancel = None
        self._refresh()

    def _apply_like(self) -> None:
        """Heart state for the track on air: looked up on Spotify when the track starts."""
        lib = self.spotify
        now = self.now
        if lib is None or now.ad or not now.artist or not now.title or now.state not in ("playing", "buffering", "paused"):
            self._like_key = None
            return
        key = lib.key(now.artist, now.title)
        if key != self._like_key:
            self._like_key = key
            hint = str(self._attr(self.player, "media_content_id") or "")
            lib.request(now.artist, now.title, self._refresh_soon, hint=hint)
        self._check_spotify_auth()
        liked = lib.liked(now.artist, now.title)
        if liked is not None and not lib.auth_failed:
            now.can["like"] = True
            now.liked = liked

    def _check_spotify_auth(self) -> None:
        """Token refused: ask the user to connect again (once)."""
        if self.spotify and self.spotify.auth_failed and not self._reauth_started:
            self._reauth_started = True
            _LOGGER.warning("Spotify no longer accepts the authorization: reconnect it in the integration")
            self.entry.async_start_reauth(self.hass)

    def _cover_allowed(self) -> bool:
        """An identified track is playing, not an ad: a cover search makes sense."""
        now = self.now
        return now.state in ("playing", "buffering") and not now.ad and bool(now.artist) and bool(now.title)

    # ------------------------------------------------------------------ dedicated source (Radio France, Radio Meuh)
    def _live_source(self, station: str) -> Callable[[], Awaitable[LiveMeta | None]] | None:
        """Fetcher of the station's dedicated source, None if it has none."""
        station_id = Station(station).id
        if station_id in self.radio_france:
            rf_id = self.radio_france[station_id]
            return lambda: fetch_livemeta(self.hass, rf_id)
        if station_id.replace("_", "") == "radiomeuh":
            return lambda: fetch_radiomeuh(self.hass)
        return None

    @callback
    def _follow_live(self) -> None:
        """Follows the current station if it has a dedicated source and the player is playing."""
        station = self._state(self.presets_entity)
        active = self._state(self.player) in ("playing", "buffering") or self._launch is not None
        fetch = self._live_source(station) if station and active else None
        target = station if fetch is not None else ""
        if target == self._live_station:
            return
        self._stop_live()
        self._live_station = target
        if fetch is not None:
            self.hass.async_create_background_task(self._poll_live(station, fetch), "hamusic livemeta")

    @callback
    def _stop_live(self) -> None:
        if self._live_cancel:
            self._live_cancel()
            self._live_cancel = None
        self._live_station = ""

    async def _poll_live(self, station: str, fetch: Callable[[], Awaitable[LiveMeta | None]]) -> None:
        delay = 60.0
        try:
            meta = await fetch()
        except Exception as err:  # noqa: BLE001 - network or unexpected response: retry later
            _LOGGER.debug("dedicated source for %s: %s", station, err)
            meta = None
        else:
            if meta is not None and meta.end:
                # Ask again right after the expected end of the track
                delay = min(90.0, max(10.0, meta.end - time.time() + 3))
        if self._live_station != station:
            return  # late response: the station changed in the meantime
        if meta is not None:
            self._live = (station, meta)
        elif self._live and self._live[0] == station:
            self._live = None
        @callback
        def _again(_now: Any) -> None:
            self.hass.async_create_background_task(self._poll_live(station, fetch), "hamusic livemeta")

        self._live_cancel = async_call_later(self.hass, delay, _again)
        self._refresh()

    # ------------------------------------------------------------------ starting a station
    @callback
    def _start_launch(self) -> None:
        self._end_launch()
        self._error = ""
        self._launch = _Launch(
            content_id=str(self._attr(self.player, "media_content_id") or ""),
            title=str(self._attr(self.player, "media_title") or ""),
            was_playing=self._state(self.player) == "playing",
        )
        self._cancel_timeout = async_call_later(self.hass, LOADING_TIMEOUT, self._launch_timeout)

    @callback
    def _end_launch(self) -> None:
        self._launch = None
        if self._cancel_timeout:
            self._cancel_timeout()
            self._cancel_timeout = None

    @callback
    def _check_launch(self) -> None:
        """The launch is confirmed when the player plays new content, or plays again after
        a stop or buffering (some players expose neither content id nor title)."""
        launch = self._launch
        if launch is None:
            return
        if self._state(self.player) != "playing":
            launch.interrupted = True
            return
        content_id = str(self._attr(self.player, "media_content_id") or "")
        title = str(self._attr(self.player, "media_title") or "")
        if (not launch.was_playing or launch.interrupted
                or content_id != launch.content_id or title != launch.title):
            self._end_launch()

    @callback
    def _launch_timeout(self, _now: Any) -> None:
        self._cancel_timeout = None
        self._launch = None
        if self._state(self.player) != "playing":
            self._error = LAUNCH_FAILED
            _LOGGER.warning("Launching \"%s\": no response after %.0f s", self._state(self.presets_entity),
                            LOADING_TIMEOUT)
        self._refresh()

    # ------------------------------------------------------------------ actions
    async def _call(self, domain: str, service: str, data: dict) -> None:
        _LOGGER.debug("Action %s.%s %s", domain, service, data)
        await self.hass.services.async_call(domain, service, data, blocking=True)

    async def _launch_selected(self) -> None:
        self._start_launch()
        self._refresh()
        await self._call("script", "turn_on", {ATTR_ENTITY_ID: self.play_script})

    async def play_pause(self) -> None:
        state = self._state(self.player)
        if self._launch is not None:
            self._end_launch()
            await self._call("media_player", "media_stop", {ATTR_ENTITY_ID: self.player})
        elif self.now.kind == "track" and state == "playing":
            await self._call("media_player", "media_pause", {ATTR_ENTITY_ID: self.player})
        elif self.now.kind == "track" and state == "paused":
            await self._call("media_player", "media_play", {ATTR_ENTITY_ID: self.player})
        elif state in ("playing", "buffering"):
            await self._call("media_player", "media_stop", {ATTR_ENTITY_ID: self.player})
        else:
            await self._launch_selected()
            return
        self._refresh()

    async def step(self, direction: int) -> None:
        if self.now.kind == "track":
            service = "media_next_track" if direction > 0 else "media_previous_track"
            await self._call("media_player", service, {ATTR_ENTITY_ID: self.player})
            return
        service = "select_next" if direction > 0 else "select_previous"
        domain = self.presets_entity.split(".", 1)[0]
        await self._call(domain, service, {ATTR_ENTITY_ID: self.presets_entity, "cycle": True})
        await self._launch_selected()

    async def play_preset(self, preset_id: str) -> None:
        station = next((s for s in self.stations if s.id == preset_id), None)
        if station is None:
            _LOGGER.warning("Unknown station \"%s\"", preset_id)
            return
        domain = self.presets_entity.split(".", 1)[0]
        await self._call(domain, "select_option", {ATTR_ENTITY_ID: self.presets_entity, "option": station.name})
        await self._launch_selected()

    async def toggle_like(self) -> None:
        """Adds the track on air to the Spotify Liked Songs, or removes it."""
        if self.spotify is None or not self.now.can.get("like"):
            _LOGGER.debug("toggle_like: nothing to like")
            self._refresh(force=True)
            return
        try:
            await self.spotify.toggle(self.now.artist, self.now.title)
        except SpotifyError as err:
            _LOGGER.warning("Spotify like: %s", err)
            self._check_spotify_auth()
        self._refresh(force=True)

    def _muted(self) -> bool:
        """Sound cut on every speaker that receives the volume."""
        return all(bool(self._attr(p, "is_volume_muted")) for p in self.volume_players)

    async def set_volume(self, level: float) -> None:
        level = max(self.volume_min, min(self.volume_max, level))
        await self._call(
            "media_player", "volume_set", {ATTR_ENTITY_ID: self.volume_players, "volume_level": round(level, 2)}
        )
        if self._muted():
            # Moving the volume means wanting to hear it
            await self.set_muted(False)

    async def set_muted(self, muted: bool) -> None:
        await self._call(
            "media_player", "volume_mute", {ATTR_ENTITY_ID: self.volume_players, "is_volume_muted": muted}
        )

    async def toggle_mute(self) -> None:
        """Cuts the sound, or brings it back. Republishes so the display drops a guess that failed."""
        try:
            await self.set_muted(not self._muted())
        finally:
            self._refresh(force=True)
