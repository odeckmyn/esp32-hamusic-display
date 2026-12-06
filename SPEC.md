# ESP32 HAMusic Display: specification v1

ESPHome firmware for a Seeed SenseCAP Indicator D1 (ref. 114993068) that shows the radio playing on the two HomePods in the living room. The IKEA BILRESA remote stays the main control; the screen shows what the remote does blindly and offers a few touch controls that go through the same Home Assistant objects.

Reference mockups: [mockups/index.html](mockups/index.html), variant **F · Station badge**.

## Hardware

| Item | Value | Source |
|---|---|---|
| SoC | ESP32-S3, 8 MB flash | Kubii product page, devices.esphome.io |
| PSRAM | octal 80 MHz, probably 8 MB | to confirm on first boot |
| Display | 480 × 480, ST7701S, `mipi_rgb` `model: SEEED-INDICATOR-D1` | ESPHome docs |
| Expander | PCA9535 (`pca9554`, 16 pins) at 0x20, I2C GPIO39/40 | devices.esphome.io |
| Touch | `ft5x06`, same I2C bus, `mirror_x` + `mirror_y` | devices.esphome.io |
| Backlight | `ledc` GPIO45 | devices.esphome.io |
| Button | GPIO38, inverted | devices.esphome.io |
| ESP32-S3 flash port | unknown (product page: 3 USB-C, brief: 2) | to check with `esptool chip_id` |

The RP2040 is not used.

## Architecture

- Dedicated LVGL config, native ESPHome components, Home Assistant API. No MQTT, no external C++ component.
- YAML lambdas drive the LVGL widgets. A single header, `include/radio.h`, groups stateless helper functions (decoding the option list received as text, ISO date, URL, color): they cannot be expressed in YAML and would otherwise be copied into several lambdas.
- The `esphome-media-player` package is not reused: archived repository, custom C++ components, different hardware.
- Layout: `sensecap-radio.yaml` (main), `packages/` (`hardware.yaml`, `network.yaml`, `ha.yaml`, `ui.yaml`), `include/radio.h`, `secrets.yaml.example`, `README.md`.
- ESPHome 2026.11.x installed in a local `.venv`.

## Home Assistant

Instance: address in `secrets.yaml` (`ha_url`). The `radio_agut` entity ids below (`input_select.radio_agut`, `script.radio_agut_lancer`, `input_number.radio_agut_volume_avant_pre_roll`, `input_text.radio_agut_stations_rev`, `www/radio_agut`) are example entity ids from the author's setup.

### Entities read

| Data | Entity / attribute |
|---|---|
| Current station | `input_select.radio_agut` (state) |
| List of stations, in order | `input_select.radio_agut`, `options` attribute |
| Title, artist | `media_player.salon`, `media_title`, `media_artist` |
| Cover art | `media_player.salon`, `entity_picture` (prefixed with the HA URL if relative) |
| Playback state | `media_player.salon` (state) |
| Volume | `media_player.salon`, `volume_level` |
| Progress | `media_position`, `media_position_updated_at`, `media_duration` |
| Pre-roll ad in progress | `input_number.radio_agut_volume_avant_pre_roll` > 0 (value = saved volume) |

### Actions called

| Gesture on screen | HA actions |
|---|---|
| Tap on a station | `input_select.select_option`, then `script.turn_on` → `script.radio_agut_lancer` |
| ⏯ | if `media_player.salon` is playing: `media_player.media_stop`; otherwise `script.radio_agut_lancer` (same logic as the BILRESA click) |
| ⏮ / ⏭ | `input_select.select_previous` / `select_next` with `cycle: true`, then `script.radio_agut_lancer` |
| Volume slider | `media_player.volume_set` on `media_player.salon` and `media_player.salon_2`, clamped between 0.02 and 0.70 |

### Station metadata: `stations.json`

File served by HA at `/local/radio_agut/stations.json`, next to the logos. Example: [ha/www/radio_agut/stations.json](ha/www/radio_agut/stations.json).

| Field | Role |
|---|---|
| `name` | Key, identical to the `input_select.radio_agut` option |
| `logo` | PNG file in the same folder; missing or empty: no logo |
| `bg` | Background behind the logo (badge, grid, full frame); missing: color derived from the name |
| `placeholder_title` | Placeholder title to hide (pre-roll ad), optional |
| `auto` | `false`: entry fixed by hand, never rewritten by the HA sync |

- The `input_select` remains the source of the list and its order. The JSON enriches it.
- **Station without a logo** (no `logo`, or image not found): fallback tile. Grid: the name on the station color. Full frame: the name in large type. Badge: the initials.
- Read at startup, on every change of the `input_select` options and on every change of `input_text.radio_agut_stations_rev`. This revision is appended to the logo URLs (`?v=…`) to force them to reload.

### Automatic logos on the HA side

