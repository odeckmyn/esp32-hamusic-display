"""Images préparées pour l'écran : téléchargement, mise au format, cache sur disque.

Chaque image est servie à la taille exacte de son emplacement, sous une adresse qui contient le
hachage de ses octets : `/api/esp32_hamusic_display/img/<hash>.<ext>`. L'adresse est donc immuable,
et impossible à deviner sans connaître le contenu. La vue HTTP ne sert que des fichiers déjà prêts.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import hashlib
import io
import logging
import os
from pathlib import Path
import re
import tempfile

import aiohttp
from PIL import Image, ImageOps

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

URL_PREFIX = f"/api/{DOMAIN}/img"
NAME_RE = re.compile(r"^[0-9a-f]{20}\.(jpg|png)$")

# Tailles des emplacements de l'écran (480 x 480)
COVER = 480
LOGO = 300
BADGE = 120
TILE = 112

# Garde-fous sur les images venues de l'extérieur
MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 30_000_000
FETCH_TIMEOUT = 10
MAX_REDIRECTS = 3

# Cache borné : les fichiers les plus anciens partent, sauf ceux encore référencés
CACHE_MAX_FILES = 300


class ImageError(Exception):
    """Image introuvable, trop grosse ou illisible."""


def _hash_name(data: bytes, ext: str) -> str:
    return f"{hashlib.sha1(data).hexdigest()[:20]}.{ext}"


def _open(data: bytes) -> Image.Image:
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (OSError, Image.DecompressionBombError) as err:
        raise ImageError(f"image illisible : {err}") from err
    return ImageOps.exif_transpose(img)


def _flatten(img: Image.Image, bg: str) -> Image.Image:
    """Image opaque : la transparence est posée sur la couleur de fond."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, bg)
        canvas.paste(rgba, mask=rgba.getchannel("A"))
        return canvas
    return img.convert("RGB")


def render_cover(data: bytes) -> bytes:
    """Pochette : recadrée au centre en carré, 480 x 480, JPEG de base sans métadonnées."""
    img = _flatten(_open(data), "#000000")
    img = ImageOps.fit(img, (COVER, COVER), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85, optimize=True, progressive=False)
    return out.getvalue()


def render_logo(data: bytes, size: int, bg: str) -> bytes:
    """Logo : posé sur `bg`, centré dans un carré `size` x `size`, PNG opaque.

    Les logos de la synchro actuelle sont déjà des carrés 480 composés sur leur fond : ils sont
    simplement réduits. Un logo d'une autre forme garde ses proportions, centré.
    """
    img = _flatten(_open(data), bg)
    img = ImageOps.pad(img, (size, size), Image.Resampling.LANCZOS, color=bg)
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


