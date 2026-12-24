"""Draws OmniPointer's icons, and the pictures around them, from its crest: packaging/icons/crest.png.

    python scripts/make_icons.py

The crest is OmniPointer's logo from the MLife brand kit (k-crest-tools/omnipointer-app-icon-3d-1024.png), with its
navy half turned black, as on the website, and its white background made see-through. The app icon is the crest on a
light tile with a thin gold edge, like the logo on the website's dark theme. Writes:

* omnipointer/assets/icon-*.png: the desktop app's window icons, and the logo in its header and on the layout page
* packaging/icons/OmniPointer.ico (Windows), OmniPointer.icns + icon-1024.png (macOS: the tile on Apple's icon
  grid) and banner.bmp + dialog.bmp (the Windows installer's pictures)
* the Android app's icon, android/app/src/main/res/mipmap-*/ic_launcher_*.png: the crest in front of
  drawable/ic_launcher_background.xml, and the one-colour crest for Android 13's themed icons. And its Android TV /
  Fire TV banner, drawable-xhdpi/banner.png and drawable-xxxhdpi/banner.png
* website/favicon-64.png, apple-touch-icon.png and favicon.svg (the NAS homepage's tile, scripts/deploy-nas.ps1)
* packaging/play/icon-512.png and feature-graphic-1024x500.png: the Google Play store listing's icon and banner

Needs Pillow. The lettering is in the website's fonts (website/fonts).
"""
import base64
import io
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ICONS = ROOT / "packaging" / "icons"
RES = ROOT / "android" / "app" / "src" / "main" / "res"
WEB = ROOT / "website"
CREST = Image.open(ICONS / "crest.png").convert("RGBA")
LIGHT = ((255, 255, 255), (228, 228, 228))   # the tile: white at the top left to light grey at the bottom right
DARK = ((26, 26, 26), (11, 11, 11))          # the installer's side panel and the TV banner
EDGE = (220, 181, 108, 140)                  # the tile's thin gold edge
GOLD = (220, 181, 108)                       # gold lettering on black, as on the website's dark theme
SS = 4                                       # shapes are drawn this many times bigger, for smooth edges
DENSITIES = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}


def gradient(size, colours) -> Image.Image:
    """colours[0] at the top left to colours[1] at the bottom right, mostly downwards (the website's 160deg)."""
    w, h = size
    down = Image.linear_gradient("L").resize((w, h), Image.BILINEAR)
    across = Image.linear_gradient("L").transpose(Image.Transpose.TRANSPOSE).resize((w, h), Image.BILINEAR)
    t = Image.blend(across, down, 0.73)
    a, b = colours
    return Image.merge("RGB", [t.point(lambda v, i=i: round(a[i] + (b[i] - a[i]) * v / 255)) for i in range(3)])


def tile(size: int, radius: float = 0.22, edge: bool = True) -> Image.Image:
    """The light tile, `size` pixels square, its corners rounded by `radius` of its size."""
    big = size * SS
    box, r = (0, 0, big - 1, big - 1), round(big * radius)
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=r, fill=255)
    out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    out.paste(gradient((big, big), LIGHT), (0, 0), mask)
    if edge:
        ring = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        ImageDraw.Draw(ring).rounded_rectangle(box, radius=r, outline=EDGE, width=max(SS, round(big * 0.018)))
        out.alpha_composite(ring)
    return out.resize((size, size), Image.LANCZOS)


def crest(height: int, source: Image.Image = CREST) -> Image.Image:
    return source.resize((max(1, round(source.width * height / source.height)), height), Image.LANCZOS)


def icon(size: int, radius: float = 0.22, edge: bool = True, fill: float = 0.0) -> Image.Image:
    """The app icon, `size` pixels square: the crest, `fill` of the tile's height, on the light tile. Up to 24 px
    the crest is bigger and there's no gold edge (it would take a pixel from the crest); small icons are sharpened."""
    tiny = size <= 24
    if tiny:
        radius, edge = 0.18, False
    fill = fill or (0.94 if tiny else 0.8 if size <= 48 else 0.74)
    out = tile(size, radius, edge)
    c = crest(round(size * fill))
    out.alpha_composite(c, ((size - c.width) // 2, (size - c.height) // 2))
    if size <= 64:
        sharp = out.convert("RGB").filter(ImageFilter.UnsharpMask(radius=0.7, percent=90 if tiny else 50, threshold=0))
        sharp.putalpha(out.getchannel("A"))
        out = sharp
    return out


def mac_icon() -> Image.Image:
    """macOS: 1024 px, with the tile 824 px wide on Apple's icon grid and a soft shadow under it."""
    size, body, radius = 1024, 824, 0.225
    off = (size - body) // 2
    shade = Image.new("L", (size, size), 0)
    ImageDraw.Draw(shade).rounded_rectangle((off, off + 12, off + body - 1, off + body + 11),
                                            radius=round(body * radius), fill=80)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 255))
    out.putalpha(shade.filter(ImageFilter.GaussianBlur(14)))
    out.alpha_composite(icon(body, radius), (off, off))
    return out


