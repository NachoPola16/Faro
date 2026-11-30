# /// script
# requires-python = ">=3.13"
# dependencies = ["pillow"]
# ///
"""Generate the provisional icon set from a single geometry (a lighthouse whose light shows the state).

    uv run tools/make_icons.py            # writes assets/

Outputs (no text, no product name, so renaming the project never touches them):
  icon.svg                      application icon (brand colour)
  icon-{green,amber,red,gray}.svg
  icon.ico                      Windows icon, 16..256 px
  png/icon-<size>.png           application icon, 16..512 px
  png/tray-<state>-<size>.png   tray icons, 16/24/32/48 px (simplified shape: it must read at 16 px)
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

STATES = {"green": "#22c55e", "amber": "#f59e0b", "red": "#ef4444", "gray": "#9ca3af"}
BRAND = "#38bdf8"
TOWER, STRIPE, OUTLINE, ROOF, BASE = "#cbd5e1", "#94a3b8", "#334155", "#64748b", "#475569"
VIEW = 64  # drawing grid: 64 x 64

# A shape is (kind, geometry, fill, stroke_colour, stroke_width, alpha); kind is "poly" or "circle".
Shape = tuple


def shapes(color: str, simple: bool) -> list[Shape]:
    if simple:  # for 16-24 px: fat tower and a big light, no rays
        return [
            ("poly", [(12, 58), (52, 58), (52, 62), (12, 62)], BASE, None, 0, 1.0),
            ("poly", [(24, 30), (40, 30), (45, 58), (19, 58)], TOWER, OUTLINE, 3, 1.0),
            ("circle", (32, 20, 11), color, OUTLINE, 3, 1.0),
        ]
    return [
        ("poly", [(27, 18), (2, 9), (2, 30), (27, 22)], color, None, 0, 0.35),  # beams
        ("poly", [(37, 18), (62, 9), (62, 30), (37, 22)], color, None, 0, 0.35),
        ("poly", [(14, 58), (50, 58), (50, 62), (14, 62)], BASE, None, 0, 1.0),  # rock
        ("poly", [(25, 26), (39, 26), (43, 58), (21, 58)], TOWER, OUTLINE, 1.2, 1.0),  # tower
        ("poly", [(24, 34), (40, 34), (40.75, 40), (23.25, 40)], STRIPE, None, 0, 1.0),
        ("poly", [(22.5, 46), (41.5, 46), (42.25, 52), (21.75, 52)], STRIPE, None, 0, 1.0),
        ("poly", [(22, 24), (42, 24), (42, 27), (22, 27)], OUTLINE, None, 0, 1.0),  # gallery
        ("poly", [(27, 14), (37, 14), (37, 24), (27, 24)], color, OUTLINE, 1.2, 1.0),  # lantern
        ("poly", [(25, 14), (32, 6), (39, 14)], ROOF, OUTLINE, 1.2, 1.0),  # roof
    ]


def to_svg(color: str) -> str:
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {VIEW} {VIEW}" width="{VIEW}" height="{VIEW}">']
    for kind, geo, fill, stroke, width, alpha in shapes(color, simple=False):
        attrs = f'fill="{fill}"'
        if alpha < 1:
            attrs += f' fill-opacity="{alpha}"'
        if stroke:
            attrs += f' stroke="{stroke}" stroke-width="{width}" stroke-linejoin="round"'
        if kind == "poly":
            pts = " ".join(f"{x:g},{y:g}" for x, y in geo)
            out.append(f'  <polygon points="{pts}" {attrs}/>')
        else:
            cx, cy, r = geo
            out.append(f'  <circle cx="{cx}" cy="{cy}" r="{r}" {attrs}/>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def rgba(hex_color: str, alpha: float = 1.0) -> tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(round(255 * alpha))


def to_png(color: str, size: int, simple: bool) -> Image.Image:
    ss = 8  # supersampling
    scale = size * ss / VIEW
    canvas = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    for kind, geo, fill, stroke, width, alpha in shapes(color, simple):
        layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        if kind == "poly":
            pts = [(x * scale, y * scale) for x, y in geo]
            draw.polygon(pts, fill=rgba(fill, alpha))
            if stroke:
                draw.line(pts + [pts[0]], fill=rgba(stroke), width=max(1, round(width * scale)), joint="curve")
        else:
            cx, cy, r = (v * scale for v in geo)
            draw.ellipse(
                (cx - r, cy - r, cx + r, cy + r),
                fill=rgba(fill, alpha),
                outline=rgba(stroke) if stroke else None,
                width=max(1, round(width * scale)),
            )
        canvas = Image.alpha_composite(canvas, layer)
    return canvas.resize((size, size), Image.LANCZOS)


def main() -> int:
    root = Path(__file__).resolve().parents[1] / "assets"
    (root / "png").mkdir(parents=True, exist_ok=True)

    (root / "icon.svg").write_text(to_svg(BRAND), encoding="utf-8", newline="\n")
    for name, color in STATES.items():
        (root / f"icon-{name}.svg").write_text(to_svg(color), encoding="utf-8", newline="\n")

    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        to_png(BRAND, size, simple=size <= 24).save(root / "png" / f"icon-{size}.png")
    for name, color in STATES.items():
        for size in (16, 24, 32, 48):
            to_png(color, size, simple=True).save(root / "png" / f"tray-{name}-{size}.png")

    sizes = (16, 24, 32, 48, 64, 128, 256)
    to_png(BRAND, 256, simple=False).save(root / "icon.ico", sizes=[(s, s) for s in sizes])
    print(f"wrote {sum(1 for _ in root.rglob('*') if _.is_file())} files in {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
