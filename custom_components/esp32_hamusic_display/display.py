"""Display contract computation: what the display shows, ready to use.

Pure functions (no HA), tested separately. All the logic that used to live in the firmware
(metadata cleanup, ads, loading state, colors) is here.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
import unicodedata

# Empty values sent by players for a missing attribute
_EMPTY = {"", "none", "null", "unknown", "unavailable"}
# Stream file name or URL, which Music Assistant sometimes puts in the title ("fip-hifi.aac")
_STREAM = re.compile(r"^(https?://\S+|\S+\.(aacp?|mp3|m3u8?|pls|ogg|opus|flac))$", re.IGNORECASE)

# Dark, muted palette for stations without a defined color (same as the old firmware)
_PALETTE = ["#2E4A62", "#5B3A6E", "#6E3A3A", "#2F5E4E", "#6B5426", "#3A4A7A", "#5E2F4F", "#36565E"]

# Contract v2 codes. The display translates them; the integration sends no human text of its own.
HINT_LOADING = "loading"      # line 2 while a new station is confirmed
HINT_AD = "ad"                # pre-roll ad: volume lowered, back within ad_until
HINT_STOPPED = "stopped"
HINT_NO_TITLE = "no_title"    # radio playing without announced metadata
STATUS_LOADING = "loading"
STATUS_ERROR = "error"        # see `error`
STATUS_STOPPED = "stopped"    # tap to restart
STATUS_AD = "ad"
STATUS_LIVE = "live"
ERROR_UNREACHABLE = "unreachable"


def clean(value: object) -> str:
    """Displayable text, or "" for a missing value."""
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in _EMPTY else text


def is_stream_name(text: str) -> bool:
    """True if the "title" is just the stream name."""
    return bool(_STREAM.match(text))


def slug(name: str) -> str:
    """Stable station id: "Radio Meuh" -> "radio_meuh", "NTS 1" -> "nts_1"."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_") or "station"


def name_color(name: str) -> str:
    """Stable color derived from the name (FNV-1a, like the old firmware)."""
    h = 2166136261
    for byte in name.encode():
        h = ((h ^ byte) * 16777619) & 0xFFFFFFFF
    h ^= h >> 16
    return _PALETTE[h % len(_PALETTE)]


