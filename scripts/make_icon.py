"""Generates the app icon (a stylized Ace of Hearts playing card) and saves
it as frontend/static/icon.ico (multi-resolution, for the desktop .exe and
browser favicon) plus a standalone PNG for anywhere else that wants it.
One-off/maintenance script, not run by the app itself -- only needed again
if the icon design changes. Uses Pillow, which isn't a direct project
dependency but is already pulled in transitively (endplay -> matplotlib
-> pillow), so no extra install is needed in this project's own venv.

Run: .venv\\Scripts\\python.exe scripts\\make_icon.py
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

RED = (179, 38, 30, 255)  # matches --red-suit in style.css
INK = (42, 42, 48, 255)
WHITE = (255, 255, 255, 255)

SIZE = 1024  # master render size; downsampled for the .ico's smaller entries
OUT_DIR = Path(__file__).resolve().parents[1] / "frontend" / "static"


def heart_points(cx: float, cy: float, scale: float, n: int = 200) -> list[tuple[float, float]]:
    """Classic parametric heart curve, sized/centered in canvas coordinates
    (y grows downward, so the curve's own y is negated to point the heart
    up the way it's drawn on a real card)."""
    points = []
    for i in range(n):
        t = 2 * math.pi * i / n
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        points.append((cx + x * scale, cy - y * scale))
    return points


def draw_card(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    margin = size * 0.04
    radius = size * 0.09
    draw.rounded_rectangle(
        [margin, margin, size - margin, size - margin],
        radius=radius,
        fill=WHITE,
        outline=INK,
        width=max(2, round(size * 0.012)),
    )

    draw.polygon(heart_points(size / 2, size * 0.56, size * 0.024), fill=RED)

    # Corner indices ("A" + a small pip), upper-left upright and lower-right
    # upside-down -- the standard playing-card corner-index layout.
    font_size = round(size * 0.15)
    try:
        font = ImageFont.truetype("georgia.ttf", font_size)
    except OSError:
        font = ImageFont.load_default(font_size)

    pad_x, pad_y = size * 0.1, size * 0.07
    pip_cx = pad_x + size * 0.045
    pip_cy = pad_y + font_size * 1.05 + size * 0.045

    # Top-left corner index, drawn directly (upright).
    draw_corner_index(draw, size, font, pad_x, pad_y, pip_cx, pip_cy)
    # Bottom-right is the same index rotated 180 -- drawn on its own
    # transparent layer at the SAME (top-left) coordinates and then
    # flipped as a whole image, which lands it in the opposite corner
    # without hand-computing rotated positions.
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw_corner_index(ImageDraw.Draw(layer), size, font, pad_x, pad_y, pip_cx, pip_cy)
    img.alpha_composite(layer.rotate(180))
    return img


def draw_corner_index(draw, size, font, pad_x, pad_y, pip_cx, pip_cy) -> None:
    """"A" plus a small heart pip below it. The pip is the same
    heart_points() polygon as the big center heart (just much smaller),
    not a text glyph -- the Unicode heart character (U+2665) rendered as a
    hollow ".notdef" box with the font available here, confirmed directly
    it wasn't a heart at all once rendered."""
    draw.text((pad_x, pad_y), "A", font=font, fill=RED, anchor="la")
    draw.polygon(heart_points(pip_cx, pip_cy, size * 0.0035), fill=RED)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    master = draw_card(SIZE)
    master.save(OUT_DIR / "icon.png")
    sizes = [16, 24, 32, 48, 64, 128, 256]
    master.save(
        OUT_DIR / "icon.ico",
        sizes=[(s, s) for s in sizes],
    )
    print(f"wrote {OUT_DIR / 'icon.ico'} and {OUT_DIR / 'icon.png'}")


if __name__ == "__main__":
    main()
