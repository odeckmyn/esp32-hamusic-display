# Plan: "ESP32 HAMusic Display" HA integration + display-only screen

## Goal

The screen only displays what HA gives it, ready to show. All the logic lives in HA, in a
`custom_components/esp32_hamusic_display` integration:
- which player to follow;
- metadata cleanup;
- external sources (FIP, cover art, logos);
- image resizing;
- commands sent to the player.

Tomorrow, a new source (Spotify, Sonos, another player) plugs into the integration. **The firmware does not change.**

```
 Music Assistant ─┐                 ┌─ Radio France (FIP)
 Spotify (later)  ┼─► integration ◄─┼─ iTunes / Deezer (cover art)
 other player   ──┘    HAMusic      └─ radio-browser (logos)
                          │
          display contract: 2 entities + actions + images
                          │
                     ESPHome screen (display only)
```

## 1. The display contract, v2 (the only common ground between HA and the screen)

Revised after the design review (`docs/AUDIT_2026-12-06.md`). **v2** (2026-12-06): the integration no longer writes
any human text. It sends codes (`hint`, `status`, `error`) that the screen translates into its own language, set on the
screen itself. A screen ignores a document whose `v` it does not know, so integration and firmware must be updated
together.

### Principle: one JSON document per entity, applied in one go

The native ESPHome API sends each attribute separately. A list arrives written the Python way, not as JSON.
Each entity therefore carries **a single `doc` attribute**: a complete JSON string, with a format version number `v`
and a revision `rev` that changes on every modification. The screen reads the document, checks `v`, then applies
**the whole document or nothing**. Track B's title can therefore never end up with track A's cover art.

Rules shared by both documents:
- **Publishing**: HA only publishes if the content changes.
- **Recorder**: `doc` is not recorded in the history.
- **Maximum size**: 2 KB for `now`, 4 KB for `presets`. Tests check this.

### `sensor.hamusic_now`: what is playing

The entity state is `playing`, `paused`, `buffering`, `loading`, `idle`, `off` or `unavailable`. The `doc` attribute
contains:

| Field | Example | Role on screen |
|---|---|---|
| `v`, `rev` | `2`, `42` | Format version, document revision |
| `state` | `playing` | Same as the entity state |
| `kind` | `radio` / `track` | Decided by HA (current station or track), not by the screen |
| `context` | `FIP` | Line 1 (station, playlist, album…) |
| `title`, `artist` | `Dolce Vita`, `Ryan Paris` | Lines 2 and 3: real metadata only, cleaned up, `""` if none |
| `hint` | `no_title` | What line 2 shows instead of the title: `loading`, `ad` (volume lowered until `ad_until`), `stopped`, `no_title`; `""` shows `title` and `artist` |
| `status` | `live` | Status line code: `loading`, `stopped` (tap to restart), `ad`, `live`, `error` (see `error`); `""` shows the progress bar |
| `live` | `true` | Red dot |
| `ad`, `ad_until` | `true`, `1796576000` | Pre-roll ad in progress, and expected resume time (Unix timestamp) |
| `error` | `unreachable` | Error code: the station did not start; `""` otherwise |
| `cover` | `/api/esp32_hamusic_display/img/<hash>.jpg` | 480x480 cover art: **published only once the file is ready** |
| `logo`, `badge` | `…/img/<hash>.png` | Station logo at 300 and at 120, published immediately |
| `bg`, `fg` | `#E2007A`, `#FFFFFF` | Fallback background and text |
| `duration`, `position`, `position_at` | `200`, `12.5`, `1796575900.1` | Progress: the screen extrapolates as long as `state` is `playing` |
| `volume`, `volume_min`, `volume_max` | `0.35`, `0.02`, `0.70` | Slider and its bounds |
| `preset` | `fip` | Stable identifier of the current station, `""` otherwise |
| `can` | `{"play_pause":true,"next":true,"previous":true,"volume":true,"mute":true,"like":true}` | Commands available with the current source. `mute`: the player can cut its sound. `like`: Spotify connected and the track found on Spotify |
| `liked` | `false` | The track is in the Spotify Liked Songs (meaningful when `can.like`) |
| `muted` | `false` | Sound cut on every volume player (`is_volume_muted`): the screen shows it explicitly |

**Image display**: the cover art if `cover` is set, otherwise the logo, otherwise the name on the `bg` background.
The logo therefore shows right away, and the cover art replaces it as soon as HA has prepared it.

### `sensor.hamusic_presets`: the grid