class ImageStore:
    """Fabrique et range les images, et sait si une image est prête."""

    def __init__(self, hass: HomeAssistant, cache_dir: Path) -> None:
        self.hass = hass
        self.cache_dir = cache_dir
        self._ready: dict[tuple, str] = {}       # (source, variante) -> adresse servie
        self._failed: dict[tuple, float] = {}    # (source, variante) -> instant du dernier échec
        self._tasks: dict[tuple, asyncio.Task] = {}
        self._lock = asyncio.Semaphore(2)        # deux préparations à la fois au plus

    # ------------------------------------------------------------------ accès
    def lookup(self, key: tuple) -> str | None:
        return self._ready.get(key)

    def path_for(self, name: str) -> Path | None:
        if not NAME_RE.match(name):
            return None
        return self.cache_dir / name

    def request(self, key: tuple, make: Callable[[], asyncio.Future], on_ready: Callable[[], None]) -> None:
        """Lance la préparation de `key` si elle n'est ni prête, ni en cours, ni en échec récent."""
        if key in self._ready or key in self._tasks:
            return
        failed_at = self._failed.get(key)
        if failed_at is not None and self.hass.loop.time() - failed_at < 300:
            return
        task = self.hass.async_create_background_task(self._run(key, make, on_ready), f"{DOMAIN} image")
        self._tasks[key] = task

    async def _run(self, key: tuple, make: Callable, on_ready: Callable[[], None]) -> None:
        try:
            async with self._lock:
                data, ext = await make()
                name = _hash_name(data, ext)
                await self.hass.async_add_executor_job(self._write, name, data)
            self._ready[key] = f"{URL_PREFIX}/{name}"
            self._failed.pop(key, None)
            on_ready()
        except (ImageError, aiohttp.ClientError, TimeoutError, OSError) as err:
            _LOGGER.info("Image %s indisponible : %s", str(key[:2])[:160], err)
            self._failed[key] = self.hass.loop.time()
        except Exception:
            _LOGGER.exception("Préparation de l'image %s", str(key[:2])[:160])
            self._failed[key] = self.hass.loop.time()
        finally:
            self._tasks.pop(key, None)

    def _write(self, name: str, data: bytes) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        target = self.cache_dir / name
        if target.exists():
            os.utime(target)
            return
        fd, tmp = tempfile.mkstemp(dir=self.cache_dir, suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, target)

    async def async_prune(self, keep: set[str]) -> None:
        """Supprime les fichiers en trop, les plus anciens d'abord, sauf ceux de `keep`."""
        await self.hass.async_add_executor_job(self._prune, keep)

    def _prune(self, keep: set[str]) -> None:
        if not self.cache_dir.is_dir():
            return
        files = sorted(self.cache_dir.glob("*.*"), key=lambda p: p.stat().st_mtime)
        for tmp in [p for p in files if p.suffix == ".tmp"]:
            tmp.unlink(missing_ok=True)
        files = [p for p in files if p.suffix != ".tmp"]
        extra = len(files) - CACHE_MAX_FILES
        for path in files:
            if extra <= 0:
                break
            if path.name not in keep:
                path.unlink(missing_ok=True)
                extra -= 1
        live = {p.name for p in self.cache_dir.glob("*.*")}
        self._ready = {k: url for k, url in self._ready.items() if url.rsplit("/", 1)[-1] in live}

    # ------------------------------------------------------------------ sources
    async def fetch(self, url: str) -> bytes:
        """Télécharge une image (adresse absolue, ou relative à HA), avec des limites."""
        if url.startswith("/"):
            try:
                url = get_url(self.hass, allow_external=False) + url
            except NoURLAvailableError as err:
                raise ImageError("adresse interne de HA inconnue") from err
        if not url.startswith(("http://", "https://")):
            raise ImageError("adresse non prise en charge")
        session = async_get_clientsession(self.hass)
        async with session.get(
            url, timeout=aiohttp.ClientTimeout(total=FETCH_TIMEOUT), max_redirects=MAX_REDIRECTS
        ) as resp:
            if resp.status != 200:
                raise ImageError(f"HTTP {resp.status}")
            length = resp.headers.get("Content-Length")
            if length and length.isdigit() and int(length) > MAX_BYTES:
                raise ImageError("image trop grosse")
            data = bytearray()
            async for chunk in resp.content.iter_chunked(65536):
                data += chunk
                if len(data) > MAX_BYTES:
                    raise ImageError("image trop grosse")
        return bytes(data)

    async def read_file(self, path: Path) -> bytes:
        def _read() -> bytes:
            if path.stat().st_size > MAX_BYTES:
                raise ImageError("image trop grosse")
            return path.read_bytes()

        return await self.hass.async_add_executor_job(_read)

    # ------------------------------------------------------------------ variantes
    async def make_cover(self, url: str) -> tuple[bytes, str]:
        raw = await self.fetch(url)
        return await self.hass.async_add_executor_job(render_cover, raw), "jpg"

    async def make_logo(self, source: Path, size: int, bg: str) -> tuple[bytes, str]:
        raw = await self.read_file(source)
        return await self.hass.async_add_executor_job(render_logo, raw, size, bg), "png"
