#!/usr/bin/env python3
"""Generate the PWA icons (180 / 192 / 512 px + maskable) with Pillow.

    python tools/generate_icons.py

The icon is drawn programmatically - a price tag with a downward arrow on the
app's dark blue background - so no binary assets have to be maintained by hand.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

OUT_DIR = Path(__file__).resolve().parent.parent / "static" / "icons"
BG = (15, 23, 42, 255)        # --bg
ACCENT = (251, 146, 60, 255)  # --accent
GOOD = (52, 211, 153, 255)    # --good

SIZES = [180, 192, 512]
SUPERSAMPLE = 4


def draw_icon(size: int, maskable: bool = False) -> Image.Image:
    """Draw one icon at ``size`` px (supersampled for smooth edges)."""
    s = size * SUPERSAMPLE
    image = Image.new("RGBA", (s, s), BG)
    draw = ImageDraw.Draw(image)

    # Maskable icons must keep their content inside the safe zone (80%).
    inset = s * 0.18 if maskable else s * 0.10
    box = (inset, inset, s - inset, s - inset)
    if not maskable:
        draw.rounded_rectangle(box, radius=s * 0.16, fill=(23, 32, 51, 255))

    cx = s / 2
    span = (box[2] - box[0])

    # Price tag body (rotated square with a cut corner) - drawn as a polygon.
    tag_w = span * 0.52
    tag_h = span * 0.52
    left = cx - tag_w / 2
    top = box[1] + span * 0.10
    cut = tag_w * 0.28
    draw.polygon(
        [
            (left + cut, top),
            (left + tag_w, top),
            (left + tag_w, top + tag_h),
            (left, top + tag_h),
            (left, top + cut),
        ],
        fill=ACCENT,
    )
    # Tag hole.
    hole_r = tag_w * 0.09
    hole_cx, hole_cy = left + cut * 0.95, top + cut * 0.95
    draw.ellipse(
        (hole_cx - hole_r, hole_cy - hole_r, hole_cx + hole_r, hole_cy + hole_r),
        fill=BG,
    )

    # Downward arrow = falling price.
    arrow_top = top + tag_h * 0.55
    arrow_bottom = box[3] - span * 0.06
    shaft_w = span * 0.10
    draw.rectangle(
        (cx - shaft_w / 2, arrow_top, cx + shaft_w / 2, arrow_bottom - span * 0.14),
        fill=GOOD,
    )
    head_w = span * 0.26
    draw.polygon(
        [
            (cx - head_w / 2, arrow_bottom - span * 0.16),
            (cx + head_w / 2, arrow_bottom - span * 0.16),
            (cx, arrow_bottom),
        ],
        fill=GOOD,
    )

    return image.resize((size, size), Image.LANCZOS)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for size in SIZES:
        path = OUT_DIR / f"icon-{size}.png"
        draw_icon(size).save(path, "PNG")
        print(f"zapisano {path}")
    maskable = OUT_DIR / "icon-512-maskable.png"
    draw_icon(512, maskable=True).save(maskable, "PNG")
    print(f"zapisano {maskable}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
