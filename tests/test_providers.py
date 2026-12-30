"""External sources: Radio France, cover search, wiring into the engine."""

import io
import json
import time
from datetime import timedelta

from PIL import Image
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant.util import dt as dt_util

from custom_components.esp32_hamusic_display.const import DOMAIN
from custom_components.esp32_hamusic_display.providers import (
    CoverSearch,
    matches,
    parse_station_ids,
    pick_livemeta,
    pick_radiomeuh,
    search_deezer,
    search_itunes,
)

CONF = {
    "player": "media_player.salon",
    "presets": "input_select.radio_stations",
    "play_script": "script.play_radio",
    "volume_min": 0.02,
    "volume_max": 0.7,
}


def livemeta(now, song=True):
    steps = {
        "show": {"title": "Club Jazzafip", "start": now - 600, "end": now + 3000, "depth": 1, "embedType": "expression"},
    }
    if song:
        steps["song"] = {
            "title": "Dolce Vita", "authors": "Ryan Paris", "start": now - 30, "end": now + 150, "depth": 3,
            "embedType": "song", "visual": "https://www.radiofrance.fr/s3/cover.jpg",
        }
    steps["old"] = {"title": "Ancien", "start": now - 900, "end": now - 600, "depth": 3, "embedType": "song"}
    return {"steps": steps, "levels": []}


def test_parse_station_ids():
    assert parse_station_ids("fip=7, france_inter=1") == {"fip": 7, "france_inter": 1}
    assert parse_station_ids("bad, x=y;fip_jazz=65") == {"fip_jazz": 65}


def test_pick_livemeta():
    now = time.time()
    meta = pick_livemeta(livemeta(now), now)
    assert (meta.title, meta.artist, meta.cover) == ("Dolce Vita", "Ryan Paris", "https://www.radiofrance.fr/s3/cover.jpg")
    assert meta.end == now + 150
    # No track: the show
    assert pick_livemeta(livemeta(now, song=False), now).title == "Club Jazzafip"
    # Stale feed (the France Inter case): nothing
    assert pick_livemeta(livemeta(now), now + 10_000) is None


def curtrack(expire=164, img="https://i.scdn.co/image/meuh"):
    return [{"pos": 1, "imgSrc": img, "time": "12:13:01", "artist": "Force 02", "album": "Beirut City Pop",
             "titre": "I Don?t Wanna Be Alone", "url": "", "expire": expire, "id": "36124"}]


def test_pick_radiomeuh():
    now = time.time()
    meta = pick_radiomeuh(curtrack(), now)
    # The apostrophe sent as "?" is restored
    assert (meta.title, meta.artist, meta.cover) == ("I Don't Wanna Be Alone", "Force 02", "https://i.scdn.co/image/meuh")
    assert meta.end == now + 164
    assert pick_radiomeuh(curtrack(img=""), now).cover == ""
    # Feed long past the end of the track: no longer trusted
    assert pick_radiomeuh(curtrack(expire=-600), now) is None
    assert pick_radiomeuh([], now) is None
    assert pick_radiomeuh({"error": 1}, now) is None
    # A real question mark is kept
    assert pick_radiomeuh([{"titre": "Why ?", "artist": "X"}], now).title == "Why ?"


def test_matches():
    assert matches("Kaytranada, American Royalty", "Mariah (Kaytranada Remix)", "Kaytranada", "Mariah")
    assert matches("Azymuth", "Jazz Carnival", "Azymuth", "Jazz Carnival (Remastered)")
    assert not matches("Azymuth", "Jazz Carnival", "Someone Else", "Jazz Carnival")
    assert not matches("Azymuth", "Jazz Carnival", "Azymuth", "Dear Limmertz")
    # Same name, spaced differently (FIP says "10 CC")
    assert matches("10 CC", "I'm not in love", "10cc", "I'm Not In Love")
    assert matches("R.E.M.", "Losing my religion", "REM", "Losing My Religion")
    assert not matches("10 CC", "I'm not in love", "10cc Tribute Band", "I'm Not In Love")


