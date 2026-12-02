"""Draws the Setup wizard's pictures (side banner and small corner logo) from the RC icon.

    python make_installer_art.py <output_folder>

Writes wizard_big.bmp / wizard_big_2x.bmp (164x314 and 328x628) and wizard_small.bmp / wizard_small_2x.bmp
(55x55 and 110x110). Needs Pillow.
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import rc_icon  # noqa: E402

NAVY_TOP, NAVY_BOTTOM, BLUE, WHITE, MUTED = (11, 24, 56), (22, 52, 128), (51, 133, 255), (255, 255, 255), (170, 190, 225)


def font(size, bold=False):
    for name in (("segoeuib.ttf" if bold else "segoeui.ttf"), "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def banner(scale):
    w, h = 164 * scale, 314 * scale
    img = Image.new("RGB", (w, h))
    px = ImageDraw.Draw(img)
    for y in range(h):
        t = y / (h - 1)
        px.line((0, y, w, y), fill=tuple(int(NAVY_TOP[i] + (NAVY_BOTTOM[i] - NAVY_TOP[i]) * t) for i in range(3)))
    px.rectangle((0, 0, 4 * scale, h), fill=BLUE)
    logo = rc_icon.logo(256).resize((112 * scale, 112 * scale), Image.LANCZOS)
    img.paste(logo, ((w - logo.width) // 2 + 2 * scale, 36 * scale), logo)
    for text, size, bold, y, color in (("REGTeches", 22, True, 168, WHITE), ("Remote Connection", 13, False, 202, MUTED),
                                       ("Manager", 13, False, 220, MUTED), ("by Ronald Goodchild", 10, False, 284, MUTED)):
        f = font(size * scale, bold)
        px.text(((w - px.textlength(text, font=f)) / 2 + 2 * scale, y * scale), text, font=f, fill=color)
    return img


def small(scale):
    size = 55 * scale
    img = Image.new("RGB", (size, size), NAVY_TOP)
    logo = rc_icon.logo(256).resize((47 * scale, 47 * scale), Image.LANCZOS)
    img.paste(logo, (4 * scale, 4 * scale), logo)
    return img


if __name__ == "__main__":
    out = os.path.abspath(sys.argv[1])
    os.makedirs(out, exist_ok=True)
    banner(1).save(os.path.join(out, "wizard_big.bmp"))
    banner(2).save(os.path.join(out, "wizard_big_2x.bmp"))
    small(1).save(os.path.join(out, "wizard_small.bmp"))
    small(2).save(os.path.join(out, "wizard_small_2x.bmp"))
    print("wizard pictures written to", out)
