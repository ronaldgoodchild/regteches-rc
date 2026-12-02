"""Draws the manual's picture of the desktop shortcut's right-click items. It is an
illustration (Windows' own menu holds whatever else is installed on the PC).

    python make_shortcut_art.py <output.png>
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import rc_icon  # noqa: E402

INK, MUTED, LINE, BLUE, PAPER = (24, 28, 36), (98, 108, 126), (212, 218, 228), (26, 99, 201), (255, 255, 255)


def font(size, bold=False):
    try:
        return ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", size)
    except OSError:
        return ImageFont.load_default()


def draw(path):
    img = Image.new("RGB", (1200, 640), (233, 240, 251))
    d = ImageDraw.Draw(img)
    d.text((40, 28), "Right-click the desktop shortcut", font=font(34, True), fill=INK)
    d.text((40, 78), "Illustration: your menu will also list your other programs", font=font(20), fill=MUTED)

    # the shortcut
    mark = rc_icon.logo(128)
    img.paste(mark, (76, 180), mark)
    d.text((140, 330), "REGTeches RC v3", font=font(22), fill=INK, anchor="ma")

    def menu(box, entries, marked):
        x, y, width = box
        height = 24 + 52 * len(entries)
        d.rounded_rectangle((x + 5, y + 7, x + width + 5, y + height + 7), 14, fill=(196, 206, 224))
        d.rounded_rectangle((x, y, x + width, y + height), 14, fill=PAPER, outline=LINE, width=2)
        for n, label in enumerate(entries):
            top = y + 12 + 52 * n
            on = label in marked
            if on:
                d.rounded_rectangle((x + 10, top, x + width - 10, top + 48), 8, fill=BLUE)
            d.text((x + 28, top + 24), label, font=font(23, on), fill=PAPER if on else INK, anchor="lm")

    def step(x, y, number, text):
        d.ellipse((x, y, x + 38, y + 38), fill=(211, 47, 47))
        d.text((x + 19, y + 18), str(number), font=font(22, True), fill=PAPER, anchor="mm")
        d.text((x + 52, y + 18), text, font=font(21, True), fill=INK, anchor="lm")

    step(300, 130, 1, "Windows 11: Show more options")
    menu((300, 182, 360), ["Open", "Open file location", "Pin to Start", "Show more options"],
         {"Show more options"})
    step(740, 130, 2, "Pick Map or Disconnect")
    menu((740, 182, 390), ["Open", "Disconnect a drive…", "Map a drive…", "Open file location", "Send to", "Properties"],
         {"Disconnect a drive…", "Map a drive…"})
    d.line((676, 380, 718, 380), fill=BLUE, width=7)
    d.polygon([(714, 364), (736, 380), (714, 396)], fill=BLUE)
    d.text((40, 590), "Shortcut: hold Shift while right-clicking to open the full menu straight away.", font=font(21), fill=MUTED)
    img.save(path)


if __name__ == "__main__":
    draw(sys.argv[1])
    print("saved", sys.argv[1])
