"""Integration loaded in a test HA: documents, actions, transitions."""

import json
from datetime import timedelta

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from homeassistant.util import dt as dt_util

from custom_components.esp32_hamusic_display.const import DOMAIN

OPTIONS = ["FIP", "Radio Meuh", "NTS 1"]
CONF = {
    "player": "media_player.salon",
    "volume_players": ["media_player.salon", "media_player.salon_2"],
    "presets": "input_select.radio_stations",
    "play_script": "script.play_radio",
    "preroll": "input_number.preroll",
    "volume_min": 0.02,
    "volume_max": 0.7,
}
FEATURES = 4 | 32 | 16  # VOLUME_SET | NEXT_TRACK | PREVIOUS_TRACK


def player(hass, state="playing", **attrs):
    hass.states.async_set("media_player.salon", state, {"supported_features": FEATURES, **attrs})


def now_doc(hass):
    return json.loads(hass.states.get("sensor.hamusic_now").attributes["doc"])


async def setup(hass):
    hass.states.async_set("input_select.radio_stations", "FIP", {"options": OPTIONS})
    hass.states.async_set("input_number.preroll", "0")
    player(hass, media_title="fip-hifi.aac", media_artist="None", volume_level=0.3, media_content_id="fip")
    entry = MockConfigEntry(domain=DOMAIN, data=CONF)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_documents(hass):
    await setup(hass)
    state = hass.states.get("sensor.hamusic_now")
    assert state.state == "playing"
    assert list(state.attributes) [:1] == ["doc"]
    doc = now_doc(hass)
    assert doc["v"] == 2 and doc["context"] == "FIP" and doc["preset"] == "fip"
    assert (doc["title"], doc["hint"]) == ("", "no_title")
    rev = doc["rev"]

    presets = hass.states.get("sensor.hamusic_presets")
    pdoc = json.loads(presets.attributes["doc"])
    assert [i["id"] for i in pdoc["items"]] == ["fip", "radio_meuh", "nts_1"]
    assert pdoc["rev"] == presets.state

    # A position-only change does not republish an unchanged radio document
    player(hass, media_title="fip-hifi.aac", media_artist="None", volume_level=0.3, media_content_id="fip",
           media_position=3)
    await hass.async_block_till_done()
    assert now_doc(hass)["rev"] == rev

    player(hass, media_title="Dolce Vita", media_artist="Ryan Paris", media_content_id="fip")
    await hass.async_block_till_done()
    doc = now_doc(hass)
    assert (doc["title"], doc["artist"], doc["rev"]) == ("Dolce Vita", "Ryan Paris", rev + 1)

    hass.states.async_set("input_number.preroll", "0.3")
    await hass.async_block_till_done()
    doc = now_doc(hass)
    assert doc["ad"] is True and doc["ad_until"] is not None


async def test_document_sizes(hass):
    await setup(hass)
    names = [f"Station numéro {i} avec un nom long" for i in range(20)]
    hass.states.async_set("input_select.radio_stations", names[0], {"options": names})
    player(hass, media_title="T" * 200, media_artist="A" * 200, entity_picture="http://x/" + "p" * 300)
    await hass.async_block_till_done()
    assert len(hass.states.get("sensor.hamusic_now").attributes["doc"].encode()) < 2048
    assert len(hass.states.get("sensor.hamusic_presets").attributes["doc"].encode()) < 4096


async def test_actions(hass):
    await setup(hass)
    select_next = async_mock_service(hass, "input_select", "select_next")
    select_option = async_mock_service(hass, "input_select", "select_option")
    script_on = async_mock_service(hass, "script", "turn_on")
    stop = async_mock_service(hass, "media_player", "media_stop")
    volume = async_mock_service(hass, "media_player", "volume_set")

    await hass.services.async_call(DOMAIN, "next", {"display": "salon"}, blocking=True)
    assert select_next[0].data["entity_id"] == "input_select.radio_stations"
    assert script_on[0].data["entity_id"] == "script.play_radio"
    # The old stream is still playing: stay in loading
    assert hass.states.get("sensor.hamusic_now").state == "loading"

    await hass.services.async_call(DOMAIN, "play_preset", {"id": "radio_meuh"}, blocking=True)
    assert select_option[0].data["option"] == "Radio Meuh"
    await hass.services.async_call(DOMAIN, "play_preset", {"id": "inconnue"}, blocking=True)
    assert len(select_option) == 1

    # Value sent as text by ESPHome, clamped
    await hass.services.async_call(DOMAIN, "set_volume", {"level": "0.95"}, blocking=True)
    assert volume[0].data["volume_level"] == 0.7
    assert volume[0].data["entity_id"] == ["media_player.salon", "media_player.salon_2"]

    # While loading, play_pause cancels
    await hass.services.async_call(DOMAIN, "play_pause", {}, blocking=True)
    assert stop[0].data["entity_id"] == "media_player.salon"
    assert hass.states.get("sensor.hamusic_now").state == "playing"


