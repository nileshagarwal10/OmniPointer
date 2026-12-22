"""Draws OmniPointer's app icons (the website's favicon design) with Pillow.

    python scripts/make_icons.py

Writes omnipointer/assets/icon-*.png (window icons), packaging/icons/OmniPointer.ico (Windows),
packaging/icons/OmniPointer.icns + icon-1024.png (macOS: the shape sits inside Apple's icon grid margin) and
packaging/icons/banner.bmp + dialog.bmp (the Windows installer's pictures).
"""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ARROW = [(15, 9), (15, 37), (22, 30), (27, 41), (32, 39), (27, 28), (37, 28)]   # in a 48-unit square
TOP, BOTTOM = (0x3B, 0x82, 0xF6), (0x22, 0xD3, 0xEE)
SS = 4   # supersampling for smooth edges


def draw(size: int, inset: float = 0.0, radius: float = 11 / 48) -> Image.Image:
    """The icon at `size` pixels; `inset` is the empty margin around the shape (a fraction of the size)."""
    big = size * SS
    pad = round(big * inset)
    side = big - 2 * pad
    grad = Image.new("RGB", (side, side))
    px = grad.load()
    for y in range(side):
        for x in range(side):
            t = (x + y) / (2 * side - 2) if side > 1 else 0
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(TOP, BOTTOM))
    mask = Image.new("L", (side, side), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side - 1, side - 1), radius=round(side * radius), fill=255)
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    img.paste(grad, (pad, pad), mask)
    unit = side / 48
    arrow = [(pad + x * unit, pad + y * unit) for x, y in ARROW]
    d = ImageDraw.Draw(img)
    d.polygon(arrow, fill=(255, 255, 255, 255))
    # A closed line with rounded joins: polygon outlines leave gaps at the arrow's sharp corners.
    d.line(arrow + arrow[:2], fill=(11, 15, 23, 255), width=max(1, round(1.5 * unit)), joint="curve")
    return img.resize((size, size), Image.LANCZOS)


def installer_art(out: Path) -> None:
    """The Windows installer's pictures: the top banner (493x58) and the welcome/finish side panel (493x312;
    the installer's text is drawn on its white right part)."""
    banner = Image.new("RGB", (493, 58), "white")
    icon = draw(44)
    banner.paste(icon, (493 - 44 - 8, 7), icon)
    banner.save(out / "banner.bmp")
    panel = Image.new("RGB", (493, 312), "white")
    side = Image.new("RGB", (164, 312))
    px = side.load()
    for y in range(312):
        for x in range(164):
            t = (x / 163 * 0.4 + y / 311 * 0.6)
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(TOP, BOTTOM))
    panel.paste(side, (0, 0))
    big = draw(112)
    panel.paste(big, ((164 - 112) // 2, 70), big)
    panel.save(out / "dialog.bmp")


def main():
    assets = ROOT / "omnipointer" / "assets"
    out = ROOT / "packaging" / "icons"
    assets.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 48, 64, 128):
        draw(size).save(assets / f"icon-{size}.png", optimize=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    draw(256).save(out / "OmniPointer.ico", sizes=[(s, s) for s in sizes])
    mac = draw(1024, inset=100 / 1024, radius=185 / 824)
    mac.save(out / "icon-1024.png", optimize=True)
    mac.save(out / "OmniPointer.icns")
    installer_art(out)
    print("icons written to", assets, "and", out)


if __name__ == "__main__":
    main()