async def test_search_itunes_then_deezer(hass, aioclient_mock):
    aioclient_mock.clear_requests()
    aioclient_mock.get(
        "https://itunes.apple.com/search",
        json={"results": [{"artistName": "Azymuth", "trackName": "Jazz Carnival",
                           "artworkUrl100": "https://is1.mzstatic.com/x/100x100bb.jpg"}]},
    )
    assert await search_itunes(hass, "Azymuth", "Jazz Carnival") == "https://is1.mzstatic.com/x/600x600bb.jpg"
    aioclient_mock.clear_requests()
    aioclient_mock.get("https://itunes.apple.com/search", json={"results": []})
    aioclient_mock.get(
        "https://api.deezer.com/search",
        json={"data": [{"title": "Jazz Carnival", "artist": {"name": "Azymuth"},
                        "album": {"cover_xl": "https://e-cdns.deezer.com/x/1000x1000.jpg"}}]},
    )
    assert await search_deezer(hass, "Azymuth", "Jazz Carnival") == "https://e-cdns.deezer.com/x/1000x1000.jpg"

    search = CoverSearch(hass)
    done = []
    search.request("Azymuth", "Jazz Carnival", lambda: done.append(1))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert done and search.lookup("Azymuth", "Jazz Carnival") == "https://e-cdns.deezer.com/x/1000x1000.jpg"


async def setup(hass, station="FIP"):
    hass.states.async_set("input_select.radio_stations", station, {"options": ["FIP", "Le Mellotron", "Radio Meuh"]})
    hass.states.async_set("media_player.salon", "playing", {"media_title": "fip-hifi.aac", "media_artist": "None"})
    entry = MockConfigEntry(domain=DOMAIN, data=CONF)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


def doc(hass):
    return json.loads(hass.states.get("sensor.hamusic_now").attributes["doc"])


async def test_fip_metadata_from_radio_france(hass, aioclient_mock):
    aioclient_mock.clear_requests()
    aioclient_mock.get("https://api.radiofrance.fr/livemeta/pull/7", json=livemeta(time.time()))
    aioclient_mock.get("https://www.radiofrance.fr/s3/cover.jpg", status=404)
    await setup(hass)
    now = doc(hass)
    assert (now["title"], now["artist"]) == ("Dolce Vita", "Ryan Paris")


async def test_radio_france_polled_again(hass, aioclient_mock):
    """The scheduled livemeta re-poll does fire (callback in the event loop, not in a thread)."""
    aioclient_mock.clear_requests()
    aioclient_mock.get("https://api.radiofrance.fr/livemeta/pull/7", json=livemeta(time.time()))
    aioclient_mock.get("https://www.radiofrance.fr/s3/cover.jpg", status=404)
    await setup(hass)
    def polls():
        return sum("livemeta/pull/7" in str(call[1]) for call in aioclient_mock.mock_calls)
    first = polls()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=95))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert polls() > first


async def test_cover_search_for_station_without_picture(hass, aioclient_mock):
    aioclient_mock.clear_requests()
    aioclient_mock.get(
        "https://itunes.apple.com/search",
        json={"results": [{"artistName": "American Royalty", "trackName": "Mariah (Kaytranada Remix)",
                           "artworkUrl100": "https://covers.example/100x100bb.jpg"}]},
    )
    aioclient_mock.get("https://covers.example/600x600bb.jpg", status=404)
    await setup(hass, station="Le Mellotron")
    hass.states.async_set("media_player.salon", "playing",
                          {"media_title": "Mariah (Kaytranada Remix)", "media_artist": "American Royalty"})
    await hass.async_block_till_done(wait_background_tasks=True)
    urls = [str(call[1]) for call in aioclient_mock.mock_calls]
    assert any("itunes.apple.com" in u for u in urls)
    assert any("covers.example/600x600bb.jpg" in u for u in urls)  # cover found, formatting requested
    assert not any("radiofrance" in u for u in urls)  # Le Mellotron has no dedicated source


ICY_MEUH = {"media_title": "y I", "media_artist": "Force 02"}


