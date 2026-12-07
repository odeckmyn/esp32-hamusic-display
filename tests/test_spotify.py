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
    assert any("market=from_token" in u for _, u in calls)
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
