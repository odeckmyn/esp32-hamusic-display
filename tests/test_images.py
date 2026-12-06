"""Images : mise au format, cache, vue HTTP, pochette publiée seulement quand elle est prête."""

import io
import json
from pathlib import Path

import os
from datetime import timedelta

from PIL import Image, ImageDraw
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant.util import dt as dt_util

from custom_components.esp32_hamusic_display.const import DOMAIN
from custom_components.esp32_hamusic_display.images import ImageError, render_cover, render_logo

CONF = {
    "player": "media_player.salon",
    "presets": "input_select.radio_stations",
    "play_script": "script.play_radio",
    "volume_min": 0.02,
    "volume_max": 0.7,
}


def png(size=(500, 300), color=(200, 30, 30, 255), mode="RGBA") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, "PNG")
    return out.getvalue()


def jpeg(size=(700, 500)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (10, 120, 200)).save(out, "JPEG")
    return out.getvalue()


def test_render_cover():
    img = Image.open(io.BytesIO(render_cover(jpeg())))
    assert (img.format, img.size, img.mode) == ("JPEG", (480, 480), "RGB")
    assert not img.info.get("progressive")


def test_render_logo_opaque_on_bg():
    img = Image.open(io.BytesIO(render_logo(png(color=(0, 0, 0, 0)), 120, "#E2007A")))
    assert (img.format, img.size, img.mode) == ("PNG", (120, 120), "RGB")
    assert img.getpixel((60, 60)) == (0xE2, 0x00, 0x7A)  # transparence posée sur le fond


def test_render_logo_trims_wide_margin():
    # Image og:image typique : grande toile claire, petit logo au milieu
    canvas = Image.new("RGB", (1200, 630), (250, 250, 250))
    ImageDraw.Draw(canvas).rectangle((560, 300, 639, 339), fill=(200, 0, 40))  # logo 80 x 40
    out = io.BytesIO()
    canvas.save(out, "PNG")
    img = Image.open(io.BytesIO(render_logo(out.getvalue(), 120, "#FAFAFA")))
    # Le logo occupe 76 % de la largeur : 91 px, de x = 14 à 105
    assert img.getpixel((20, 60)) == (200, 0, 40)
    assert img.getpixel((5, 60)) == (250, 250, 250)


def test_render_logo_blends_block_into_same_bg():
    # Carré rouge anticrénelé sur une toile claire, station au fond rouge : pas de cadre clair
    canvas = Image.new("RGB", (961, 961), (250, 250, 250))
    ImageDraw.Draw(canvas).rectangle((381, 381, 580, 580), fill=(226, 2, 52))
    canvas = canvas.resize((480, 480), Image.Resampling.LANCZOS)  # bord en demi-pixel : liseré mélangé
    out = io.BytesIO()
    canvas.save(out, "PNG")
    img = Image.open(io.BytesIO(render_logo(out.getvalue(), 120, "#E20234")))
    for x in range(0, 120):
        r, g, b = img.getpixel((x, 60))
        assert g < 40, (x, (r, g, b))  # aucun pixel clair sur la ligne du milieu


def test_render_logo_keeps_full_bleed_image():
    # Coins différents (photo, logo à fond perdu) : pas de rognage, l'image entière est réduite
    canvas = Image.new("RGB", (400, 400), (0, 0, 0))
    ImageDraw.Draw(canvas).rectangle((200, 0, 399, 399), fill=(255, 255, 255))
    out = io.BytesIO()
    canvas.save(out, "PNG")
    img = Image.open(io.BytesIO(render_logo(out.getvalue(), 100, "#808080")))
    assert img.getpixel((20, 50)) == (0, 0, 0) and img.getpixel((80, 50)) == (255, 255, 255)
    assert img.getpixel((5, 50)) == (128, 128, 128)  # marge de 12 % sur le fond


def test_invalid_image():
    with pytest.raises(ImageError):
        render_cover(b"pas une image")


async def setup(hass, tmp_meta=True):
    if tmp_meta:
        folder = Path(hass.config.path("www/radio_logos"))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "fip.png").write_bytes(png((480, 480), (226, 0, 122, 255)))
        (folder / "stations.json").write_text(
            json.dumps({"version": 1, "stations": [{"name": "FIP", "logo": "fip.png", "bg": "#E2007A"}]})
        )
    hass.states.async_set("input_select.radio_stations", "FIP", {"options": ["FIP", "Radio Meuh"]})
    hass.states.async_set("media_player.salon", "playing", {"media_title": "fip-hifi.aac"})
    entry = MockConfigEntry(domain=DOMAIN, data=CONF)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def doc(hass, entity="sensor.hamusic_now"):
    return json.loads(hass.states.get(entity).attributes["doc"])


