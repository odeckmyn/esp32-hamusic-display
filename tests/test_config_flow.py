"""Spotify connection: OAuth through "Reconfigure", stored in the single entry."""

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.application_credentials import ClientCredential, async_import_client_credential
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.setup import async_setup_component

from custom_components.esp32_hamusic_display.const import DOMAIN
from custom_components.esp32_hamusic_display.spotify import AUTHORIZE_URL, TOKEN_URL

CONF = {
    "player": "media_player.salon",
    "presets": "input_select.radio_stations",
    "play_script": "script.play_radio",
    "volume_min": 0.02,
    "volume_max": 0.7,
}
TOKEN = {"refresh_token": "r", "access_token": "a", "type": "Bearer", "expires_in": 3600}


async def entry_with_credentials(hass, data=CONF):
    hass.states.async_set("input_select.radio_stations", "FIP", {"options": ["FIP"]})
    hass.states.async_set("media_player.salon", "idle", {})
    assert await async_setup_component(hass, "application_credentials", {})
    await async_import_client_credential(hass, DOMAIN, ClientCredential("client-id", "secret", "Spotify"))
    entry = MockConfigEntry(domain=DOMAIN, data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def authorize(hass, hass_client_no_auth, aioclient_mock, result):
    assert result["type"] is FlowResultType.EXTERNAL_STEP
    assert result["url"].startswith(AUTHORIZE_URL)
    assert "user-library-modify" in result["url"] and "user-library-read" in result["url"]
    state = config_entry_oauth2_flow._encode_jwt(
        hass, {"flow_id": result["flow_id"], "redirect_uri": "https://example.com/auth/external/callback"}
    )
    client = await hass_client_no_auth()
    resp = await client.get(f"/auth/external/callback?code=abcd&state={state}")
    assert resp.status == 200
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    return await hass.config_entries.flow.async_configure(result["flow_id"])


async def test_connect_then_disconnect(hass, hass_client_no_auth, aioclient_mock, current_request_with_host):
    entry = await entry_with_credentials(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "spotify_connect"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    result = await authorize(hass, hass_client_no_auth, aioclient_mock, result)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "spotify_connected"
    assert entry.data["token"]["access_token"] == "a"
    assert entry.data["player"] == "media_player.salon"  # settings kept
    await hass.async_block_till_done()
    assert entry.runtime_data.spotify is not None  # reloaded by the update listener
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1

    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "spotify_disconnect"})
    assert result["reason"] == "spotify_disconnected"
    assert "token" not in entry.data and "auth_implementation" not in entry.data
    await hass.async_block_till_done()
    assert entry.runtime_data.spotify is None
    assert entry.data["player"] == "media_player.salon"


async def test_reauth(hass, hass_client_no_auth, aioclient_mock, current_request_with_host):
    entry = await entry_with_credentials(
        hass, {**CONF, "auth_implementation": DOMAIN, "token": {**TOKEN, "access_token": "old"}}
    )
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    result = await authorize(hass, hass_client_no_auth, aioclient_mock, result)
    assert result["reason"] == "spotify_connected"
    assert entry.data["token"]["access_token"] == "a"


async def test_token_refresh_does_not_reload(hass):
    entry = await entry_with_credentials(hass, {**CONF, "auth_implementation": DOMAIN, "token": TOKEN})
    engine = entry.runtime_data
    hass.config_entries.async_update_entry(entry, data={**entry.data, "token": {**TOKEN, "access_token": "new"}})
    await hass.async_block_till_done()
    assert entry.runtime_data is engine
    hass.config_entries.async_update_entry(entry, options={**CONF, "volume_max": 0.5})
    await hass.async_block_till_done()
    assert entry.runtime_data is not engine
