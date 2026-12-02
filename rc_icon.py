"""The REGTeches RC icon: the hexagon R mark above a red RC terminal bar.

rc.ico (kept next to this file) is what the app uses, so Pillow is only needed
to redraw it:  python rc_icon.py
"""
import ctypes
import os
import sys
import tkinter as tk

try:
    from PIL import Image, ImageDraw, ImageFilter
except ImportError:
    Image = None

BLUE, LIGHT, PINK = (51, 133, 255, 255), (111, 168, 255, 255), (255, 77, 121, 255)
NIGHT, RED, WHITE, GREEN = (13, 20, 34, 255), (211, 47, 47, 255), (255, 255, 255, 255), (52, 199, 89, 255)
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
ICON_FILE = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "rc.ico")


def logo(size=256):
    """The icon as a Pillow image, or None without Pillow.

    At 32 pixels and below the hexagon and the letters are left out so it stays readable.
    """
    if Image is None:
        return None
    scale = 1024
    small = size <= 32
    base = Image.new("RGBA", (scale, scale), (0, 0, 0, 0))
    ImageDraw.Draw(base).rounded_rectangle(
        (8, 8, scale - 9, scale - 9), radius=200, fill=NIGHT, outline=(41, 74, 128, 255), width=14)
    mark = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(mark)

    # the mark is laid out on the REGTeches logo's own 48 x 48 grid
    k, cx, cy = (14.0, 512, 404) if not small else (21.0, 512, 370)

    def at(x, y):
        return (cx + (x - 24) * k, cy + (y - 24) * k)

    def dot(p, r, colour):
        x, y = at(*p)
        d.ellipse((x - r * k, y - r * k, x + r * k, y + r * k), fill=colour)

    def line(points, colour, width):
        d.line([at(*p) for p in points], fill=colour, width=round(width * k))
        for p in points:  # round ends and smooth bends
            dot(p, width / 2, colour)

    def curve(p0, p1, p2, steps=24):
        return [tuple((1 - t) ** 2 * a + 2 * (1 - t) * t * b + t ** 2 * c for a, b, c in zip(p0, p1, p2))
                for t in (i / steps for i in range(steps + 1))]

    if not small:
        corners = [(24, 2), (43, 13), (43, 35), (24, 46), (5, 35), (5, 13)]
        d.polygon([at(*p) for p in corners], fill=(51, 133, 255, 38))
        for a, b in zip(corners, corners[1:] + corners[:1]):
            line([a, b], BLUE, 1.8)
        for p in corners:
            dot(p, 2.2, BLUE)
    stem, bar = (3.6, 3.3) if not small else (5.2, 4.8)
    left, mid, right, foot = (15.5, 24.5, 33.5, 34) if not small else (14, 25, 35, 36)
    top, waist, bottom = (12.5, 25.5, 36) if not small else (11, 27, 39)
    half = (top + waist) / 2
    line([(left, top), (left, bottom)], BLUE, stem)
    bowl = curve((mid, top), (right, top), (right, half)) + curve((right, half), (right, waist), (mid, waist))[1:]
    line([(left, top)] + bowl + [(left, waist)], BLUE, bar)
    line([(mid, waist), (foot, bottom)], PINK, stem)
    if not small:
        for p, r, c in (((left, top), 2.5, BLUE), ((mid, top), 2.0, LIGHT), ((left, waist), 2.5, BLUE),
                        ((mid, waist), 2.0, LIGHT), ((left, bottom), 2.2, BLUE), ((foot, bottom), 2.5, PINK)):
            dot(p, r, c)

    base.alpha_composite(mark.filter(ImageFilter.GaussianBlur(14)))
    base.alpha_composite(mark)

    # the terminal bar underneath: >_ and RC
    d = ImageDraw.Draw(base)

    def stroke(points, colour, width):
        d.line(points, fill=colour, width=width, joint="curve")
        for x, y in points:
            d.ellipse((x - width // 2, y - width // 2, x + width // 2, y + width // 2), fill=colour)

    if small:
        d.rounded_rectangle((96, 752, 928, 960), radius=56, fill=RED)
        stroke([(200, 798), (310, 856), (200, 914)], WHITE, 64)
        stroke([(420, 912), (780, 912)], WHITE, 64)
    else:
        d.rounded_rectangle((148, 748, 876, 956), radius=52, fill=RED)
        stroke([(222, 806), (300, 852), (222, 898)], WHITE, 34)
        stroke([(350, 900), (452, 900)], GREEN, 34)
        # R
        stroke([(560, 904), (560, 800), (622, 800), (646, 812), (656, 830), (646, 848), (622, 860), (560, 860)],
               WHITE, 32)
        stroke([(610, 860), (660, 904)], WHITE, 32)
        # C
        stroke([(804, 818), (784, 802), (756, 800), (728, 814), (714, 852), (728, 890), (756, 904), (784, 902),
                (804, 886)], WHITE, 32)
    return base.resize((size, size), Image.LANCZOS)


def save_icon(path=ICON_FILE):
    """Write a Windows .ico with every size drawn on its own. Returns True if written."""
    if Image is None:
        return False
    pictures = [logo(size) for size in ICON_SIZES]
    pictures[-1].save(path, format="ICO", sizes=[(n, n) for n in ICON_SIZES], append_images=pictures[:-1])
    return True


def set_icon(window):
    """Give this window, and every window opened later, the RC icon."""
    if os.name != "nt" or not os.path.isfile(ICON_FILE):
        return
    try:
        window.iconbitmap(default=ICON_FILE)
        window.iconbitmap(ICON_FILE)
    except tk.TclError:
        pass


def claim_taskbar_identity():
    """Make the taskbar show this app's icon rather than Python's."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("REGTeches.RC")
    except (AttributeError, OSError):
        pass


if __name__ == "__main__":
    if not save_icon():
        sys.exit("Pillow is needed to draw the icon: pip install pillow")
    print("Wrote", ICON_FILE)