async def test_radio_meuh_metadata_from_curtrack(hass, aioclient_mock):
    """The stream's ICY title is wrong ("y I"): the site's curtrack.json wins."""
    aioclient_mock.clear_requests()
    aioclient_mock.get("https://www.radiomeuh.com/storage/curtrack.json", json=curtrack())
    aioclient_mock.get("https://i.scdn.co/image/meuh", status=404)
    aioclient_mock.get("https://itunes.apple.com/search", json={"results": []})
    aioclient_mock.get("https://api.deezer.com/search", json={"data": []})
    await setup(hass, station="Radio Meuh")
    hass.states.async_set("media_player.salon", "playing", ICY_MEUH)
    await hass.async_block_till_done(wait_background_tasks=True)
    now = doc(hass)
    assert (now["title"], now["artist"]) == ("I Don't Wanna Be Alone", "Force 02")
    assert not any("radiofrance" in str(call[1]) for call in aioclient_mock.mock_calls)


async def test_radio_meuh_cover_falls_back_to_search(hass, aioclient_mock):
    """Radio Meuh's cover cannot be loaded: the usual search (iTunes, Deezer) takes over."""
    aioclient_mock.clear_requests()
    aioclient_mock.get("https://www.radiomeuh.com/storage/curtrack.json", json=curtrack())
    aioclient_mock.get("https://i.scdn.co/image/meuh", status=404)
    aioclient_mock.get(
        "https://itunes.apple.com/search",
        json={"results": [{"artistName": "Force 02", "trackName": "I Don't Wanna Be Alone",
                           "artworkUrl100": "https://covers.example/100x100bb.jpg"}]},
    )
    aioclient_mock.get("https://covers.example/600x600bb.jpg", status=404)
    await setup(hass, station="Radio Meuh")
    hass.states.async_set("media_player.salon", "playing", ICY_MEUH)
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.states.async_set("media_player.salon", "playing", {**ICY_MEUH, "volume_level": 0.3})  # refresh
    await hass.async_block_till_done(wait_background_tasks=True)
    urls = [str(call[1]) for call in aioclient_mock.mock_calls]
    assert any("i.scdn.co/image/meuh" in u for u in urls)
    assert any("itunes.apple.com" in u for u in urls)
    assert any("covers.example/600x600bb.jpg" in u for u in urls)


async def test_radio_meuh_cover_kept_when_it_loads(hass, aioclient_mock):
    """No search while the dedicated cover is fine."""
    aioclient_mock.clear_requests()
    aioclient_mock.get("https://www.radiomeuh.com/storage/curtrack.json", json=curtrack())
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(buf, "JPEG")
    aioclient_mock.get("https://i.scdn.co/image/meuh", content=buf.getvalue(), headers={"Content-Type": "image/jpeg"})
    await setup(hass, station="Radio Meuh")
    hass.states.async_set("media_player.salon", "playing", ICY_MEUH)
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.states.async_set("media_player.salon", "playing", {**ICY_MEUH, "volume_level": 0.3})  # refresh
    await hass.async_block_till_done(wait_background_tasks=True)
    urls = [str(call[1]) for call in aioclient_mock.mock_calls]
    assert any("i.scdn.co/image/meuh" in u for u in urls)
    assert not any("itunes.apple.com" in u or "deezer.com" in u for u in urls)
    assert doc(hass)["cover"].startswith("/api/esp32_hamusic_display/img/")


async def test_stale_dedicated_metadata_ignored(hass, aioclient_mock):
    """Back on a station, the track kept from an earlier visit is not shown again."""
    from custom_components.esp32_hamusic_display.providers import LiveMeta

    aioclient_mock.clear_requests()
    aioclient_mock.get("https://www.radiomeuh.com/storage/curtrack.json", status=500)
    aioclient_mock.get("https://itunes.apple.com/search", json={"results": []})
    aioclient_mock.get("https://api.deezer.com/search", json={"data": []})
    await setup(hass, station="Radio Meuh")
    engine = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    engine._live = ("Radio Meuh", LiveMeta("Old Song", "Old Artist", "", time.time() - 600))
    hass.states.async_set("media_player.salon", "playing", {"media_title": "Fresh", "media_artist": "ICY"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (doc(hass)["title"], doc(hass)["artist"]) == ("Fresh", "ICY")
    # Still within its track: kept
    engine._live = ("Radio Meuh", LiveMeta("Current Song", "Artist", "", time.time() + 60))
    hass.states.async_set("media_player.salon", "playing", {"media_title": "Fresh", "media_artist": "ICY", "x": 1})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert doc(hass)["title"] == "Current Song"
