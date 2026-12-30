"""Spotify Liked Songs: track matching, liked state, like/unlike."""

import pytest

from custom_components.esp32_hamusic_display.spotify import (
    SpotifyAuthError,
    SpotifyError,
    SpotifyLibrary,
    pick_track,
    track_uri_from,
)

SEARCH = "https://api.spotify.com/v1/search"
CONTAINS = "https://api.spotify.com/v1/me/library/contains"
LIBRARY = "https://api.spotify.com/v1/me/library"


def track(uri_id, name, *artists):
    return {"uri": f"spotify:track:{uri_id:0<22}", "name": name, "artists": [{"name": a} for a in artists]}


def test_track_uri_from():
    assert track_uri_from("spotify:track:4uLU6hMCjMI75M1A2tKUQC") == "spotify:track:4uLU6hMCjMI75M1A2tKUQC"
    assert track_uri_from("spotify://track/4uLU6hMCjMI75M1A2tKUQC") == "spotify:track:4uLU6hMCjMI75M1A2tKUQC"
    assert track_uri_from("spotify--x8Kd://track/4uLU6hMCjMI75M1A2tKUQC") == "spotify:track:4uLU6hMCjMI75M1A2tKUQC"
    assert track_uri_from("http://ice.somafm.com/groovesalad") == ""
    assert track_uri_from("") == ""


def test_pick_track():
    items = [
        track("live", "Jazz Carnival - Live", "Azymuth"),
        track("other", "Jazz Carnival", "Someone Else"),
        track("remaster", "Jazz Carnival - Remastered 2011", "Azymuth"),
        track("exact", "Jazz Carnival", "Azymuth"),
    ]
    assert pick_track("Azymuth", "Jazz Carnival", items) == f"spotify:track:{'exact':0<22}"
    # Without the exact title: the remaster, not the live version
    assert pick_track("Azymuth", "Jazz Carnival", items[:3]) == f"spotify:track:{'remaster':0<22}"
    # Live asked for: live wins
    assert pick_track("Azymuth", "Jazz Carnival (Live)", items[:3]) == f"spotify:track:{'live':0<22}"
    # Featuring and several artists on either side
    assert pick_track(
        "Kaytranada, American Royalty", "Mariah (Kaytranada Remix)",
        [track("k", "Mariah - Kaytranada Remix", "American Royalty", "Kaytranada")],
    ) == f"spotify:track:{'k':0<22}"
    # Nothing matching
    assert pick_track("Azymuth", "Dear Limmertz", items) == ""
    assert pick_track("Azymuth", "Jazz Carnival", []) == ""


def test_pick_track_artist_spacing():
    """FIP announces "10 CC", Spotify calls the band "10cc"."""
    uri = f"spotify:track:{'tencc':0<22}"
    items = [{"uri": uri, "name": "I'm Not In Love", "artists": [{"name": "10cc"}]}]
    assert pick_track("10 CC", "I'm not in love", items) == uri


def library(hass, token="tok"):
    async def get_token():
        if isinstance(token, Exception):
            raise token
        return token
    return SpotifyLibrary(hass, get_token)


