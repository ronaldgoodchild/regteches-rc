"""3.2.0: the griffin icon, the About box and the REGTeches site links."""

import os
import re
import sys
import tempfile
import tkinter as tk
import unittest
from unittest import mock

os.environ["RC_DATA_DIR"] = tempfile.mkdtemp(prefix="rc_brand_")  # before rc_manager is imported
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import rc_icon  # noqa: E402
import rc_manager as rc  # noqa: E402


class BrandingTests(unittest.TestCase):
    def test_griffin_file_ships_with_the_source(self):
        self.assertTrue(os.path.isfile(rc_icon.GRIFFIN_FILE))
        build = open(os.path.join(ROOT, "release", "build_release.py"), encoding="utf-8").read()
        self.assertIn('"griffin.png"', build)                 # copied into the zip's source folder
        self.assertIn('"griffin.png") + os.pathsep', build)   # and bundled inside RC.exe

    def test_icon_is_drawn_at_every_size(self):
        if rc_icon.Image is None:
            self.skipTest("Pillow not installed")
        for size in rc_icon.ICON_SIZES:
            picture = rc_icon.logo(size)
            self.assertEqual(picture.size, (size, size))
            self.assertGreater(picture.getchannel("A").getextrema()[1], 0)

    def test_site_links(self):
        labels = [label for label, _ in rc.SITE_LINKS]
        self.assertEqual(len(labels), 5)
        for _, url in rc.SITE_LINKS:
            self.assertRegex(url, r"^https://")
        for name in ("REGTeches.com", "Software", "Weather", "NOC Console", "Admin"):
            self.assertTrue(any(name in label for label in labels), name)

    def test_manual_footer_has_the_same_links(self):
        for page in ("index.html", "features.html"):
            html = open(os.path.join(ROOT, "docs", page), encoding="utf-8").read()
            for _, url in rc.SITE_LINKS:
                self.assertIn(f'href="{url}"', html, page)

    def test_help_menu_and_about_box(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("no display")
        try:
            root.withdraw()
            app = rc.App(root)
            root.update()
            self.assertIn("Help", app.menubar.buttons)
            help_menu = app.menubar.buttons["Help"][1]
            labels = [help_menu.entrycget(i, "label") for i in range(help_menu.index("end") + 1)
                      if help_menu.type(i) != "separator"]
            self.assertTrue(any("REGTeches sites" in label for label in labels))
            with mock.patch.object(tk.Toplevel, "grab_set"):
                app.about()
            root.update()
            about = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)][-1]
            texts = []

            def walk(widget):
                for child in widget.winfo_children():
                    try:
                        texts.append(str(child.cget("text")))
                    except tk.TclError:
                        pass
                    walk(child)
            walk(about)
            canvases = []

            def find_canvas(widget):
                for child in widget.winfo_children():
                    if isinstance(child, tk.Canvas):
                        canvases.append(child)
                    find_canvas(child)
            find_canvas(about)
            words = [c.itemcget(i, "text") for c in canvases for i in c.find_all() if c.type(i) == "text"]
            self.assertEqual("".join(words), "REGTeches")
            self.assertTrue(any("NOC Console" in t for t in texts))
            self.assertIn(rc.APP_VERSION, " ".join(texts))
            about.destroy()
        finally:
            root.destroy()

    def test_version(self):
        self.assertEqual(rc.APP_VERSION, "3.2.1")
        self.assertIn("## 3.2.1", open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8").read())


if __name__ == "__main__":
    unittest.main()
