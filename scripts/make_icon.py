"""Generates the app icon from scripts/ace_of_hearts.png (a rectangular
playing-card image, not square) and saves it as frontend/static/icon.ico
(multi-resolution, for the desktop .exe and browser favicon) plus a
standalone PNG for anywhere else that wants it. One-off/maintenance
script, not run by the app itself -- only needed again if the source
image changes. Uses Pillow, which isn't a direct project dependency but
is already pulled in transitively (endplay -> matplotlib -> pillow), so
no extra install is needed in this project's own venv.

Run: .venv\\Scripts\\python.exe scripts\\make_icon.py
"""
from pathlib import Path

from PIL import Image

SRC = Path(__file__).resolve().parent / "ace_of_hearts.png"
OUT_DIR = Path(__file__).resolve().parents[1] / "frontend" / "static"
MASTER_SIZE = 1024  # square master render; downsampled for the .ico's smaller entries


def make_square(img: Image.Image) -> Image.Image:
    """Pads a non-square source (this one's a card, ~4:5, not 1:1) onto a
    transparent square canvas sized to its longer side, centered -- an
    .ico's entries are always square, and cropping the card itself would
    either clip its rounded corners or cut into the pips/heart."""
    w, h = img.size
    size = max(w, h)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(img, ((size - w) // 2, (size - h) // 2), img if img.mode == "RGBA" else None)
    return canvas


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    source = Image.open(SRC).convert("RGBA")
    master = make_square(source).resize((MASTER_SIZE, MASTER_SIZE), Image.LANCZOS)
    master.save(OUT_DIR / "icon.png")
    sizes = [16, 24, 32, 48, 64, 128, 256]
    master.save(OUT_DIR / "icon.ico", sizes=[(s, s) for s in sizes])
    print(f"wrote {OUT_DIR / 'icon.ico'} and {OUT_DIR / 'icon.png'}")


if __name__ == "__main__":
    main()