The state is `rev`. The `doc` attribute contains `{"v":2,"rev":"…","items":[{"id":"fip","name":"FIP","tile":"…","bg":"…","fg":"…"}]}`.
The `id` is the slug of the name. It stays the same if the list is reordered.

### Actions called by the screen

| Action | Data | Behavior |
|---|---|---|
| `play_pause` | | While loading: cancel. Radio playing: stop. Track playing: pause. Track paused: resume. Otherwise: restart the selected station. |
| `next`, `previous` | | Radio: next or previous station, then launch. Track: next or previous track. |
| `play_preset` | `id` | Selects and launches the station |
| `set_volume` | `level` (0–1) | Clamped by `volume_min` and `volume_max`, applied to all configured players |
| `toggle_mute` | | Cuts the sound of the volume players, or brings it back. Republished in every case, like `toggle_like`. `set_volume` also brings the sound back |
| `toggle_like` | | Adds the track on air to the Spotify Liked Songs, or removes it. The document is republished in every case, so a screen that flipped its heart ahead of time gets the real state back |

All actions accept an optional `display` field (ignored in v1), to later handle several screens and
rooms without changing the contract. Values received as text from ESPHome are converted.

The screen no longer knows `media_player.salon` or `input_select.radio_agut` (example entity ids from the author's setup). The firmware no longer has any hard-coded `entity_id`.

### Transitions

- **Loading**: after a launch, the state stays `loading` until the player plays **new content**
  (`media_content_id` or title changed, or switch to `playing`). After 25 s without that, loading ends and
  `error` is set. A more recent command replaces the previous one.
- **Late responses**: every metadata or cover art lookup carries the station and track that
  requested it. A response that arrives after a station or track change is ignored.
- **Pre-roll ad**: `ad` is true when the saved volume is > 0. `ad_until` = start of the ad + 45 s. During the
  ad, no cover art lookup.
- **Lost link**: the screen distinguishes a stopped player (`idle` / `off`), an `unavailable` player and HA unreachable. When
  HA comes back, it waits for a valid document before re-enabling the controls.

### Images

The integration serves them at `/api/esp32_hamusic_display/img/<hash>.<ext>`, without authentication. The hash covers
the **bytes served**: the address is immutable, and impossible to guess without knowing the content. No fixed address
of the "current cover art" kind exists, so no outsider can find out what is playing. The view only serves
files that are already prepared: a request on this address never triggers an outbound download.

Files are written in one go (atomic write), into a bounded cache, `/config/esp32_hamusic_display/cache`. A
file that is still referenced is not deleted. A missing image returns 404.

Formats:
- **cover art**: baseline JPEG, 480x480, center-cropped, no metadata;
- **logo**, **badge**, **grid tile**: opaque PNG, already composited on the `bg` background.

Outbound downloads are limited in size, pixels, duration and number of redirects. They run
outside the main HA event loop.

### ESP32 memory (to be measured on the device)

If everything is loaded at the same time, the images take about 1.25 MB in RGB565: double-buffered cover art, logo,
badge and 6 grid tiles. The ESP32 has 8 MB of PSRAM. On the D1 we will measure free memory, the largest free block and
the peaks, especially when changing station while the grid is loading. The cover art double buffer can
be dropped if needed.

## 2. Phases

### Phase 0: validate the contract

The contract above, reviewed and corrected, to be validated before writing any code.

### Phase 1: integration skeleton, developed and tested outside your HA

Code in `ha/custom_components/esp32_hamusic_display/`:
- **Configuration from the UI** (config flow): the player to follow (`media_player.salon`) and the list of stations
  (`input_select.radio_agut` to begin with).
- **Player tracking**: subscription to state changes, then computation of the contract.
- **Entities and actions**: the two sensors and the actions above.
- **Local test bench**: a development HA in a venv on the dev machine, with a demo player and
  `pytest-homeassistant-custom-component` tests. The ESPHome simulator connects to it. **Your HA is not touched.**

### Phase 2: images (done on 2026-12-06)

In place: the `images.py` module and the `view.py` view, with tests.
- **Logos**: until phase 3, they come from the current sync, `www/radio_agut/stations.json` and its 480
  PNGs. The folder is set in the options. The file is re-read at startup, when the list of stations changes, and
  every 10 min.
- **Cover art**: at most two prepared at a time. After a failure, no new attempt for 5 min.
- **Cache**: limited to 300 files, cleaned every 10 min.

Download, resizing with Pillow (already present in HA), on-disk cache, HTTP view, hashed addresses.

### Phase 3: enrichment (interchangeable "providers")

**Done on 2026-12-06** (`providers.py`, tested against the real services):
- **Radio France**: the feed is polled at the expected end of each track, every 10 to 90 s, only during
  playback. FIP works. The **France Inter livemeta feed is stale**: it is ignored as long as no step is
  in progress. For Inter, we will need the official Radio France API, which requires a key, or whatever Music Assistant provides.
- **Radio Meuh** (added on 2026-12-07): the stream's ICY title is often wrong (`Force 02 - y I`). The
  station's own player reads `radiomeuh.com/storage/curtrack.json` (title, artist, album, cover, `expire` =
  seconds left), which wins. Polled at the end of each track; an apostrophe sent as `?` (`Don?t`) is
  restored; a feed more than 2 min past its end is ignored. Recognized by the station name (`Radio Meuh`).