def text_on(bg: str) -> str:
    """Black on a light background, white otherwise."""
    try:
        v = int(bg.lstrip("#"), 16)
    except ValueError:
        return "#FFFFFF"
    r, g, b = (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF
    return "#000000" if (r * 299 + g * 587 + b * 114) / 1000 > 160 else "#FFFFFF"


@dataclass
class Station:
    """A station of the grid."""

    name: str
    bg: str = ""
    logo: str = ""               # 300 x 300 logo served by HA, "" if none (or not ready yet)
    badge: str = ""              # logo 120 x 120
    tile: str = ""               # 112 x 112 grid tile
    placeholder_title: str = ""  # placeholder title broadcast during the pre-roll ad

    @property
    def id(self) -> str:
        return slug(self.name)

    def colors(self) -> tuple[str, str]:
        bg = self.bg or name_color(self.name)
        return bg, text_on(bg)


@dataclass
class PlayerSnapshot:
    """What is read from HA at a given moment."""

    state: str = "off"            # media_player state
    title: str = ""
    artist: str = ""
    album: str = ""
    picture: str = ""             # player's entity_picture
    duration: float | None = None
    position: float | None = None
    position_at: float | None = None  # Unix timestamp of `position`
    volume: float | None = None
    station: str = ""             # current option of the station list
    stations: list[Station] = field(default_factory=list)
    ad_volume: float | None = None  # > 0 during a pre-roll ad
    ad_since: float | None = None   # ad start (Unix timestamp)
    loading: bool = False         # launch requested, new content not confirmed yet
    error: str = ""               # last launch failed
    radio_content: bool | None = None  # is the player playing the selected station? (None = infer from duration)
    can_next_track: bool = False
    can_prev_track: bool = False
    can_volume: bool = True
    can_mute: bool = False
    muted: bool = False           # sound cut (media_player is_volume_muted)
    volume_min: float = 0.0
    volume_max: float = 1.0
    # Metadata from another source (FIP...), takes precedence over the player's
    extra_title: str = ""
    extra_artist: str = ""
    extra_cover: str = ""


AD_DURATION = 45.0
DOC_VERSION = 2


@dataclass
class NowPlaying:
    """Display contract: content of the `doc` document of sensor.hamusic_now (without `v` or `rev`)."""

    state: str
    kind: str          # "radio" or "track"
    context: str       # line 1
    title: str         # line 2: real title only, "" when none
    artist: str        # line 3: real artist only
    hint: str          # HINT_* code shown on line 2 instead of the title, "" to show the title
    status: str        # STATUS_* code, "" when the progress bar is shown
    live: bool         # red "live" dot
    ad: bool           # pre-roll ad in progress
    ad_until: float | None
    error: str
    cover: str         # full-frame cover, "" if none (or not ready yet)
    logo: str
    badge: str
    bg: str
    fg: str
    duration: float | None
    position: float | None
    position_at: float | None
    volume: float | None
    volume_min: float
    volume_max: float
    preset: str        # id of the current station, "" if none
    can: dict[str, bool]   # "like": heart shown (Spotify connected, track found on Spotify)
    liked: bool = False    # in the Spotify Liked Songs (meaningful when can["like"])
    muted: bool = False    # sound cut: the display shows it explicitly

    def content(self) -> dict:
        return asdict(self)


def build_now(snap: PlayerSnapshot) -> NowPlaying:
    """Applies the display rules to a player snapshot."""
    station = snap.station
    st = next((s for s in snap.stations if s.name == station), Station(station) if station else None)

    duration = snap.duration if snap.duration and snap.duration > 0 else None
    if snap.radio_content is None:
        kind = "track" if duration else "radio"
    else:
        kind = "radio" if snap.radio_content else "track"

    playing = snap.state == "playing"
    loading = snap.loading  # decided by the engine: new content must be confirmed
    stopped = not playing and not loading and snap.state != "buffering"
    state = "loading" if loading else snap.state

    # Title and artist: the dedicated source (FIP...) first, otherwise the player, cleaned up
    title = clean(snap.extra_title) or clean(snap.title)
    artist = clean(snap.extra_artist) if snap.extra_title else clean(snap.artist)
    if is_stream_name(title) or title == station:
        title = ""
    if artist == station:
        artist = ""
    if len(title) <= 3 and len(artist) <= 3:  # junk metadata ("y C")
        title = artist = ""

    ad = kind == "radio" and snap.ad_volume is not None and snap.ad_volume > 0
    # Placeholder title broadcast during the pre-roll ad: no title, no cover
    placeholder = bool(st and st.placeholder_title and title == st.placeholder_title)
    if placeholder:
        title = artist = ""
    hide_meta = ad or placeholder

    if kind == "track":
        context = clean(snap.album) or "Music Assistant"
    else:
        context = station or "Radio"

    if loading:
        hint = HINT_LOADING
    elif ad:
        hint = HINT_AD
    elif stopped:
        hint = HINT_STOPPED
    elif title:
        hint = ""
    else:
        hint = HINT_NO_TITLE
    line2, line3 = (title, artist) if not hint else ("", "")

    if loading:
        status = STATUS_LOADING
    elif snap.error and stopped:
        status = STATUS_ERROR
    elif kind == "track" and not ad:
        status = ""
    elif stopped:
        status = STATUS_STOPPED
    elif ad:
        status = STATUS_AD
    else:
        status = STATUS_LIVE

    cover = ""
    if not hide_meta and not loading and not stopped:
        cover = clean(snap.extra_cover) or clean(snap.picture)

    bg, fg = st.colors() if st else ("#333333", "#FFFFFF")
    logo = st.logo if st else ""
    radio = kind == "radio"
    ad_until = snap.ad_since + AD_DURATION if ad and snap.ad_since is not None else None

    return NowPlaying(
        state=state,
        kind=kind,
        context=context,
        title=line2,
        artist=line3,
        hint=hint,
        status=status,
        live=playing and radio and not ad and not loading,
        ad=ad,
        ad_until=ad_until,
        error=snap.error if stopped else "",
        cover=cover,
        logo=logo,
        badge=st.badge if st else "",
        bg=bg,
        fg=fg,
        duration=duration,
        position=snap.position if duration else None,
        position_at=snap.position_at if duration else None,
        volume=snap.volume,
        volume_min=snap.volume_min,
        volume_max=snap.volume_max,
        muted=snap.muted,
        preset=st.id if st and radio else "",
        can={
            "play_pause": True,
            "next": radio and len(snap.stations) > 1 or (not radio and snap.can_next_track),
            "previous": radio and len(snap.stations) > 1 or (not radio and snap.can_prev_track),
            "volume": snap.can_volume and not ad,
            "mute": snap.can_mute,
            "like": False,  # set by the engine (Spotify)
        },
    )


def presets_items(stations: list[Station]) -> list[dict]:
    """`items` list of the sensor.hamusic_presets document."""
    items = []
    for s in stations:
        bg, fg = s.colors()
        items.append({"id": s.id, "name": s.name, "tile": s.tile, "bg": bg, "fg": fg})
    return items
