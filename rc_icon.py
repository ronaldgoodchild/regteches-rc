"""The REGTeches RC icon: the REGTeches griffin above a red RC terminal bar.

rc.ico (kept next to this file) is what the app uses, so Pillow is only needed
to redraw it:  python rc_icon.py   (the griffin comes from griffin.png next to this file)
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
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
ICON_FILE = os.path.join(HERE, "rc.ico")
GRIFFIN_FILE = os.path.join(HERE, "griffin.png")   # the REGTeches logo (same as regteches.com / bayareatech.com)


def logo(size=256):
    """The icon as a Pillow image, or None without Pillow (or without griffin.png).

    At 32 pixels and below the griffin and the bar get more room and the bar shows only >_ so it stays readable.
    """
    if Image is None or not os.path.isfile(GRIFFIN_FILE):
        return None
    scale = 1024
    small = size <= 32
    base = Image.new("RGBA", (scale, scale), (0, 0, 0, 0))
    ImageDraw.Draw(base).rounded_rectangle(
        (8, 8, scale - 9, scale - 9), radius=200, fill=NIGHT, outline=(41, 74, 128, 255), width=14)

    # the griffin, centred above the bar, with a soft blue glow behind it
    griffin = Image.open(GRIFFIN_FILE).convert("RGBA")
    box_top, box_bottom = (40, 730) if small else (70, 720)
    height = box_bottom - box_top
    width = round(griffin.width * height / griffin.height)
    griffin = griffin.resize((width, height), Image.LANCZOS)
    mark = Image.new("RGBA", base.size, (0, 0, 0, 0))
    mark.paste(griffin, ((scale - width) // 2, box_top), griffin)
    glow = Image.new("RGBA", base.size, BLUE[:3] + (0,))
    glow.putalpha(mark.getchannel("A").point(lambda a: a * 0.55))
    base.alpha_composite(glow.filter(ImageFilter.GaussianBlur(26)))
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
