#!/usr/bin/env python3
"""Generate every ELIMUVEX brand asset from the two OFFICIAL supplied images.

Sources (never modified, preserved byte-for-byte in branding/official/):
  branding/official/elimuvex-logo-source.png       — website logo (user supplied)
  branding/official/elimuvex-app-icon-source.png   — app icon (user supplied)

Outputs: web favicons/PWA icons, Vision console icons, Android launcher +
adaptive + splash resources, and the 1024px master consumed by `npx tauri icon`
for Windows/Linux/macOS desktop icons.

Design rule: the artwork is NEVER redrawn or altered — only scaled, padded to
square (white, matching the artwork's own background), or composited onto a
white canvas (which is indistinguishable from the icons' own white surround).

Run:  .venv/bin/python scripts/generate_brand_assets.py
"""
import base64
import io
import pathlib
import shutil

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
UPLOADS = pathlib.Path("/tmp/arena-coding-uploads")
SRC_LOGO = UPLOADS / "image-1.png"
SRC_ICON = UPLOADS / "image-2.png"
BRAND = ROOT / "branding" / "official"
ALT = "ELIMUVEX — Schools, Colleges and University Campuses"

# Official brand blue sampled from the supplied logo wordmark.
THEME_BLUE = "#002573"


def png_bytes(im: Image.Image, fmt="PNG", **kw) -> bytes:
    buf = io.BytesIO()
    im.save(buf, fmt, **kw)
    return buf.getvalue()


def save(im: Image.Image, rel: str, **kw):
    path = ROOT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, **kw)
    print(f"  wrote {rel} {im.size}")


