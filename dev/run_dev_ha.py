"""Starts a development Home Assistant, ready for the simulator (nothing to do by hand).

- Configuration: dev/ha/configuration.yaml (fake player, 7 stations), run in dev/ha.
- The repository's integration is linked into it (custom_components), reference logos are copied.
- On first start: creates a local account, then the "ESP32 HAMusic Display" and "ESPHome"
  entries (simulator on 127.0.0.1:6053, HA actions allowed).

Usage: .venv-ha/bin/python dev/run_dev_ha.py   (Ctrl-C to stop)
UI: http://127.0.0.1:8123 (account "dev", password in dev/ha/.dev_credentials).
"""

from __future__ import annotations

import json
import urllib.parse
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "dev" / "ha"
BASE = "http://127.0.0.1:8123"
CLIENT_ID = f"{BASE}/"
CREDENTIALS = CONFIG / ".dev_credentials"

HAMUSIC = {
    "player": "media_player.salon",
    "volume_players": ["media_player.salon"],
    "presets": "input_select.radio_stations",
    "play_script": "script.play_radio",
    "preroll": "input_number.preroll",
    "logos_dir": "www/radio_logos",
    "radio_france": "fip=7, france_inter=1",
    "volume_min": 0.02,
    "volume_max": 0.7,
}


def prepare() -> None:
    link = CONFIG / "custom_components" / "esp32_hamusic_display"
    link.parent.mkdir(exist_ok=True)
    if not link.exists():
        link.symlink_to(ROOT / "custom_components" / "esp32_hamusic_display", target_is_directory=True)
    logos = CONFIG / "www" / "radio_logos"
    logos.mkdir(parents=True, exist_ok=True)
    for f in (ROOT / "ha" / "www" / "radio_agut").iterdir():
        shutil.copy2(f, logos / f.name)


def request(method: str, path: str, data: dict | None = None, token: str | None = None, form: bool = False):
    headers = {}
    body = None
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else None


def wait_ready(proc: subprocess.Popen) -> None:
    for _ in range(300):
        if proc.poll() is not None:
            sys.exit("Home Assistant stopped during startup (see dev/ha/home-assistant.log)")
        try:
            urllib.request.urlopen(BASE + "/manifest.json", timeout=2)
            return
        except urllib.error.HTTPError:
            return  # the server is answering
        except OSError:
            time.sleep(1)
    sys.exit("Home Assistant not responding after 5 min")


def token_from_code(code: str) -> dict:
    return request("POST", "/auth/token", {"grant_type": "authorization_code", "code": code, "client_id": CLIENT_ID},
                   form=True)


def login() -> str:
    """Access token: creates the account on first start, otherwise logs in with the password."""
    if not CREDENTIALS.exists():
        password = secrets.token_urlsafe(16)
        result = request("POST", "/api/onboarding/users", {
            "client_id": CLIENT_ID, "name": "Dev", "username": "dev", "password": password, "language": "fr",
        })
        CREDENTIALS.write_text(json.dumps({"username": "dev", "password": password}))
        tokens = token_from_code(result["auth_code"])
        token = tokens["access_token"]
        for step in ("core_config", "analytics"):
            try:
                request("POST", f"/api/onboarding/{step}", {} if step == "core_config" else {"preferences": {}},
                        token=token)
            except urllib.error.HTTPError:
                pass
        try:
            request("POST", "/api/onboarding/integration", {"client_id": CLIENT_ID, "redirect_uri": CLIENT_ID},
                    token=token)
        except urllib.error.HTTPError:
            pass
        return token
    creds = json.loads(CREDENTIALS.read_text())
    flow = request("POST", "/auth/login_flow", {
        "client_id": CLIENT_ID, "handler": ["homeassistant", None], "redirect_uri": CLIENT_ID,
    })
    result = request("POST", f"/auth/login_flow/{flow['flow_id']}", {
        "client_id": CLIENT_ID, "username": creds["username"], "password": creds["password"],
    })
    return token_from_code(result["result"])["access_token"]


def entries(token: str) -> list[dict]:
    return request("GET", "/api/config/config_entries/entry", token=token)


def run_flow(token: str, handler: str, steps: list[dict]) -> dict:
    result = request("POST", "/api/config/config_entries/flow", {"handler": handler}, token=token)
    for data in steps:
        if result.get("type") != "form":
            break
        result = request("POST", f"/api/config/config_entries/flow/{result['flow_id']}", data, token=token)
    return result


def setup_entries(token: str) -> None:
    domains = {e["domain"]: e for e in entries(token)}
    if "esp32_hamusic_display" not in domains:
        result = run_flow(token, "esp32_hamusic_display", [HAMUSIC])
        print("ESP32 HAMusic Display integration:", result.get("type"), result.get("errors") or "")
    if "esphome" not in domains:
        result = run_flow(token, "esphome", [{"host": "127.0.0.1", "port": 6053}])
        print("ESPHome (simulator):", result.get("type"), result.get("reason") or result.get("errors") or "")
        if result.get("type") == "create_entry":
            entry_id = result["result"]["entry_id"]
            flow = request("POST", "/api/config/config_entries/options/flow", {"handler": entry_id}, token=token)
            request("POST", f"/api/config/config_entries/options/flow/{flow['flow_id']}",
                    {"allow_service_calls": True}, token=token)
            print("ESPHome: HA actions allowed for the simulator")
    elif "esphome" in domains:
        print("ESPHome already configured")


def main() -> None:
    prepare()
    proc = subprocess.Popen([str(Path(sys.executable).parent / "hass"), "-c", str(CONFIG)])
    try:
        wait_ready(proc)
        token = login()
        setup_entries(token)
        print(f"\nDevelopment HA ready: {BASE}  (Ctrl-C to stop)")
        proc.wait()
    except KeyboardInterrupt:
        pass
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(30)


if __name__ == "__main__":

    main()