async def test_track_play_pause(hass):
    await setup(hass)
    pause = async_mock_service(hass, "media_player", "media_pause")
    play = async_mock_service(hass, "media_player", "media_play")
    next_track = async_mock_service(hass, "media_player", "media_next_track")
    player(hass, media_title="Song", media_artist="Band", media_duration=200, media_position=10)
    await hass.async_block_till_done()
    assert now_doc(hass)["kind"] == "track"
    await hass.services.async_call(DOMAIN, "play_pause", {}, blocking=True)
    assert len(pause) == 1
    player(hass, "paused", media_title="Song", media_artist="Band", media_duration=200)
    await hass.async_block_till_done()
    await hass.services.async_call(DOMAIN, "play_pause", {}, blocking=True)
    assert len(play) == 1  # track resumed, radio not restarted
    await hass.services.async_call(DOMAIN, "next", {}, blocking=True)
    assert len(next_track) == 1


async def test_launch_confirmed_by_new_content(hass):
    await setup(hass)
    async_mock_service(hass, "input_select", "select_next")
    async_mock_service(hass, "script", "turn_on")
    await hass.services.async_call(DOMAIN, "next", {}, blocking=True)
    assert hass.states.get("sensor.hamusic_now").state == "loading"
    # Same content: still loading
    player(hass, media_title="fip-hifi.aac", media_artist="None", media_content_id="fip", media_position=5)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.hamusic_now").state == "loading"
    # New content: confirmed
    player(hass, media_title="Jazz Carnival", media_artist="Azymuth", media_content_id="meuh")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.hamusic_now").state == "playing"


async def test_launch_confirmed_after_buffering(hass):
    """A player without content id or title: buffering then playing confirms."""
    await setup(hass)
    async_mock_service(hass, "input_select", "select_next")
    async_mock_service(hass, "script", "turn_on")
    player(hass)
    await hass.async_block_till_done()
    await hass.services.async_call(DOMAIN, "next", {}, blocking=True)
    assert hass.states.get("sensor.hamusic_now").state == "loading"
    player(hass, "buffering")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.hamusic_now").state == "loading"
    player(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.hamusic_now").state == "playing"


async def test_launch_timeout(hass):
    await setup(hass)
    async_mock_service(hass, "script", "turn_on")
    player(hass, "idle")
    await hass.async_block_till_done()
    await hass.services.async_call(DOMAIN, "play_pause", {}, blocking=True)
    assert hass.states.get("sensor.hamusic_now").state == "loading"
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=30))
    await hass.async_block_till_done()
    doc = now_doc(hass)
    assert (doc["state"], doc["error"], doc["status"]) == ("idle", "unreachable", "error")


async def test_config_flow(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == "form"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CONF)
    assert result["type"] == "create_entry"
    assert result["data"]["player"] == "media_player.salon"


async def test_mute(hass):
    await setup(hass)
    mute = async_mock_service(hass, "media_player", "volume_mute")
    volume = async_mock_service(hass, "media_player", "volume_set")
    speakers = ["media_player.salon", "media_player.salon_2"]
    player(hass, supported_features=FEATURES | 8, volume_level=0.3)  # | VOLUME_MUTE
    hass.states.async_set("media_player.salon_2", "playing", {"is_volume_muted": False})
    await hass.async_block_till_done()
    doc = now_doc(hass)
    assert doc["can"]["mute"] and not doc["muted"]

    await hass.services.async_call(DOMAIN, "toggle_mute", {"display": "x"}, blocking=True)
    assert mute[-1].data == {"entity_id": speakers, "is_volume_muted": True}

    # Muted on every speaker: shown, and the next toggle brings the sound back
    player(hass, supported_features=FEATURES | 8, volume_level=0.3, is_volume_muted=True)
    hass.states.async_set("media_player.salon_2", "playing", {"is_volume_muted": True})
    await hass.async_block_till_done()
    assert now_doc(hass)["muted"]
    await hass.services.async_call(DOMAIN, "toggle_mute", {}, blocking=True)
    assert mute[-1].data["is_volume_muted"] is False

    # Moving the volume while muted brings the sound back too
    calls = len(mute)
    await hass.services.async_call(DOMAIN, "set_volume", {"level": "0.4"}, blocking=True)
    assert volume[-1].data["volume_level"] == 0.4
    assert len(mute) == calls + 1 and mute[-1].data["is_volume_muted"] is False