async def test_station_logos(hass, hass_client_no_auth):
    await setup(hass)
    now = doc(hass)
    assert now["logo"].startswith("/api/esp32_hamusic_display/img/") and now["logo"].endswith(".png")
    assert now["badge"] and now["badge"] != now["logo"]
    items = doc(hass, "sensor.hamusic_presets")["items"]
    assert items[0]["tile"] and items[1]["tile"] == ""  # Radio Meuh : pas de logo

    client = await hass_client_no_auth()
    resp = await client.get(now["badge"])
    assert resp.status == 200 and resp.headers["Content-Type"] == "image/png"
    assert "immutable" in resp.headers["Cache-Control"]
    assert Image.open(io.BytesIO(await resp.read())).size == (120, 120)
    assert (await client.get("/api/esp32_hamusic_display/img/../../secrets.yaml")).status == 404
    assert (await client.get("/api/esp32_hamusic_display/img/0123456789abcdef0123.jpg")).status == 404


async def test_cover_published_when_ready(hass, aioclient_mock, hass_client_no_auth):
    aioclient_mock.get("https://covers.example/a.jpg", content=jpeg(), headers={"Content-Type": "image/jpeg"})
    await setup(hass)
    hass.states.async_set(
        "media_player.salon",
        "playing",
        {"media_title": "Dolce Vita", "media_artist": "Ryan Paris", "entity_picture": "https://covers.example/a.jpg"},
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    now = doc(hass)
    assert now["cover"].endswith(".jpg") and now["title"] == "Dolce Vita"
    client = await hass_client_no_auth()
    resp = await client.get(now["cover"])
    assert Image.open(io.BytesIO(await resp.read())).size == (480, 480)


async def test_cover_failure_keeps_logo(hass, aioclient_mock):
    aioclient_mock.get("https://covers.example/missing.jpg", status=404)
    await setup(hass)
    hass.states.async_set(
        "media_player.salon",
        "playing",
        {"media_title": "Dolce Vita", "media_artist": "Ryan Paris", "entity_picture": "https://covers.example/missing.jpg"},
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    now = doc(hass)
    assert now["cover"] == "" and now["logo"]
    # Échec mémorisé : pas de nouvel essai immédiat
    hass.states.async_set("media_player.salon", "playing", {"media_title": "Dolce Vita", "media_artist": "Ryan Paris",
                                                           "entity_picture": "https://covers.example/missing.jpg",
                                                           "volume_level": 0.5})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert sum("covers.example" in str(call[1]) for call in aioclient_mock.mock_calls) == 1


async def test_late_cover_ignored(hass, aioclient_mock):
    aioclient_mock.get("https://covers.example/a.jpg", content=jpeg(), headers={"Content-Type": "image/jpeg"})
    await setup(hass)
    hass.states.async_set("media_player.salon", "playing",
                          {"media_title": "Song A", "media_artist": "X", "entity_picture": "https://covers.example/a.jpg"})
    # Changement de morceau avant que la pochette soit prête
    hass.states.async_set("media_player.salon", "playing", {"media_title": "Song B", "media_artist": "Y"})
    await hass.async_block_till_done(wait_background_tasks=True)
    now = doc(hass)
    assert now["title"] == "Song B" and now["cover"] == ""


async def test_stations_json_reread_when_rewritten(hass):
    """La synchro des logos finit après le changement de liste : le fichier modifié est relu."""
    await setup(hass)
    assert doc(hass, "sensor.hamusic_presets")["items"][1]["tile"] == ""
    folder = Path(hass.config.path("www/radio_logos"))
    (folder / "radio_meuh.png").write_bytes(png((480, 480), (255, 255, 255, 255)))
    meta = folder / "stations.json"
    meta.write_text(json.dumps({"version": 1, "stations": [
        {"name": "FIP", "logo": "fip.png", "bg": "#E2007A"},
        {"name": "Radio Meuh", "logo": "radio_meuh.png", "bg": "#FFFFFF"},
    ]}))
    later = meta.stat().st_mtime + 5
    os.utime(meta, (later, later))
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
    await hass.async_block_till_done(wait_background_tasks=True)
    items = doc(hass, "sensor.hamusic_presets")["items"]
    assert items[1]["tile"] and items[1]["bg"] == "#FFFFFF"


async def test_new_track_waits_for_its_cover(hass, aioclient_mock):
    """Titre et pochette arrivent ensemble : pas de passage par le logo entre deux pochettes."""
    aioclient_mock.get("https://covers.example/a.jpg", content=jpeg(), headers={"Content-Type": "image/jpeg"})
    await setup(hass)
    seen = []
    hass.bus.async_listen(
        "state_changed",
        lambda e: seen.append(json.loads(e.data["new_state"].attributes["doc"]))
        if e.data["entity_id"] == "sensor.hamusic_now" and e.data["new_state"]
        and "doc" in e.data["new_state"].attributes else None,
    )
    hass.states.async_set(
        "media_player.salon",
        "playing",
        {"media_title": "Dolce Vita", "media_artist": "Ryan Paris", "entity_picture": "https://covers.example/a.jpg"},
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    with_title = [d for d in seen if d["title"] == "Dolce Vita"]
    assert with_title and all(d["cover"] for d in with_title)
