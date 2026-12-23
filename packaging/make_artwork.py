"""Draw the app icon and the DMG window background (needs Pillow).

    python packaging/make_artwork.py

The results are committed; rerun only to change the design.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).resolve().parent / "assets"
NAVY, PAPER, INK, LINE = (31, 58, 95), (250, 250, 247), (20, 20, 22), (176, 186, 198)


def icon(size: int = 1024) -> Image.Image:
    """A document with some lines blacked out, on Apple's rounded-square grid."""
    img = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    u = size * 2 / 1024

    def box(x0, y0, x1, y1, r, fill):
        d.rounded_rectangle([x0 * u, y0 * u, x1 * u, y1 * u], r * u, fill=fill)

    box(100, 100, 924, 924, 185, NAVY)
    box(292, 212, 732, 812, 36, PAPER)
    box(352, 300, 560, 332, 16, LINE)
    box(352, 392, 672, 456, 8, INK)
    box(352, 516, 640, 548, 16, LINE)
    box(352, 608, 540, 672, 8, INK)
    box(564, 624, 672, 656, 16, LINE)
    return img.resize((size, size), Image.LANCZOS)


def background(scale: int) -> Image.Image:
    """640x420 window: app at x=170, Applications at x=470, both at y=190."""
    img = Image.new("RGB", (640 * scale, 420 * scale), (244, 246, 249))
    d = ImageDraw.Draw(img)

    def text(y, message, size, fill, bold=False):
        name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
        font = ImageFont.truetype(name, size * scale)
        d.text((320 * scale, y * scale), message, font=font, fill=fill, anchor="mm")

    text(52, "Drag Redactor onto Applications", 20, NAVY, bold=True)
    d.line([270 * scale, 190 * scale, 358 * scale, 190 * scale], fill=NAVY, width=6 * scale)
    d.polygon([(352 * scale, 174 * scale), (376 * scale, 190 * scale), (352 * scale, 206 * scale)],
              fill=NAVY)
    grey = (84, 96, 110)
    text(326, "If your Mac blocks it the first time, click Done, then open", 12, grey)
    text(346, "System Settings > Privacy & Security and click Open Anyway.", 12, grey)
    return img


if __name__ == "__main__":
    ASSETS.mkdir(exist_ok=True)
    art = icon()
    art.save(ASSETS / "icon.icns")
    art.save(ASSETS / "icon.ico", sizes=[(s, s) for s in (16, 32, 48, 64, 128, 256)])
    background(1).save(ASSETS / "dmg-background.png")
    background(2).save(ASSETS / "dmg-background@2x.png")
