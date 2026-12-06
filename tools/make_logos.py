"""Génère les logos carrés (480x480, fond intégré) à copier dans /config/www/radio_agut/.

Usage : .venv/bin/python tools/make_logos.py
Sources : mockups/assets/logo_*.png, couleurs de fond : ha/www/radio_agut/stations.json
"""
import json
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "ha" / "www" / "radio_agut"
SRC = {
    "fip.png": "logo_fip.png",
    "radio_meuh.png": "logo_meuh.png",
    "le_mellotron.png": "logo_mellotron.png",
    "groove_salad.png": "logo_groove.png",
    "dublab.png": "logo_dublab.png",
    "nts_1.png": "logo_nts.png",
}
SIZE, RATIO = 480, 0.76

stations = json.loads((OUT / "stations.json").read_text())["stations"]
for st in stations:
    src = ROOT / "mockups" / "assets" / SRC[st["logo"]]
    bg = st.get("bg", "#000000")
    canvas = Image.new("RGB", (SIZE, SIZE), bg)
    logo = Image.open(src).convert("RGBA")
    box = int(SIZE * RATIO)
    k = min(box / logo.width, box / logo.height)
    logo = logo.resize((round(logo.width * k), round(logo.height * k)), Image.LANCZOS)
    canvas.paste(logo, ((SIZE - logo.width) // 2, (SIZE - logo.height) // 2), logo)
    canvas.save(OUT / st["logo"], optimize=True)
    print(st["logo"], logo.size, bg)
