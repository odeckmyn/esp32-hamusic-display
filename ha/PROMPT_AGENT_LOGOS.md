# Prompt for the agent that has access to Home Assistant

Copy everything below the separator line.

---

You have access to my Home Assistant (HA OS). I want the logos of the radios shown by an ESPHome screen to be produced **automatically**: I will never copy a file by hand. You install this mechanism once, test it, then report back to me. Reply in English, in a direct style.

## Context

- `input_select.radio_agut` holds the list of stations (the `radio_agut` entity ids in this prompt are example entity ids from the author's setup; adapt them to yours). Its options are the displayed names, and this list can change at any time.
- `script.radio_agut_lancer` launches the selected station on `media_player.salon` (Music Assistant). That is where, or in what the script calls, the **stream URLs** of each station live. Find where they are defined and read them from there, without copying them elsewhere.
- The screen downloads `http://<HA>/local/radio_agut/stations.json`, then the PNG logos from the same folder. This folder maps to `/config/www/radio_agut/`.

## What the screen expects (contract to follow exactly)

`/config/www/radio_agut/stations.json`:

```json
{"version":1,"stations":[
  {"name":"FIP","logo":"fip.png","bg":"#E2007A"},
  {"name":"Radio Meuh","logo":"radio_meuh.png","bg":"#FFFFFF","placeholder_title":"Radiomeuh.com"}
]}
```

- `name`: exactly the text of the `input_select.radio_agut` option.
- `logo`: name of the PNG file in the same folder. Compute it with the following *slug*: lowercase; keep `a-z` and `0-9`; space, `-` and `_` become a single `_` (never leading, never doubled, never trailing); everything else is removed, accents included. For example "Le Mellotron" gives `le_mellotron.png`.
- `bg`: background color `#RRGGBB`, used behind the logo and for the tiles.
- `placeholder_title` (optional): placeholder title that the screen hides. Keep it as is when it exists.
- You may add other fields; the screen ignores them.
- Logos: **RGB PNG 480×480**, no transparency. The logo is centered on the `bg` background and takes up at most 76 % of the side. Small logos are upscaled (LANCZOS). If no logo is found, **do not write a file and omit `logo`**: the screen then shows a fallback tile.

Initial values, to carry over for the existing stations (backgrounds and placeholder title chosen by hand):

```json
{"version":1,"stations":[{"name":"FIP","logo":"fip.png","bg":"#E2007A"},{"name":"Radio Meuh","logo":"radio_meuh.png","bg":"#FFFFFF","placeholder_title":"Radiomeuh.com"},{"name":"Le Mellotron","logo":"le_mellotron.png","bg":"#000000"},{"name":"Groove Salad","logo":"groove_salad.png","bg":"#1E3A10"},{"name":"dublab","logo":"dublab.png","bg":"#FFFFFF"},{"name":"NTS 1","logo":"nts_1.png","bg":"#000000"}]}
```

## To build

1. **A Python sync script**, for example `/config/radio_agut/sync_logos.py`. It runs in the HA container (Pillow, PyYAML and requests are already installed there). For each option of `input_select.radio_agut`:
   - **Logo**: look it up on radio-browser.info, in this order:
     1. **by stream URL**, with `/json/stations/byurl?url=…` (try the URL as is, then without parameters);
     2. otherwise, by exact name, **checking** that the stream URL or the website domain matches (beware of namesakes: "NTS 1" returns "Northants 1");
     3. otherwise, from the station's website (`homepage`): `apple-touch-icon`, then `og:image`.

     Take the largest image, reject ICO and SVG if you cannot convert them cleanly, and format the result as described in the contract.
     Use a generic User-Agent, with no name or address. Pick the radio-browser server via `all.api.radio-browser.info`.
   - **Background `bg`**: keep the existing value if it is already set. Otherwise, derive it from the image, from the dominant color of the edge pixels; a transparent logo goes on `#1A1A1A`.
   - **Manual corrections**: an entry containing `"auto": false` is never modified, neither its logo nor its fields. This lets me fix a logo by hand.
   - **Lookup memory**: do not redo the lookup for a station already resolved, unless its stream URL has changed (keep a cache, for example `/config/radio_agut/cache.json`). A station that cannot be found is retried at most once a day.
   - **Writing**: write `stations.json` atomically (temporary file then rename). Create the `www/radio_agut` folder if it is missing. Do not delete the logos of stations removed from the list.
   - **End**: once everything is written, update `input_text.radio_agut_stations_rev` with a timestamp (see point 3). The screen watches this entity to reload.
   - **Errors**: network, timeouts (10 s per request), invalid images. A failing station does not block the others. Log clearly what was found, and where from.
2. **Triggering**:
   - on every change of the `input_select.radio_agut` options;
   - at HA startup;
   - once a day;
   - on demand, through a `script.radio_agut_regenerer_logos` script.

   Use `shell_command`, which has a 60 s limit: run the Python in the background if needed. Another method is fine too if it is cleaner in this installation. If HA *packages* are enabled, group everything in `/config/packages/radio_agut_logos.yaml`.
3. **The `input_text.radio_agut_stations_rev` entity** (max 32 characters), updated at the end of the sync. If the Python script cannot write it itself, do it in the automation, after the command.

## Rules

- **Do not modify** what exists: `input_select.radio_agut`, `script.radio_agut_lancer`, the BILRESA and Music Assistant automations. You only read them.
- Before any change to `configuration.yaml`, and before any HA **restart**, show me what you are going to do and wait for my approval. Reminder: HA only serves `/local/` if `/config/www` existed at startup. If you create this folder, HA must be restarted.
- Do not install a HACS integration if native tools are enough.

## Tests to run before handing back

1. Run a sync. Check that `http://<HA>/local/radio_agut/stations.json` responds and lists all current options.
2. Open each logo (`/local/radio_agut/<slug>.png`) and check: 480×480, PNG, logo **of the right radio**. For each station, tell me where the logo comes from (byurl, verified name, website, not found).
3. Add a test option to `input_select.radio_agut`, only after my approval, or simulate the trigger. Check that the sync starts on its own and that `input_text.radio_agut_stations_rev` changes. Then put everything back as it was.

## Expected report

- The files created or modified, with their paths.
- The entities created.
- The triggering method chosen.
- The table of stations: logo source and `bg`.
- How to fix a logo by hand (`"auto": false` and the file to replace).
- What remains to be done on my side.
