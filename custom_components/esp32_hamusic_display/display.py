"""Calcul du contrat d'affichage : ce que l'écran affiche, déjà prêt.

Fonctions pures (sans HA), testées à part. Toute la logique qui était dans le firmware
(nettoyage des métadonnées, pub, état de chargement, couleurs) est ici.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
import unicodedata

# Valeurs vides envoyées par les lecteurs pour un attribut absent
_EMPTY = {"", "none", "null", "unknown", "unavailable"}
# Nom de fichier ou adresse d'un flux, que Music Assistant met parfois en titre (« fip-hifi.aac »)
_STREAM = re.compile(r"^(https?://\S+|\S+\.(aacp?|mp3|m3u8?|pls|ogg|opus|flac))$", re.IGNORECASE)

# Palette sombre et mate pour les stations sans couleur définie (identique à l'ancien firmware)
_PALETTE = ["#2E4A62", "#5B3A6E", "#6E3A3A", "#2F5E4E", "#6B5426", "#3A4A7A", "#5E2F4F", "#36565E"]

AD_TITLE = "Volume réduit · reprise sous 45 s"


def clean(value: object) -> str:
    """Texte affichable, ou "" pour une valeur absente."""
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in _EMPTY else text


def is_stream_name(text: str) -> bool:
    """Vrai si le « titre » n'est que le nom du flux."""
    return bool(_STREAM.match(text))


def slug(name: str) -> str:
    """Identifiant stable d'une station : « Radio Meuh » -> « radio_meuh », « NTS 1 » -> « nts_1 »."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_") or "station"


def name_color(name: str) -> str:
    """Couleur stable tirée du nom (FNV-1a, comme l'ancien firmware)."""
    h = 2166136261
    for byte in name.encode():
        h = ((h ^ byte) * 16777619) & 0xFFFFFFFF
    h ^= h >> 16
    return _PALETTE[h % len(_PALETTE)]


def text_on(bg: str) -> str:
    """Noir sur fond clair, blanc sinon."""
    try:
        v = int(bg.lstrip("#"), 16)
    except ValueError:
        return "#FFFFFF"
    r, g, b = (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF
    return "#000000" if (r * 299 + g * 587 + b * 114) / 1000 > 160 else "#FFFFFF"


@dataclass
class Station:
    """Une station de la grille."""

    name: str
    bg: str = ""
    logo: str = ""               # logo 300 x 300 servi par HA, "" si aucun (ou pas encore prêt)
    badge: str = ""              # logo 120 x 120
    tile: str = ""               # case de la grille 112 x 112
    placeholder_title: str = ""  # titre d'attente diffusé pendant la pub d'entrée

    @property
    def id(self) -> str:
        return slug(self.name)

    def colors(self) -> tuple[str, str]:
        bg = self.bg or name_color(self.name)
        return bg, text_on(bg)


@dataclass
class PlayerSnapshot:
    """Ce qu'on lit dans HA à un instant donné."""

    state: str = "off"            # état du media_player
    title: str = ""
    artist: str = ""
    album: str = ""
    picture: str = ""             # entity_picture du lecteur
    duration: float | None = None
    position: float | None = None
    position_at: float | None = None  # horodatage Unix de `position`
    volume: float | None = None
    station: str = ""             # option courante de la liste des stations
    stations: list[Station] = field(default_factory=list)
    ad_volume: float | None = None  # > 0 pendant une pub d'entrée
    ad_since: float | None = None   # début de la pub (horodatage Unix)
    loading: bool = False         # lancement demandé, nouveau contenu pas encore confirmé
    error: str = ""               # dernier lancement en échec
    radio_content: bool | None = None  # le lecteur joue-t-il la station choisie ? (None = déduire de la durée)
    can_next_track: bool = False
    can_prev_track: bool = False
    can_volume: bool = True
    volume_min: float = 0.0
    volume_max: float = 1.0
    # Métadonnées venues d'une autre source (FIP…), prioritaires sur celles du lecteur
    extra_title: str = ""
    extra_artist: str = ""
    extra_cover: str = ""


AD_DURATION = 45.0
DOC_VERSION = 1


@dataclass
class NowPlaying:
    """Contrat d'affichage : contenu du document `doc` de sensor.hamusic_now (sans `v` ni `rev`)."""

    state: str
    kind: str          # "radio" ou "track"
    context: str       # ligne 1
    title: str         # ligne 2
    artist: str        # ligne 3
    status: str        # ligne d'état ("" si la barre de progression est affichée)
    live: bool         # point rouge « en direct »
    ad: bool           # pub d'entrée en cours
    ad_until: float | None
    error: str
    cover: str         # pochette plein cadre, "" si aucune (ou pas encore prête)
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
    preset: str        # identifiant de la station en cours, "" si aucune
    can: dict[str, bool]

    def content(self) -> dict:
        return asdict(self)


def build_now(snap: PlayerSnapshot) -> NowPlaying:
    """Applique les règles d'affichage à un instantané du lecteur."""
    station = snap.station
    st = next((s for s in snap.stations if s.name == station), Station(station) if station else None)

    duration = snap.duration if snap.duration and snap.duration > 0 else None
    if snap.radio_content is None:
        kind = "track" if duration else "radio"
    else:
        kind = "radio" if snap.radio_content else "track"

    playing = snap.state == "playing"
    loading = snap.loading  # décidé par le moteur : un nouveau contenu doit être confirmé
    stopped = not playing and not loading and snap.state != "buffering"
    state = "loading" if loading else snap.state

    # Titre et artiste : d'abord la source dédiée (FIP…), sinon le lecteur, nettoyés
    title = clean(snap.extra_title) or clean(snap.title)
    artist = clean(snap.extra_artist) if snap.extra_title else clean(snap.artist)
    if is_stream_name(title) or title == station:
        title = ""
    if artist == station:
        artist = ""
    if len(title) <= 3 and len(artist) <= 3:  # métadonnées parasites (« y C »)
        title = artist = ""

    ad = kind == "radio" and snap.ad_volume is not None and snap.ad_volume > 0
    # Titre d'attente diffusé pendant la pub d'entrée : ni titre, ni pochette
    placeholder = bool(st and st.placeholder_title and title == st.placeholder_title)
    if placeholder:
        title = artist = ""
    hide_meta = ad or placeholder

    if kind == "track":
        context = clean(snap.album) or "Music Assistant"
    else:
        context = station or "Radio"

    if loading:
        line2, line3 = "Chargement…", ""
    elif ad:
        line2, line3 = AD_TITLE, ""
    elif stopped:
        line2, line3 = "Arrêté", ""
    elif title:
        line2, line3 = title, artist
    else:
        line2, line3 = "Pas de titre annoncé", ""

    if loading:
        status = "Connexion au flux"
    elif snap.error and stopped:
        status = snap.error
    elif kind == "track" and not ad:
        status = ""
    elif stopped:
        status = "Arrêté · tap pour relancer"
    elif ad:
        status = "Publicité"
    else:
        status = "En direct"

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
        preset=st.id if st and radio else "",
        can={
            "play_pause": True,
            "next": radio and len(snap.stations) > 1 or (not radio and snap.can_next_track),
            "previous": radio and len(snap.stations) > 1 or (not radio and snap.can_prev_track),
            "volume": snap.can_volume and not ad,
        },
    )


def presets_items(stations: list[Station]) -> list[dict]:
    """Liste `items` du document de sensor.hamusic_presets."""
    items = []
    for s in stations:
        bg, fg = s.colors()
        items.append({"id": s.id, "name": s.name, "tile": s.tile, "bg": bg, "fg": fg})
    return items