def font(name: str, size: float, weight: int) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(WEB / "fonts" / f"mlife-{name}.woff2"), size)
    f.set_variation_by_axes([weight])
    return f


def spaced(draw, x, baseline, text, f, fill, tracking, centre=False):
    """Writes `text` on `baseline` from `x` (or centred on it), with `tracking` pixels between its letters."""
    widths = [f.getlength(ch) for ch in text]
    if centre:
        x -= (sum(widths) + tracking * (len(text) - 1)) / 2
    for ch, w in zip(text, widths):
        draw.text((x, baseline), ch, font=f, fill=fill, anchor="ls")
        x += w + tracking


def lockup(draw, x, top, word: float, tag: float, centre=False):
    """OMNIPOINTER in white, MANAGE DEVICES in gold under it and a short gold rule, as in the website's footer.
    `word` and `tag` are the two lines' font sizes; `x` is the left edge, or the middle when `centre`."""
    wf, tf = font("serif", word, 700), font("sans", tag, 600)
    base = top - wf.getbbox("O", anchor="ls")[1]
    spaced(draw, x, base, "OMNIPOINTER", wf, "white", word * 0.16, centre)
    base += round(word * 0.55) - tf.getbbox("M", anchor="ls")[1]
    spaced(draw, x, base, "MANAGE DEVICES", tf, GOLD, tag * 0.32, centre)
    w, h, y = round(word * 1.7), max(1, round(word * 0.13)), base + round(word * 0.6)
    left = round(x - w / 2) if centre else round(x)
    draw.rectangle((left, y, left + w - 1, y + h - 1), fill=GOLD)