The logos and `stations.json` are produced **by HA, with no manual copying**: a script looks up each station's logo on radio-browser.info by its stream URL, formats it (480×480 PNG, logo at 76 % on `bg`), writes `/config/www/radio_agut/`, then updates `input_text.radio_agut_stations_rev`. It runs when the list changes, when HA starts and once a day. Installed by an agent with access to HA: [ha/PROMPT_AGENT_LOGOS.md](ha/PROMPT_AGENT_LOGOS.md). The repository's `ha/www/radio_agut/` folder is now only a reference (hand-made logos for the mockups).

### HA prerequisites

1. In the ESPHome integration, check "Allow the device to perform Home Assistant actions".
2. Install the logo sync (see above).

## Screens

Horizontal swipe navigation between 3 screens (LVGL `tileview`), dots at the bottom.

### 1. Now playing (variant F)

- 480 × 480 cover art full frame, shown in full (contain, black background).
- 150 px bottom banner, black at a uniform 74 % opacity.
- 142 × 142 station badge at the bottom left, overlapping the banner, with the logo on its background.
- To the right of the badge: station name (27 px, bold), title (20 px), artist (17 px), status line.
- Without cover art (FIP, ad, loading, stopped): the station logo fills the frame and the badge is hidden.
- Text too long: one line with "…" (default choice; scrolling remains possible).

| State | Display |
|---|---|
| Radio with title | cover art, ICY title, « En direct » ("Live") pill |
| Radio without metadata (FIP) | full-frame logo, « Pas de titre annoncé » ("No title announced") |
| Pre-roll ad | full-frame logo, orange « Publicité » ("Advertisement") badge, placeholder title hidden, no cover art lookup |
| Station change | new station's logo as soon as the `input_select` changes, « Chargement… » ("Loading…") spinner |
| Track with duration | progress bar interpolated every second, elapsed time / duration |
| Wheel | volume banner for 2 s (value, bar 2 → 70 %); hidden during an ad |
| Tap | ⏮ ⏯ ⏭ for 4 s over the cover art |
| Stopped | content dimmed, then screen off |

The placeholder title (`Radiomeuh.com`) is also filtered by text, in addition to the ad indicator.

### 2. Radios

- 3 × 2 grid, logo on its background, name below. Current station outlined, equalizer icon.
- More than 6 stations: ▲ ▼ buttons and "1/2" at the top right (vertical swiping was ruled out: it conflicts with the tileview scrolling).
- Logos are loaded into 6 image slots reused from one page to the next.

### 3. Settings

- Volume (2 → 70 %, both HomePods). During an ad: slider greyed out, saved value shown, with the note « Réglable après la pub » ("Adjustable after the ad").
- Brightness.
- Sleep when stopped: 1 min, 5 min, 15 min, never.
- Footer: tracked entity, IP, 4-level Wi-Fi signal icon.

## Wi-Fi

- Credentials in `secrets.yaml`, compiled into the firmware (normal case).
- If the network cannot be found: fallback access point « SenseCAP Radio » + captive portal, to enter another network from a phone.
- `improv_serial`: configuration over USB from the browser (ESPHome Web) on first flash.
- No Wi-Fi entry on the screen: an LVGL touch keyboard is possible but costly for a rare use.
- The screen shows the status: IP and signal in the settings, « Wi-Fi perdu » ("Wi-Fi lost") / « Home Assistant injoignable » ("Home Assistant unreachable") message on the now-playing screen.

### Offline

On top of all screens, after a 20 s grace period at startup: « Wi-Fi perdu » (with the steps to use the fallback access point) or « Home Assistant injoignable » (Wi-Fi up, API disconnected).

## Backlight

- Playing: configured brightness (100 % by default).
- Stopped: 20 %, then off and `lvgl.pause` after the sleep delay.
- Wake: tap, station change, volume change, switch to playing.

## Memory (assuming 8 MB PSRAM)

| Item | Size |
|---|---|
| RGB565 framebuffer 480 × 480 | 460 KB |
| Cover art / large logo, `online_image` 480 × 480 RGB565 | 460 KB |
| Grid logos and badge, 7 × 120 × 120 RGB565 | 200 KB |
| Download buffer | 64 KB and up |
| LVGL buffer 25 % | 115 KB |
| **Total** | **about 1.3 MB** |

Fallback if the PSRAM is 2 MB or less: 360 × 360 cover art scaled up by LVGL.

## Out of scope for v1

- FIP track titles (Radio France API, sensor on the HA side).
- HA scripts shared between the remote and the screen.
- Detecting ads during playback.
- Dynamic colors derived from the cover art.

## To check during implementation

- Format of the `options` attribute received by ESPHome (serialized list).
- Actual `media_content_id` and `entity_picture` from Music Assistant for a radio.
- USB flash port and actual PSRAM size, once the device is in hand.
