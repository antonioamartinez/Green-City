"""Draw web/og-image.png, the preview picture link previews show for the map.

It is the census blocks coloured by canopy cover, with the same colours and
breaks as the map, so rerun it after scripts/build_web_data.py:

    pip install pillow
    python scripts/build_og_image.py
"""

import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WEB = Path(__file__).resolve().parents[1] / "web"
WIDTH, HEIGHT = 1200, 630  # the size Open Graph and X/Twitter cards expect
GREEN = "#1f5f2e"
# web/js/style.js: PALETTE and NO_DATA.
PALETTE = ["#f7fcb9", "#d9f0a3", "#addd8e", "#78c679", "#31a354", "#006837"]
NO_DATA = "#9e9e9e"


def colour(value, breaks):
    # Same step rule as colorExpression() in web/js/style.js.
    if not isinstance(value, (int, float)):
        return NO_DATA
    colours = [PALETTE[0]] + [
        PALETTE[round((i + 1) * (len(PALETTE) - 1) / len(breaks))] for i in range(len(breaks))
    ]
    return colours[sum(1 for b in breaks if value >= b)]


def main():
    meta = json.loads((WEB / "data" / "meta.json").read_text())
    blocks = json.loads((WEB / "data" / "blocks.geojson").read_text())
    breaks = meta["breaks"]["canopy_pct"]
    west, south, east, north = meta["bounds"]

    image = Image.new("RGB", (WIDTH, HEIGHT), "#ffffff")
    draw = ImageDraw.Draw(image)

    # Map on the right, in a plain lon/lat projection scaled for latitude.
    kx = math.cos(math.radians((south + north) / 2))
    box_left, box_top, box_size = 650, 25, HEIGHT - 50
    scale = box_size / max((east - west) * kx, north - south)
    off_x = box_left + (box_size - (east - west) * kx * scale) / 2

    def xy(lon, lat):
        return off_x + (lon - west) * kx * scale, box_top + (north - lat) * scale

    for feature in blocks["features"]:
        fill = colour(feature["properties"].get("canopy_pct"), breaks)
        rings = feature["geometry"]["coordinates"]
        if feature["geometry"]["type"] == "Polygon":
            rings = [rings]
        for polygon in rings:
            draw.polygon([xy(*p[:2]) for p in polygon[0]], fill=fill, outline="#ffffff")

    # Title on the left.
    draw.rectangle([0, 0, 610, HEIGHT], fill=GREEN)
    title = ImageFont.load_default(size=76)
    body = ImageFont.load_default(size=34)
    draw.text((60, 170), "GreenCity", font=title, fill="#ffffff")
    draw.text((60, 280), "Tree canopy, tree counts and", font=body, fill="#ffffff")
    draw.text((60, 325), "tree density for every census", font=body, fill="#ffffff")
    draw.text((60, 370), "block in Pasadena, CA", font=body, fill="#ffffff")

    out = WEB / "og-image.png"
    image.save(out, optimize=True)
    print(f"Wrote {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