def installer_art() -> None:
    """The Windows installer's pictures: the top banner (493x58) and the welcome/finish side panel (493x312; the
    installer's text is drawn on its white right part)."""
    banner = Image.new("RGB", (493, 58), "white")
    small = icon(44)
    banner.paste(small, (493 - 44 - 8, 7), small)
    banner.save(ICONS / "banner.bmp")
    panel = Image.new("RGB", (493, 312), "white")
    panel.paste(gradient((164, 312), DARK), (0, 0))
    big = icon(88)
    panel.paste(big, ((164 - 88) // 2, 66), big)
    lockup(ImageDraw.Draw(panel), 82, 66 + 88 + 26, 12.5, 6.5, centre=True)
    panel.save(ICONS / "dialog.bmp")


def android_icon() -> None:
    """The adaptive icon's front layers: 108 dp squares with the crest in the middle, within the 66 dp circle that
    no launcher's mask cuts into."""
    alpha = CREST.getchannel("A")
    small = alpha.resize((CREST.width // 4, CREST.height // 4))
    px, (w, h) = small.load(), small.size
    reach = 4 * max(math.hypot(x + 0.5 - w / 2, y + 0.5 - h / 2)
                    for y in range(h) for x in range(w) if px[x, y] > 128)
    tall = CREST.height * 32 / reach    # dp: the crest's farthest point is 32 dp from the middle
    # Themed icons use only the shape: the frame, pointer and arcs. The gold's shine is partly see-through in the
    # crest, so the shape is taken at a low opacity and its pinholes closed.
    solid = (alpha.point(lambda v: 255 if v > 40 else 0).filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))
             .filter(ImageFilter.MedianFilter(5)))
    mono = Image.new("RGBA", CREST.size, (255, 255, 255, 255))
    mono.putalpha(solid)
    for name, scale in DENSITIES.items():
        side, folder = round(108 * scale), RES / f"mipmap-{name}"
        folder.mkdir(exist_ok=True)
        for layer, source in (("foreground", CREST), ("monochrome", mono)):
            out = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            c = crest(round(tall * scale), source)
            out.alpha_composite(c, ((side - c.width) // 2, (side - c.height) // 2))
            out.save(folder / f"ic_launcher_{layer}.png", optimize=True)


def tv_banner(scale: int) -> None:
    """Android TV / Fire TV's 320 x 180 banner (xhdpi; `scale` 2 is the xxxhdpi copy): the icon and the lettering on
    black, with the website's gold glow at the top right."""
    w, h = 320 * scale, 180 * scale
    out = gradient((w, h), DARK).convert("RGBA")
    gw, gh = round(w * 1.3), round(h * 2.2)
    glow = Image.radial_gradient("L").resize((gw, gh)).point(lambda v: max(0, round(46 * (1 - v / 170))))
    gold = Image.new("RGBA", (gw, gh), GOLD + (255,))
    gold.putalpha(glow)
    out.alpha_composite(gold, (round(w * 0.88 - gw / 2), round(h * 0.15 - gh / 2)))
    side = 96 * scale
    small = icon(side)
    out.alpha_composite(small, (22 * scale, (h - side) // 2))
    lockup(ImageDraw.Draw(out), (22 + 96 + 18) * scale, 70 * scale, 15.5 * scale, 7.5 * scale)
    folder = RES / ("drawable-xhdpi" if scale == 1 else "drawable-xxxhdpi")
    folder.mkdir(exist_ok=True)
    out.convert("RGB").save(folder / "banner.png", optimize=True)


def website() -> None:
    icon(64, fill=0.8).save(WEB / "favicon-64.png", optimize=True)
    icon(180, radius=0, edge=False).convert("RGB").save(WEB / "apple-touch-icon.png", optimize=True)  # iOS rounds it
    png = io.BytesIO()
    icon(128).save(png, "PNG", optimize=True)
    data = base64.b64encode(png.getvalue()).decode()
    (WEB / "favicon.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" '
                                     f'height="128"><image width="128" height="128" href="data:image/png;base64,{data}"/>'
                                     '</svg>\n', encoding="utf-8")


def play_store() -> None:
    """Google Play's store listing art: the 512 px icon (a full square: Play rounds its corners itself) and the
    1024 x 500 feature graphic, the TV banner's black and gold with a line about the app."""
    folder = ROOT / "packaging" / "play"
    folder.mkdir(exist_ok=True)
    icon(512, radius=0, edge=False).convert("RGB").save(folder / "icon-512.png", optimize=True)
    w, h = 1024, 500
    out = gradient((w, h), DARK).convert("RGBA")
    gw, gh = round(w * 1.2), round(h * 2.0)
    glow = Image.radial_gradient("L").resize((gw, gh)).point(lambda v: max(0, round(46 * (1 - v / 170))))
    gold = Image.new("RGBA", (gw, gh), GOLD + (255,))
    gold.putalpha(glow)
    out.alpha_composite(gold, (round(w * 0.9 - gw / 2), round(h * 0.12 - gh / 2)))
    side = 250
    out.alpha_composite(icon(side), (96, (h - side) // 2))
    draw = ImageDraw.Draw(out)
    x = 96 + side + 64
    lockup(draw, x, 160, 52, 19)
    line = font("sans", 27, 500)
    for i, text in enumerate(("One mouse and keyboard for", "your computers, phone and tablet")):
        draw.text((x, 332 + i * 40), text, font=line, fill=(207, 207, 207), anchor="ls")
    out.convert("RGB").save(folder / "feature-graphic-1024x500.png", optimize=True)


def main():
    assets = ROOT / "omnipointer" / "assets"
    for size in (16, 32, 48, 64, 128):
        icon(size).save(assets / f"icon-{size}.png", optimize=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    frames = [icon(s) for s in sizes]
    frames[-1].save(ICONS / "OmniPointer.ico", sizes=[(s, s) for s in sizes], append_images=frames[:-1])
    mac = mac_icon()
    mac.save(ICONS / "icon-1024.png", optimize=True)
    mac.save(ICONS / "OmniPointer.icns", append_images=[mac.resize((s, s), Image.LANCZOS) for s in (32, 64, 128, 256, 512)])
    installer_art()
    android_icon()
    for scale in (1, 2):
        tv_banner(scale)
    website()
    play_store()
    print("icons written to", assets, ICONS, RES, WEB, "and packaging/play")


if __name__ == "__main__":
    main()