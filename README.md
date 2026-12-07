# ESP32 HAMusic Display

A 480×480 touch screen that shows what is playing in Home Assistant: cover art, station logo, title, artist,
progress, plus a grid of radio presets and a volume control.

The repository holds two parts:

- **`custom_components/esp32_hamusic_display`**: a Home Assistant integration (installable from the Home Assistant Marketplace, formerly HACS). It prepares
  everything the screen needs. It follows a media player such as Music Assistant, cleans up the metadata, fetches
  external sources (Radio France and Radio Meuh live metadata, cover search on iTunes and Deezer), resizes images and runs the
  commands.
- **ESPHome firmware** for a Seeed **SenseCAP Indicator D1** (ESP32-S3, 480×480 RGB panel, LVGL). It only displays
  what Home Assistant sends and forwards touch gestures.

```
 Music Assistant ─┐                  ┌─ Radio France (FIP…), Radio Meuh
 other players  ──┼─► HA integration ◄┼─ iTunes / Deezer (covers)
                  │                  └─ station logos
                  │
     display contract: 2 entities (JSON documents) + 7 actions + prepared images
                  │
           ESPHome screen (display only)
```

> **Status (December 2026).** The integration works and is tested (contract v2, images, Radio France and cover
> search, Spotify Liked Songs). The firmware only reads the integration's two entities and calls its actions. Version
> 0.4.0 runs on a real SenseCAP Indicator D1 against a production Home Assistant: Wi-Fi, HA connection, radio
> display, Radio Meuh metadata, the Spotify heart (like and unlike), swipes, and the physical button (volume slider,
> mute) are validated; the BILRESA wheel is still to be checked on the device.

## Home Assistant integration

### Install

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=odeckmyn&repository=esp32-hamusic-display&category=integration)

With the Marketplace (Home Assistant 2026.11 and later, the built-in successor of HACS): **Settings → Marketplace → Add
from link**, enter `odeckmyn/esp32-hamusic-display` (type *Integration* if asked), then download *ESP32 HAMusic
Display* and restart Home Assistant. The Marketplace installs the latest published GitHub release.

Manual: copy `custom_components/esp32_hamusic_display/` to `/config/custom_components/` and restart.

Then **Settings → Devices & services → Add integration → ESP32 HAMusic Display**:

| Option | Meaning |
|---|---|
| Followed player | The `media_player` to display (e.g. a Music Assistant player) |
| Volume players | Players whose volume the screen sets (defaults to the followed player) |
| Station list | An `input_select` (or `select`) whose options are the radio presets |
| Play script | A script that starts the selected station |
| Pre-roll | Optional `input_number`. When it is > 0, a pre-roll ad is playing |
| Logos folder | Folder (relative to `/config`) holding `stations.json` and the station logos. `stations.json` is re-read within 10 s of any change |
| Radio France stations | Station id = livemeta number, e.g. `fip=7, france_inter=1` |
| Volume min / max | Range the screen may set |

#### Optional: like tracks on Spotify

The screen can add the track on air to your Spotify **Liked Songs**, or remove it, with a heart on the banner. It
works for radios too (FIP, SomaFM…): the integration searches Spotify for the artist and title it shows.

