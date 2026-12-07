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
- YAML lambdas drive the LVGL widgets. A single header, `include/radio.h`, holds the decoded documents and stateless helpers (URL, duration, color, initials): they cannot be expressed in YAML and would otherwise be copied into several lambdas.
- The `esphome-media-player` package is not reused: archived repository, custom C++ components, different hardware.
- Layout: `sensecap-radio.yaml` (main), `packages/` (`hardware.yaml`, `network.yaml`, `ha.yaml`, `ui.yaml`), `include/radio.h`, `secrets.yaml.example`, `README.md`.
- ESPHome 2026.11.x installed in a local `.venv`.

## Home Assistant

Since phase 4 the screen only talks to the **ESP32 HAMusic Display integration** (`custom_components/esp32_hamusic_display`). It knows no player, `input_select`, script or logo file: the integration chooses the player, cleans the metadata, fetches external sources (Radio France, cover search) and prepares the images. The full contract is in [PLAN_INTEGRATION.md](PLAN_INTEGRATION.md).

### Entities read

| Entity | Attribute | Content |
|---|---|---|
| `sensor.hamusic_now` | `doc` | JSON: state (`playing`, `paused`, `idle`, `loading`), kind, station name, title, artist, `hint` / `status` / `error` codes translated on screen, live / ad flags, image paths (`cover`, `logo`, `badge`), colors, progress (`duration`, `position`, `position_at`), volume and its range, `muted`, current preset, `can` flags, `liked` (Spotify) |
| `sensor.hamusic_presets` | `doc` | JSON: ordered list of presets (`id`, `name`, tile image, colors) |

- Each document carries `v` (contract version, 2) and `rev`. The firmware ignores a document whose version it does not know.
- Image paths are relative; the firmware prefixes them with `ha_url`. They are content hashes, so a path never changes meaning, and a cover is only published once it is ready (the station logo stays on screen until then).
- Progress is extrapolated locally every second from `position` and `position_at`.

### Actions called

All carry `display: <device name>`, so several screens can share one integration.

| Gesture on screen | Action |
|---|---|
| ⏯, tap on the stopped cover | `esp32_hamusic_display.play_pause` (cancels while loading, pauses/resumes a track, stops/restarts a radio) |
| ⏮ / ⏭ | `esp32_hamusic_display.previous` / `next` (previous/next preset for a radio, previous/next track otherwise) |
| Tap on a station | `esp32_hamusic_display.play_preset` with `id` |
| Volume slider, wheel | `esp32_hamusic_display.set_volume` with `level` (0–1, clamped by the integration) |
| ♡ on the banner | `esp32_hamusic_display.toggle_like` (Spotify Liked Songs) |
| Double press on the physical button, mute button of the volume slider | `esp32_hamusic_display.toggle_mute` |

Controls are hidden or disabled when the matching `can` flag is false.

### Station metadata and logos

Handled by the integration: `stations.json` and the logos stay in the folder set in its options (`www/radio_agut` for the author), and the integration serves them resized. See [ha/PROMPT_AGENT_LOGOS.md](ha/PROMPT_AGENT_LOGOS.md) for the existing HA-side logo sync.

### HA prerequisites

1. Install and configure the ESP32 HAMusic Display integration.
2. In the ESPHome integration, check "Allow the device to perform Home Assistant actions".

## Screens

Vertical swipe navigation between 3 screens stacked top to bottom (LVGL `tileview`), dots on the right edge.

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
| Station change | new station's logo as soon as the integration reports `loading`, « Chargement… » ("Loading…") spinner |
| Track with duration | progress bar interpolated every second, elapsed time / duration |
| Wheel | volume banner for 2 s (value, bar 2 → 70 %); hidden during an ad |
| Physical button (top right of the case) | press: modal volume slider (large vertical pill, value, mute button); while it is open, each press lowers the volume by 5 points. Closed by a tap on the dimmed background or after 5 s without a gesture. Double press: mute / unmute |
| Muted | red « Muet » ("Muted") badge at the top of every screen; in the slider, greyed pill and red button to bring the sound back; moving the slider brings it back too |
| Tap | ⏮ ⏯ ⏭ for 4 s over the cover art |
| Spotify connected, track found on Spotify | heart at the right of the banner: outline, or filled green when liked; a tap likes or unlikes, the heart flips at once and HA confirms |
| Horizontal swipe on the cover area | left: next station (next track for other sources), right: previous; the release does not count as a tap |
| Stopped | content dimmed, then screen off |

The placeholder title (`Radiomeuh.com`) is also filtered by text, in addition to the ad indicator.

### 2. Radios

- 3 × 2 grid, logo on its background, name below. Current station outlined in turquoise (4 px, inside the tile), equalizer icon. Tiles with a very dark background get a 2 px dark grey outline (`#3A3A3A`) so they do not merge into the black screen.
- More than 6 stations: ▲ ▼ buttons and "1/2" at the top right (vertical swiping is taken by the navigation between screens).
- Logos are loaded into 6 image slots reused from one page to the next.

### 3. Settings

- Volume (2 → 70 %, both HomePods). During an ad: slider greyed out, saved value shown, with the note « Réglable après la pub » ("Adjustable after the ad").
- Brightness.
- Language: English or Français (native names). Default from the `language` substitution; the choice is kept across reboots.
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
