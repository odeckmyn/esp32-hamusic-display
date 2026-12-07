# Prompt for a browser agent on Home Assistant: installing the integration

Written for an agent that drives the Home Assistant web UI in a browser (for example Claude in Chrome), with no shell
or file access. Copy everything below the separator line. The `radio_agut` entity ids are the author's; adapt them to
your setup.

---

You are driving my Home Assistant in this browser tab. Install the **ESP32 HAMusic Display** integration, configure
it, add France Inter to my radios, check that it works, then report back to me. Work only through the HA web UI.
Reply in English, in a direct style.

## Rules

- **Do not remove or change the current logo system**: the `radio_agut_logos` package, `sync_logos.py`, its
  `shell_command` and `/config/www/radio_agut/` stay as they are. The integration reads that folder.
- **Ask me before**: restarting HA, starting any playback (it would play in my living room), editing a YAML file,
  and any step not described here.
- **Never open an audio stream URL in a tab**: it would start playing.
- Before you edit a script or a helper, copy its current YAML (the editor's *⋮ → Edit in YAML*) into your report, so I
  can restore it.
- If something does not match what this prompt describes, stop and tell me instead of improvising.

## 0. Backup

*Settings → System → Backups → Backup now*, wait for it to finish, and note its name.

## 1. Install the integration through the Marketplace

HACS no longer exists: since 2026.11 it is built in as the **Marketplace**. *Settings → Marketplace → ⋮ → Custom
repositories → Add from link*: GitHub link `odeckmyn/esp32-hamusic-display`, type *Integration*, *Add*. Adding a
custom repository needs a GitHub connection (a device code): if asked, stop and let me do it. Then open **ESP32 HAMusic
Display** in the Marketplace and download it (latest version).

No restart is needed: the Marketplace loads the integration at once and may open its configuration form by itself. If
it does, fill it in as in step 3 now, then come back to step 2. Check *Settings → System → Logs* has no error
mentioning `esp32_hamusic_display`.

## 2. Add France Inter

- Open `script.radio_agut_lancer` (*Settings → Automations & scenes → Scripts*) and find where it gets the stream URL
  of each station (in the script itself, or in what it calls). Add France Inter there, the same way as the others,
  with the stream `https://icecast.radiofrance.fr/franceinter-hifi.aac` (already checked: it answers with AAC audio).
- Add the option `France Inter` at the end of `input_select.radio_agut` (*Settings → Devices & services → Helpers*).
- If either one is defined in YAML (the UI says it cannot be edited there), stop and tell me where it lives: I will
  tell you how to proceed.
- The logo sync runs when the list changes. Open `/local/radio_agut/stations.json` on this HA in a new tab: it must
  have a `France Inter` entry. Then open `/local/radio_agut/france_inter.png`. If either is missing, tell me.

## 3. Configure the integration

*Settings → Devices & services → Add integration → ESP32 HAMusic Display*:

| Field | Value |
|---|---|
| Followed player | `media_player.salon` |
| Players whose volume the display sets | `media_player.salon` and `media_player.salon_2` |
| Station list | `input_select.radio_agut` |
| Script that starts the selected station | `script.radio_agut_lancer` |
| Volume saved during the pre-roll ad | `input_number.radio_agut_volume_avant_pre_roll` |
| Minimum / maximum volume | 0.02 / 0.70 |
| Folder holding logos and stations.json | `www/radio_agut` (the default, `www/radio_logos`, is wrong here) |
| Radio France stations | `fip=7, france_inter=1` |

## 4. Check, without playing anything

In *Developer tools → States*:

- `sensor.hamusic_presets` exists. Its `doc` attribute is JSON with one item per station, France Inter included, each
  with a `tile` path. Open one tile path on this HA in a new tab: it must show the station logo.
- `sensor.hamusic_now` exists. Its state follows `media_player.salon`, and its `doc` attribute is JSON.

In *Developer tools → Actions*, the seven actions `esp32_hamusic_display.play_pause`, `next`, `previous`,
`play_preset`, `set_volume`, `toggle_mute` and `toggle_like` are listed. Do not run them.

Do not connect Spotify (*Reconfigure*): I do it myself, it needs my Spotify app's secret and my authorization.

If I agree to a playback test: run `esp32_hamusic_display.play_preset` with `id: fip`. Within a few seconds,
`sensor.hamusic_now` must go to `loading`, then `playing`, with the track from Radio France and a `cover` path in
`doc`. Then run `esp32_hamusic_display.play_pause` to stop.

## 5. ESPHome device

If an ESPHome device for the screen (or its simulator) exists, check in *Settings → Devices & services → ESPHome →
(device) → Configure* that *Allow the device to perform Home Assistant actions* is enabled. Do not add or flash any
device.

## Report

The backup name, what you installed, the YAML you copied before editing, the `doc` of `sensor.hamusic_presets`, any
warning or error from the log, and anything you could not do.