1. On the [Spotify developer dashboard](https://developer.spotify.com/dashboard), use an app whose owner has
   Spotify Premium (the one of HA's Spotify integration is fine), with the redirect URI
   `https://my.home-assistant.io/redirect/oauth`. In Development Mode, your account must be in its *User Management*
   list (the owner always is).
2. In HA, **Settings → Devices & services → ⋮ → Application credentials → Add**: integration *ESP32 HAMusic
   Display*, then the app's Client ID and Client Secret (the same ones as HA's Spotify integration, if you reuse its
   app).
3. **Settings → Devices & services → ESP32 HAMusic Display → ⋮ → Reconfigure → Connect Spotify**, then allow access
   on Spotify (scopes `user-library-read` and `user-library-modify`).

Reconfigure also reconnects or disconnects Spotify. If Spotify stops accepting the authorization, HA asks you to
connect again. Without Spotify the heart is simply not shown. The integration only uses the library endpoints that
Spotify keeps for Development Mode apps (`/me/library`, since February 2026).

### What it provides

- **`sensor.hamusic_now`**: its single attribute `doc` is a JSON document holding everything the screen shows: state,
  context, title, artist, status line, live and ad flags, image URLs, colors, progress, volume and available commands.
  The document is only republished when its content changes.
- **`sensor.hamusic_presets`**: the preset grid as a JSON document (`id`, `name`, tile image, colors).
- **Actions**: `esp32_hamusic_display.play_pause`, `next`, `previous`, `play_preset` (`id`), `set_volume`
  (`level`), `toggle_mute` and `toggle_like` (Spotify Liked Songs).
- **Images**: served at `/api/esp32_hamusic_display/img/<hash>.jpg|png`, already sized for their slot. Covers are
  480×480 JPEG, logos are PNG at 300, 120 and 112 px (uniform margins trimmed, logo filling 76 % of the square). URLs are content hashes, and a cover is only published once it is
  ready. A new track waits up to 2 s for its cover, so title and cover change together; past that, the station logo
  shows until the cover is ready.

The full contract is in [PLAN_INTEGRATION.md](PLAN_INTEGRATION.md). A ready-made prompt for an agent with access to your
Home Assistant installs and checks the integration: [ha/PROMPT_AGENT_INSTALL.md](ha/PROMPT_AGENT_INSTALL.md).

## Firmware (ESPHome)

```bash
uv venv --python 3.13 .venv
```

```bash
uv pip install --python .venv/bin/python esphome==2026.11.2
```

```bash
cp secrets.yaml.example secrets.yaml
```

Fill in `secrets.yaml`: Wi-Fi, fallback access point password, API key (`openssl rand -base64 32`), OTA password and the
Home Assistant URL. The firmware reads `sensor.hamusic_now` and `sensor.hamusic_presets` (substitutions `now_entity` and
`presets_entity`), so the integration must be installed first. The screen speaks English or French: set the default
with the `language` substitution (`en` or `fr`); it can be changed on the settings screen. Texts live in
[include/lang_en.h](include/lang_en.h) and [include/lang_fr.h](include/lang_fr.h). Then build:

```bash
.venv/bin/esphome compile sensecap-radio.yaml
```

After adopting the device in Home Assistant, enable **"Allow the device to perform Home Assistant actions"** in its
ESPHome options. Without it, the screen displays but touch commands do nothing.

### Simulator

The same UI runs in a 480×480 desktop window (SDL), with the mouse as finger:

```bash
brew install sdl2
```

```bash
.venv/bin/esphome run sensecap-radio-sim.yaml
```

Colors, touch, backlight and memory can only be checked on the device.

## Development

### Development Home Assistant

`dev/run_dev_ha.py` starts a throwaway Home Assistant in `dev/ha` (a fake `media_player.salon`, a station list and a
play script) using the `.venv-ha` from the tests below, links the integration into it, onboards a `dev` user (credentials in `dev/ha/.dev_credentials`, ignored
by git), and adds the integration and the simulator as an ESPHome device on `127.0.0.1:6053`:

```bash
.venv-ha/bin/python dev/run_dev_ha.py
```

Point the simulator at it without touching `secrets.yaml`:

```bash
.venv/bin/esphome -s ha_url http://127.0.0.1:8123 run sensecap-radio-sim.yaml
```

The fake player is a `universal` media player: it forwards the cover, but not the title or artist.

### Tests

```bash
uv venv -p 3.14 .venv-ha
```

```bash
VIRTUAL_ENV=.venv-ha uv pip install pytest-homeassistant-custom-component
```

```bash
.venv-ha/bin/python -m pytest -q
```

Tests mock every external service. On each push, GitHub Actions runs `hassfest`, the Marketplace validation (`hacs/action`, still its name) and the tests.

Detailed documents: [SPEC.md](SPEC.md) (screen behavior), [PLAN_INTEGRATION.md](PLAN_INTEGRATION.md) (integration plan
and contract) and [docs/](docs/) (design review). The mockups are in [mockups/index.html](mockups/index.html).

## License

[GPL-3.0](LICENSE).