async def test_request_search_and_liked(hass, aioclient_mock):
    aioclient_mock.get(SEARCH, json={"tracks": {"items": [track("exact", "Jazz Carnival", "Azymuth")]}})
    aioclient_mock.get(CONTAINS, json=[True])
    lib = library(hass)
    done = []
    lib.request("Azymuth", "Jazz Carnival", lambda: done.append(1))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert done and not lib.pending("Azymuth", "Jazz Carnival")
    assert lib.uri("Azymuth", "Jazz Carnival") == f"spotify:track:{'exact':0<22}"
    assert lib.liked("Azymuth", "Jazz Carnival") is True
    calls = [(m, str(u)) for m, u, *_ in aioclient_mock.mock_calls]
    assert not any("from_token" in u for _, u in calls)  # would need the user-read-private scope
    assert all(h.get("Authorization") == "Bearer tok" for *_, h in aioclient_mock.mock_calls)

    # Second time: no new search, liked state read again
    aioclient_mock.clear_requests()
    aioclient_mock.get(CONTAINS, json=[False])
    lib.request("Azymuth", "Jazz Carnival", lambda: None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert lib.liked("Azymuth", "Jazz Carnival") is False
    assert [str(u) for _, u, *_ in aioclient_mock.mock_calls] == [f"{CONTAINS}?uris=spotify:track:{'exact':0<22}"]


async def test_request_not_found(hass, aioclient_mock):
    aioclient_mock.get(SEARCH, json={"tracks": {"items": []}})
    lib = library(hass)
    lib.request("Nobody", "Nothing", lambda: None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert lib.uri("Nobody", "Nothing") == ""
    assert lib.liked("Nobody", "Nothing") is None
    assert len(aioclient_mock.mock_calls) == 2  # field query, then plain query


async def test_request_uses_player_uri(hass, aioclient_mock):
    aioclient_mock.get(CONTAINS, json=[False])
    lib = library(hass)
    lib.request("Azymuth", "Jazz Carnival", lambda: None, hint="spotify:track:4uLU6hMCjMI75M1A2tKUQC")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert lib.uri("Azymuth", "Jazz Carnival") == "spotify:track:4uLU6hMCjMI75M1A2tKUQC"
    assert not any("search" in str(u) for _, u, *_ in aioclient_mock.mock_calls)


async def test_toggle(hass, aioclient_mock):
    aioclient_mock.get(SEARCH, json={"tracks": {"items": [track("exact", "Jazz Carnival", "Azymuth")]}})
    aioclient_mock.get(CONTAINS, json=[False])
    aioclient_mock.put(LIBRARY, status=200)
    aioclient_mock.delete(LIBRARY, status=200)
    lib = library(hass)
    with pytest.raises(SpotifyError):
        await lib.toggle("Azymuth", "Jazz Carnival")  # not searched yet
    lib.request("Azymuth", "Jazz Carnival", lambda: None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await lib.toggle("Azymuth", "Jazz Carnival") is True
    assert lib.liked("Azymuth", "Jazz Carnival") is True
    assert await lib.toggle("Azymuth", "Jazz Carnival") is False
    methods = [m.upper() for m, u, *_ in aioclient_mock.mock_calls if str(u).startswith(LIBRARY + "?")]
    assert methods == ["PUT", "DELETE"]


async def test_auth_and_rate_limit(hass, aioclient_mock):
    aioclient_mock.get(SEARCH, json={"tracks": {"items": [track("exact", "Jazz Carnival", "Azymuth")]}})
    aioclient_mock.get(CONTAINS, json=[False])
    aioclient_mock.put(LIBRARY, status=401)
    lib = library(hass)
    lib.request("Azymuth", "Jazz Carnival", lambda: None)
    await hass.async_block_till_done(wait_background_tasks=True)
    with pytest.raises(SpotifyAuthError):
        await lib.toggle("Azymuth", "Jazz Carnival")
    assert lib.auth_failed
    assert lib.liked("Azymuth", "Jazz Carnival") is False  # unchanged

    aioclient_mock.clear_requests()
    aioclient_mock.get(SEARCH, status=429, headers={"Retry-After": "30"})
    lib.request("Other", "Song", lambda: None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert lib.uri("Other", "Song") is None  # not cached: searched again later
    calls = len(aioclient_mock.mock_calls)
    lib.request("Other", "Song", lambda: None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(aioclient_mock.mock_calls) == calls  # backing off: no call


async def test_no_token(hass, aioclient_mock):
    lib = library(hass, token=RuntimeError("revoked"))
    lib.request("Azymuth", "Jazz Carnival", lambda: None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert lib.auth_failed and lib.liked("Azymuth", "Jazz Carnival") is None
    assert not aioclient_mock.mock_calls


# ---------------------------------------------------------------------- in the integration
import json
import time

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.application_credentials import ClientCredential, async_import_client_credential
from homeassistant.setup import async_setup_component

from custom_components.esp32_hamusic_display.const import DOMAIN

CONF = {
    "player": "media_player.salon",
    "presets": "input_select.radio_stations",
    "play_script": "script.play_radio",
    "volume_min": 0.02,
    "volume_max": 0.7,
}


def now_doc(hass):
    return json.loads(hass.states.get("sensor.hamusic_now").attributes["doc"])


async def setup_connected(hass, connected=True):
    hass.states.async_set("input_select.radio_stations", "Groove Salad", {"options": ["Groove Salad", "FIP"]})
    hass.states.async_set("media_player.salon", "playing", {"media_title": "Jazz Carnival", "media_artist": "Azymuth"})
    assert await async_setup_component(hass, "application_credentials", {})
    await async_import_client_credential(hass, DOMAIN, ClientCredential("client-id", "secret", "Spotify"))
    data = dict(CONF)
    if connected:
        data.update(auth_implementation=DOMAIN, token={
            "access_token": "tok", "refresh_token": "r", "token_type": "Bearer",
            "expires_in": 3600, "expires_at": time.time() + 3600,
        })
    entry = MockConfigEntry(domain=DOMAIN, data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def test_heart_in_document_and_toggle(hass, aioclient_mock):
    aioclient_mock.get(SEARCH, json={"tracks": {"items": [track("exact", "Jazz Carnival", "Azymuth")]}})
    aioclient_mock.get(CONTAINS, json=[False])
    aioclient_mock.put(LIBRARY, status=200)
    await setup_connected(hass)
    doc = now_doc(hass)
    assert doc["can"]["like"] is True and doc["liked"] is False

    await hass.services.async_call(DOMAIN, "toggle_like", {}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    doc = now_doc(hass)
    assert doc["liked"] is True
    assert any(m.upper() == "PUT" for m, *_ in aioclient_mock.mock_calls)


async def test_like_failure_republishes(hass, aioclient_mock):
    aioclient_mock.get(SEARCH, json={"tracks": {"items": [track("exact", "Jazz Carnival", "Azymuth")]}})
    aioclient_mock.get(CONTAINS, json=[False])
    aioclient_mock.put(LIBRARY, status=403, text="Forbidden")
    await setup_connected(hass)
    rev = now_doc(hass)["rev"]
    await hass.services.async_call(DOMAIN, "toggle_like", {}, blocking=True)
    doc = now_doc(hass)
    assert doc["liked"] is False and doc["rev"] > rev  # the display drops its optimistic heart


async def test_revoked_token_asks_reauth(hass, aioclient_mock):
    aioclient_mock.get(SEARCH, status=401)
    entry = await setup_connected(hass)
    assert now_doc(hass)["can"]["like"] is False
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [f["context"]["source"] for f in flows] == ["reauth"]
    assert entry.runtime_data.spotify.auth_failed


async def test_not_connected_no_heart_no_call(hass, aioclient_mock):
    await setup_connected(hass, connected=False)
    assert now_doc(hass)["can"]["like"] is False
    assert not any("spotify.com" in str(u) for _, u, *_ in aioclient_mock.mock_calls)
    await hass.services.async_call(DOMAIN, "toggle_like", {}, blocking=True)  # harmless


async def test_no_heart_without_track(hass, aioclient_mock):
    await setup_connected(hass)
    aioclient_mock.clear_requests()
    hass.states.async_set("media_player.salon", "playing", {"media_title": "groovesalad.mp3", "media_artist": ""})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert now_doc(hass)["can"]["like"] is False
    assert not any("spotify.com" in str(u) for _, u, *_ in aioclient_mock.mock_calls)


async def test_search_market_from_ha_country(hass, aioclient_mock):
    hass.config.country = "FR"
    aioclient_mock.get(SEARCH, json={"tracks": {"items": [track("exact", "Jazz Carnival", "Azymuth")]}})
    aioclient_mock.get(CONTAINS, json=[False])
    lib = library(hass)
    lib.request("Azymuth", "Jazz Carnival", lambda: None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert any("market=FR" in str(u) for _, u, *_ in aioclient_mock.mock_calls)