- **Dedicated cover that fails to load** (Radio France or Radio Meuh): the usual iTunes/Deezer search takes over.
- **Cover art lookup**: iTunes, then Deezer as a fallback. The result must match the main artist and the
  title. Results are kept in memory, failures included. Out of 3 real tracks, 2 cover arts were found.
- **Still to do, in phase 3b**: take over the logo sync (`sync_logos.py`). The script must first be retrieved
  from HA, to keep `auto: false`, the backgrounds, the placeholder titles and the lookups already done. Until then, the
  logos come from `stations.json`.

- **Music Assistant cleanup**: `None`, stream file name, artist equal to the station name, spurious metadata.
  This is the logic currently in `radio.h` and `ha.yaml`.
- **Station-specific metadata**: for FIP, `api.radiofrance.fr/livemeta/pull/7` (title, artist, 400x400
  cover art, track start and end). The link between a station and its source is set in the options.
- **Missing cover art**: iTunes lookup from the artist and title, then Deezer as a fallback, with an
  in-memory cache.
- **Station logos**: takeover of `sync_logos.py` (radio-browser, station website, manual correction possible).
- **Ads**: takeover of the pre-roll logic (`input_number.radio_agut_volume_avant_pre_roll`).

### Phase 4: display-only firmware (done)

- **`packages/ha.yaml` rewritten**: reads the two sensors, loads the 4 image types, calls the
  `esp32_hamusic_display.*` actions.
- **`include/radio.h` reduced**: the decoded documents (`radio::now()`, `radio::presets()`) and small helpers (URL, duration, color, initials).
- **Simplifications**: no more `stations.json`, no more logo file naming rule, no more station
  map. The `media_player`, `stations_select` and `assets_url` substitutions go away; only the HA address remains.
- **Verification**: both firmwares compile; the simulator ran against the development HA (`dev/run_dev_ha.py`): documents received, grid tiles, logo, badge and FIP cover downloaded, play / next / stop / volume through the actions. Not yet validated on the device.

### Phase 5: installation in your HA (only if you ask for it)

- **Done on 2026-12-06** (v0.1.1 from the Marketplace): integration configured, France Inter added, logo sync kept.
  Remaining: playback test from the integration's actions, and flashing the device.

- **Installation by your HA agent**: [ha/PROMPT_AGENT_INSTALL.md](ha/PROMPT_AGENT_INSTALL.md) is written for a browser
  agent (Claude in Chrome) on the HA web UI: backup, Marketplace install, France Inter, configuration, checks without playing
  anything unless you agree.
- **France Inter** added to the list of stations **and** to the `radio_agut_lancer` script.
- **Old system kept in parallel** until acceptance testing on the device: `radio_agut_logos` package, `sync_logos.py`,
  `shell_command`. Then we remove it.
- **Device flashed** only at your request.

### Phase 6: later

Other players as sources (Spotify, AirPlay…): the integration follows whichever is playing, or the one selected.
Several screens and several rooms can also be handled. The contract does not change.

## 3. Decisions (2026-12-06)

1. **Name**: "ESP32 HAMusic Display". The HA domain cannot contain hyphens, hence `esp32_hamusic_display`, and the
   actions are named `esp32_hamusic_display.play_pause`, etc. Entities keep short names: `sensor.hamusic_now`
   and `sensor.hamusic_presets`.
2. **Stations**: we keep `input_select.radio_agut`, and **add France Inter**. This addition will happen at installation
   in HA (phase 5), since it requires changing HA. Its metadata comes from `livemeta/pull/1`, whose response has been
   verified.
3. **Installation**: through the Marketplace (built into HA since 2026.11, formerly HACS). It installs published GitHub
   releases, so a release must exist first. The repository is public on GitHub (`odeckmyn/esp32-hamusic-display`), and a direct copy
   to `/config/custom_components/` remains possible for a first test.
4. **Firmware**: not used yet, so we switch over in one go, with no transition period.
