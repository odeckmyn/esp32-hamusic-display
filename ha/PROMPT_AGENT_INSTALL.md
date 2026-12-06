# Prompt for the agent that has access to Home Assistant: installing the integration

Copy everything below the separator line. The `radio_agut` entity ids are the author's; adapt them to your setup.

---

You have access to my Home Assistant (HA OS). Install the **ESP32 HAMusic Display** integration, configure it, add
France Inter to my radios, check that it works, then report back to me. Reply in English, in a direct style.

## Rules

- **Do not remove or change the current logo system**: the `radio_agut_logos` package, `sync_logos.py`, its
  `shell_command` and `/config/www/radio_agut/` stay as they are. The integration reads that folder.
- **Ask me before starting any playback** (it would play in my living room) and before restarting HA.
- Back up every file you edit (copy it with a `.bak-YYYYMMDD` suffix) and list them in your report.
- If something does not match what this prompt describes, stop and tell me instead of improvising.

## 1. Install the integration

Preferred route, HACS: *HACS → ⋮ → Custom repositories*, URL `https://github.com/odeckmyn/esp32-hamusic-display`,
type *Integration*, then download **ESP32 HAMusic Display**. If HACS is not installed, copy the
`custom_components/esp32_hamusic_display` folder of that repository into `/config/custom_components/`.

Then restart HA (ask me first) and check the log has no error mentioning `esp32_hamusic_display`.

## 2. Add France Inter

- Find where `script.radio_agut_lancer` (or what it calls) defines the stream URL of each station. Add France Inter
  there, the same way as the others, with the stream `https://icecast.radiofrance.fr/franceinter-hifi.aac`. Check the URL
  answers (HTTP 200, audio content type) without playing it.
- Add the option `France Inter` to `input_select.radio_agut`, at the end of the list, wherever that helper is defined
  (YAML or UI).
- The logo sync runs when the list changes: check that `/config/www/radio_agut/stations.json` then has a
  `France Inter` entry and a `france_inter.png`. If not, run the sync once by hand and tell me what happened.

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
| Folder holding logos and stations.json | `www/radio_agut` |
| Radio France stations | `fip=7, france_inter=1` |

## 4. Check, without playing anything

- `sensor.hamusic_presets` exists; its `doc` attribute is JSON with one item per station, France Inter included, each
  with a `tile` path. Open one tile at `http://<HA>:<port><tile>` and check it is a PNG of the logo.
- `sensor.hamusic_now` exists; its state follows `media_player.salon` and its `doc` attribute is JSON.
- The five actions `esp32_hamusic_display.play_pause`, `next`, `previous`, `play_preset`, `set_volume` are listed in
  *Developer tools → Actions*.
- If I agree to a playback test: call `esp32_hamusic_display.play_preset` with `id: fip`. `sensor.hamusic_now` must go
  to `loading`, then `playing` with the track from Radio France and a `cover` path within a few seconds. Then call
  `esp32_hamusic_display.play_pause` to stop.

## 5. ESPHome device

If an ESPHome device for the screen (or its simulator) already exists, check that *Allow the device to perform Home
Assistant actions* is enabled in its options. Do not add or flash any device.

## Report

What you installed and how, the files you edited (with their backups), the `doc` of `sensor.hamusic_presets`, any
warning or error from the log, and anything you could not do.