def square_icon(icon: Image.Image) -> Image.Image:
    """Pad the icon to a perfect square on white (its own background colour)."""
    icon = icon.convert("RGBA")
    w, h = icon.size
    side = max(w, h)
    canvas = Image.new("RGBA", (side, side), (255, 255, 255, 255))
    canvas.paste(icon, ((side - w) // 2, (side - h) // 2))
    return canvas


def keyed_logo(logo: Image.Image) -> Image.Image:
    """White background -> transparent by flood fill from the four corners.

    Enclosed whites (graduation cap, book pages, pill text) are preserved
    because the fill cannot cross the artwork's edges. Artwork untouched.
    """
    from PIL import ImageDraw
    rgb = logo.convert("RGB")
    marker = (255, 0, 255)
    for seed in ((0, 0), (rgb.width - 1, 0), (0, rgb.height - 1),
                 (rgb.width - 1, rgb.height - 1)):
        ImageDraw.floodfill(rgb, seed, marker, thresh=40)
    out = rgb.convert("RGBA")
    px = out.load()
    for y in range(out.height):
        for x in range(out.width):
            if px[x, y][:3] == marker:
                px[x, y] = (255, 255, 255, 0)
    return out


def fit_on_white(im: Image.Image, size: int, scale: float = 1.0) -> Image.Image:
    """Centre `im` on a white size×size canvas at `scale` of the canvas."""
    canvas = Image.new("RGBA", (size, size), (255, 255, 255, 255))
    inner = int(size * scale)
    art = im.resize((inner, inner), Image.LANCZOS)
    canvas.paste(art, ((size - inner) // 2, (size - inner) // 2))
    return canvas


def full_bleed(im: Image.Image, size: int) -> Image.Image:
    return im.resize((size, size), Image.LANCZOS)


def svg_with_icon(icon_png: bytes, px: int = 128) -> str:
    b64 = base64.b64encode(icon_png).decode()
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {px} {px}" '
        f'role="img" aria-label="ELIMUVEX">\n'
        f'  <image width="{px}" height="{px}" href="data:image/png;base64,{b64}"/>\n'
        f"</svg>\n"
    )


def main():
    assert SRC_LOGO.exists() and SRC_ICON.exists(), "supplied uploads missing"
    BRAND.mkdir(parents=True, exist_ok=True)

    # 1) Preserve the originals byte-for-byte + README ----------------------
    shutil.copyfile(SRC_LOGO, BRAND / "elimuvex-logo-source.png")
    shutil.copyfile(SRC_ICON, BRAND / "elimuvex-app-icon-source.png")
    (BRAND / "README.md").write_text(
        "# Official ELIMUVEX brand assets (user supplied)\n\n"
        "These are the **official, user-supplied** ELIMUVEX brand files. "
        "They must never be redesigned, redrawn or replaced by generated art.\n\n"
        "| File | Source |\n|---|---|\n"
        "| `elimuvex-logo-source.png` | Official website logo (1536×587) |\n"
        "| `elimuvex-app-icon-source.png` | Official app icon (388×369) |\n"
        "| `elimuvex-logo-transparent.png` | Logo with white background keyed to transparent (flood fill from edges; artwork unchanged) |\n"
        "| `elimuvex-app-icon-square.png` | App icon padded to 388×388 on white (artwork unchanged) |\n"
        "| `elimuvex-app-icon-1024.png` | Square icon resampled to 1024×1024 — master input for `npx tauri icon` |\n"
        "| `brand-preview-sheet.png` | Preview sheet (logo on light/dark + icon sizes) |\n\n"
        "Regenerate derived web/Android assets with "
        "`scripts/generate_brand_assets.py`; desktop icons with "
        "`npx tauri icon branding/official/elimuvex-app-icon-1024.png`.\n",
        encoding="utf-8",
    )

    logo = Image.open(SRC_LOGO)
    icon = Image.open(SRC_ICON)

    # 2) Derived masters ----------------------------------------------------
    logo_t = keyed_logo(logo)
    save(logo_t, "branding/official/elimuvex-logo-transparent.png")
    icon_sq = square_icon(icon)
    save(icon_sq, "branding/official/elimuvex-app-icon-square.png")
    icon_1024 = icon_sq.resize((1024, 1024), Image.LANCZOS)
    save(icon_1024, "branding/official/elimuvex-app-icon-1024.png")

    # 3) Website (public/) --------------------------------------------------
    save(logo_t, "public/branding/elimuvex-logo.png")
    save(icon_sq, "public/branding/elimuvex-app-icon.png")
    # favicon.svg / logo.svg: official icon embedded as PNG inside SVG so every
    # existing svg favicon reference (web, Vision, Campus) shows the official art.
    svg = svg_with_icon(png_bytes(full_bleed(icon_sq, 128)))
    (ROOT / "public/favicon.svg").write_text(svg, encoding="utf-8")
    (ROOT / "aurascan/static/logo.svg").write_text(svg, encoding="utf-8")
    print("  wrote public/favicon.svg + aurascan/static/logo.svg (embedded official icon)")
    # multi-size .ico
    ico = full_bleed(icon_sq, 256)
    ico.save(ROOT / "public/favicon.ico", format="ICO",
             sizes=[(16, 16), (32, 32), (48, 48)])
    print("  wrote public/favicon.ico")
    save(full_bleed(icon_sq, 180), "public/apple-touch-icon.png")
    save(full_bleed(icon_sq, 192), "public/icons/icon-192.png")
    save(full_bleed(icon_sq, 512), "public/icons/icon-512.png")
    save(fit_on_white(icon_sq, 512, 0.80), "public/icons/maskable-512.png")

    # 4) Vision console + Campus shared icons (aurascan/static/icons/) ------
    save(full_bleed(icon_sq, 192), "aurascan/static/icons/icon-192.png")
    save(full_bleed(icon_sq, 512), "aurascan/static/icons/icon-512.png")
    save(fit_on_white(icon_sq, 512, 0.80), "aurascan/static/icons/maskable-512.png")
    save(full_bleed(icon_sq, 180), "aurascan/static/icons/apple-touch-icon.png")
    save(full_bleed(icon_sq, 32), "aurascan/static/icons/favicon-32.png")
    save(logo_t, "aurascan/static/elimuvex-logo.png")  # Campus/Vision full logo

    # 5) Android launcher (Capacitor project) ------------------------------
    res = ROOT / "android/app/src/main/res"
    densities = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
    for d, px in densities.items():
        full_bleed(icon_sq, px).save(res / f"mipmap-{d}/ic_launcher.png")
        full_bleed(icon_sq, px).save(res / f"mipmap-{d}/ic_launcher_round.png")
        print(f"  wrote mipmap-{d}/ic_launcher{{,_round}}.png {px}x{px}")
    # Adaptive-icon foreground at proper 108dp densities (full-bleed artwork;
    # white background layer blends with the icons' own white surround).
    fg = {"mdpi": 108, "hdpi": 162, "xhdpi": 216, "xxhdpi": 324, "xxxhdpi": 432}
    for d, px in fg.items():
        full_bleed(icon_sq, px).save(res / f"mipmap-{d}/ic_launcher_foreground.png")
        print(f"  wrote mipmap-{d}/ic_launcher_foreground.png {px}x{px}")
    # Adaptive background = white (the official icon's own surround).
    (res / "values/ic_launcher_background.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
        '    <!-- Official ELIMUVEX app icon surround (white) -->\n'
        '    <color name="ic_launcher_background">#FFFFFF</color>\n</resources>\n',
        encoding="utf-8",
    )
    print("  wrote values/ic_launcher_background.xml (#FFFFFF)")

    # Splash screens: white canvas + centred official icon, exact old sizes.
    for splash in sorted(res.rglob("splash.png")):
        w, h = Image.open(splash).size
        canvas = Image.new("RGBA", (w, h), (255, 255, 255, 255))
        art_px = int(min(w, h) * 0.34)
        art = full_bleed(icon_sq, art_px)
        canvas.paste(art, ((w - art_px) // 2, (h - art_px) // 2))
        canvas.convert("RGB").save(splash, "PNG")
        print(f"  wrote {splash.relative_to(ROOT)} {w}x{h}")

    # 6) Preview sheet (documentation only) --------------------------------
    # Row 1: logo on light background (direct, transparent art).
    # Row 2: logo on dark background INSIDE a white chip — the navy wordmark
    #         needs the white card to stay readable (correct usage on dark UIs).
    # Row 3: app icon at production sizes.
    sheet_w, sheet_h = 1240, 980
    sheet = Image.new("RGBA", (sheet_w, sheet_h), (255, 255, 255, 255))
    lt = logo_t.resize((700, int(700 * logo_t.height / logo_t.width)), Image.LANCZOS)  # h≈268
    sheet.paste(lt, (40, 30), lt)
    dark = Image.new("RGBA", (1160, 340), (6, 9, 20, 255))
    sheet.paste(dark, (40, 330))
    chip = Image.new("RGBA", (760, 300), (255, 255, 255, 255))
    sheet.paste(chip, (70, 350))
    sheet.paste(lt, (120, 366), lt)  # 700 wide inside 760 chip
    # icon row (bottom): 192 + 96 + 64 + 48 + 32 + 16, all fully visible
    y_row = 710
    x = 40
    for px in (192, 96, 64, 48, 32, 16):
        ic = full_bleed(icon_sq, px)
        sheet.paste(ic, (x, y_row + (192 - px) // 2), ic)
        x += px + 18
    save(sheet, "branding/official/brand-preview-sheet.png")
    print("DONE")


if __name__ == "__main__":
    main()
