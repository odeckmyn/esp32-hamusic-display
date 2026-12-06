"""Images: formatting, cache, HTTP view, cover published only once it is ready."""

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
    assert img.getpixel((60, 60)) == (0xE2, 0x00, 0x7A)  # transparency laid over the background


def test_render_logo_trims_wide_margin():
    # Typical og:image: large light canvas, small logo in the middle
    canvas = Image.new("RGB", (1200, 630), (250, 250, 250))
    ImageDraw.Draw(canvas).rectangle((560, 300, 639, 339), fill=(200, 0, 40))  # logo 80 x 40
    out = io.BytesIO()
    canvas.save(out, "PNG")
    img = Image.open(io.BytesIO(render_logo(out.getvalue(), 120, "#FAFAFA")))
    # The logo takes 76 % of the width: 91 px, from x = 14 to 105
    assert img.getpixel((20, 60)) == (200, 0, 40)
    assert img.getpixel((5, 60)) == (250, 250, 250)


def test_render_logo_blends_block_into_same_bg():
    # Anti-aliased red square on a light canvas, station with a red background: no light frame
    canvas = Image.new("RGB", (961, 961), (250, 250, 250))
    ImageDraw.Draw(canvas).rectangle((381, 381, 580, 580), fill=(226, 2, 52))
    canvas = canvas.resize((480, 480), Image.Resampling.LANCZOS)  # half-pixel edge: blended fringe
    out = io.BytesIO()
    canvas.save(out, "PNG")
    img = Image.open(io.BytesIO(render_logo(out.getvalue(), 120, "#E20234")))
    for x in range(0, 120):
        r, g, b = img.getpixel((x, 60))
        assert g < 40, (x, (r, g, b))  # no light pixel on the middle row


def test_render_logo_keeps_full_bleed_image():
    # Different corners (photo, full-bleed logo): no trimming, the whole image is scaled down
    canvas = Image.new("RGB", (400, 400), (0, 0, 0))
    ImageDraw.Draw(canvas).rectangle((200, 0, 399, 399), fill=(255, 255, 255))
    out = io.BytesIO()
    canvas.save(out, "PNG")
    img = Image.open(io.BytesIO(render_logo(out.getvalue(), 100, "#808080")))
    assert img.getpixel((20, 50)) == (0, 0, 0) and img.getpixel((80, 50)) == (255, 255, 255)
    assert img.getpixel((5, 50)) == (128, 128, 128)  # 12 % margin on the background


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
    assert items[0]["tile"] and items[1]["tile"] == ""  # Radio Meuh: no logo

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
    # Failure remembered: no immediate retry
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
    # Track change before the cover is ready
    hass.states.async_set("media_player.salon", "playing", {"media_title": "Song B", "media_artist": "Y"})
    await hass.async_block_till_done(wait_background_tasks=True)
    now = doc(hass)
    assert now["title"] == "Song B" and now["cover"] == ""


async def test_stations_json_reread_when_rewritten(hass):
    """The logo sync finishes after the list change: the modified file is read again."""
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


async def test_stations_json_reread_with_same_date(hass):
    """Content changed but the date did not (rewrite caught half-way): still picked up."""
    await setup(hass)
    folder = Path(hass.config.path("www/radio_logos"))
    meta = folder / "stations.json"
    stamp = meta.stat().st_mtime
    meta.write_text(json.dumps({"version": 1, "stations": [
        {"name": "FIP", "logo": "fip.png", "bg": "#E2007A"},
        {"name": "Radio Meuh", "bg": "#123456"},
    ]}))
    os.utime(meta, (stamp, stamp))
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert doc(hass, "sensor.hamusic_presets")["items"][1]["bg"] == "#123456"


async def test_new_track_waits_for_its_cover(hass, aioclient_mock):
    """Title and cover arrive together: no flash of the logo between two covers."""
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


async def test_radio_station_picture_replaced_by_track_cover(hass, aioclient_mock):
    """Music Assistant shows the station artwork as picture (SomaFM): the track cover wins."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(
        "https://itunes.apple.com/search",
        json={"results": [{"artistName": "Rena Jones", "trackName": "Autumn",
                           "artworkUrl100": "https://covers.example/100x100bb.jpg"}]},
    )
    aioclient_mock.get("https://covers.example/600x600bb.jpg", content=jpeg(), headers={"Content-Type": "image/jpeg"})
    aioclient_mock.get("https://covers.example/station.jpg", content=jpeg(), headers={"Content-Type": "image/jpeg"})
    await setup(hass)
    hass.states.async_set(
        "media_player.salon",
        "playing",
        {"media_title": "Autumn", "media_artist": "Rena Jones", "entity_picture": "https://covers.example/station.jpg"},
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    requested = [str(url) for _method, url, _data, _headers in aioclient_mock.mock_calls]
    assert any("600x600bb" in url for url in requested)
    assert not any("station.jpg" in url for url in requested)
    assert doc(hass, "sensor.hamusic_now")["cover"]
