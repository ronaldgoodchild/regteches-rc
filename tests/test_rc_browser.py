"""Browser tests (Playwright + headless Chromium) for the parts of RC that live in a web page:
the web manual (docs/index.html, docs/features.html) and the Local servers tab's HTTP server.

test_rc_manual.py checks the manual's HTML text; these check what a reader actually sees once the
page's script has run: the gallery pictures load (missing ones are hidden silently, so text checks
cannot notice), the contents list and search work, the theme switch sticks, the picture viewer opens,
and the page fits a phone.

Skipped when Playwright is not installed. To run them:
    pip install playwright
    python -m playwright install chromium
    python -m unittest tests.test_rc_browser -v
"""

import functools
import http.server
import os
import pathlib
import re
import sys
import tempfile
import threading
import unittest

os.environ.setdefault("RC_DATA_DIR", tempfile.mkdtemp(prefix="rc_browser_test_"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import rc_localsrv as ls  # noqa: E402

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover - depends on the environment
    sync_playwright = None

DOCS = os.path.join(ROOT, "docs")


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class _QuietServer(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass  # the browser drops video downloads half-way on purpose; that is not an error


OPEN = re.compile(r"\bopen\b")


class BrowserCase(unittest.TestCase):
    """Starts one headless Chromium per test class; each test gets a fresh page."""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def new_page(self, **context_options):
        context = self.browser.new_context(**context_options)
        self.addCleanup(context.close)
        page = context.new_page()
        page.set_default_timeout(15000)
        self.js_errors = []
        page.on("pageerror", lambda e: self.js_errors.append(str(e)))
        page.on("console", lambda m: self.js_errors.append(m.text) if m.type == "error" else None)
        self.addCleanup(lambda: self.assertEqual(self.js_errors, [], "JavaScript errors on the page"))
        return page


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
@unittest.skipUnless(os.path.isfile(os.path.join(DOCS, "index.html")), "no docs folder in this copy")
class ManualInBrowserTests(BrowserCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        handler = functools.partial(_Quiet, directory=DOCS)
        cls.httpd = _QuietServer(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}/"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        super().tearDownClass()

    def open_manual(self, **context_options):
        page = self.new_page(viewport={"width": 1366, "height": 900}, **context_options) \
            if "viewport" not in context_options else self.new_page(**context_options)
        page.goto(self.base + "index.html")
        return page

    def test_every_gallery_picture_loads(self):
        page = self.open_manual()
        figures = page.locator("#galleryGrid figure")
        self.assertGreater(figures.count(), 20)
        # The gallery pictures are lazy: load them all, then none may be broken or hidden.
        page.evaluate("document.querySelectorAll('#galleryGrid img').forEach(i => i.loading = 'eager')")
        page.wait_for_function("[...document.querySelectorAll('#galleryGrid img')].every(i => i.complete)")
        broken = page.evaluate("""[...document.querySelectorAll('img')]
            .filter(i => i.getAttribute('src') && i.complete && i.naturalWidth === 0)
            .map(i => i.getAttribute('src'))""")
        self.assertEqual(broken, [], "pictures that do not load")
        hidden = page.evaluate("""[...document.querySelectorAll('#galleryGrid figure')]
            .filter(f => f.style.display === 'none').length""")
        self.assertEqual(hidden, 0)

    def test_contents_list_is_built_from_the_headings(self):
        page = self.open_manual()
        headings = page.locator("#doc h2, #doc h3[id]").count()
        self.assertGreater(headings, 10)
        expect(page.locator("#tocList a")).to_have_count(headings)
        # every contents link jumps to a heading that exists
        missing = page.evaluate("""[...document.querySelectorAll('#tocList a')]
            .map(a => a.getAttribute('href').slice(1)).filter(id => !document.getElementById(id))""")
        self.assertEqual(missing, [])

    def test_search_filters_the_manual_and_clearing_restores_it(self):
        page = self.open_manual()
        total = page.locator("#tocList a").count()
        page.fill("#tocSearch", "tunnel")
        visible_links = page.locator("#tocList a:not(.hide)").count()
        self.assertGreater(visible_links, 0, "search for 'tunnel' found nothing")
        self.assertLess(visible_links, total, "search did not filter anything")
        shown = page.evaluate("""[...document.querySelectorAll('#doc > h2')]
            .filter(h => h.style.display !== 'none').map(h => h.textContent.toLowerCase())""")
        self.assertTrue(shown)
        page.fill("#tocSearch", "zzqq-no-such-words")
        expect(page.locator("#tocList a:not(.hide)")).to_have_count(0)
        page.fill("#tocSearch", "")
        expect(page.locator("#tocList a:not(.hide)")).to_have_count(total)

    def test_theme_switch_sticks_after_reload(self):
        page = self.open_manual(color_scheme="dark")
        html = page.locator("html")
        before = html.get_attribute("data-theme") or "dark"
        page.click("#themeBtn")
        after = html.get_attribute("data-theme")
        self.assertNotEqual(after, before)
        page.reload()
        expect(html).to_have_attribute("data-theme", after)

    def test_clicking_a_picture_opens_the_viewer_and_escape_closes_it(self):
        page = self.open_manual()
        first = page.locator("#galleryGrid figure img").first
        first.scroll_into_view_if_needed()
        first.click()
        viewer = page.locator("#lb")
        expect(viewer).to_have_class(OPEN)
        expect(page.locator("#lb p")).to_have_text(first.get_attribute("alt"))
        page.keyboard.press("Escape")
        expect(viewer).not_to_have_class(OPEN)

    def test_fits_a_phone_and_the_menu_button_opens_the_contents(self):
        page = self.new_page(viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True)
        page.goto(self.base + "index.html")
        extra = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        self.assertLessEqual(extra, 2, f"the manual is {extra}px wider than a phone screen")
        page.click("#navToggle")
        expect(page.locator("#toc")).to_have_class(OPEN)

    def test_features_page_loads_its_pictures_and_links_back(self):
        page = self.new_page(viewport={"width": 1366, "height": 900})
        page.goto(self.base + "features.html")
        self.assertGreater(page.locator("section.area").count(), 3)
        page.evaluate("document.querySelectorAll('img').forEach(i => i.loading = 'eager')")
        page.wait_for_function("[...document.images].every(i => i.complete)")
        broken = page.evaluate("[...document.images].filter(i => i.naturalWidth === 0).map(i => i.getAttribute('src'))")
        self.assertEqual(broken, [])
        page.locator("a[href^='index.html']").first.click()
        page.wait_for_url("**/index.html*")


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class HttpServerInBrowserTests(BrowserCase):
    """The Local servers tab's HTTP server, as someone on the LAN sees it in their browser."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = pathlib.Path(tmp.name)
        (self.folder / "configs").mkdir()
        (self.folder / "configs" / "switch1.cfg").write_text("hostname switch1\n", encoding="utf-8")
        (self.folder / "readme.txt").write_text("hello from RC\n", encoding="utf-8")

    def start(self, listing):
        srv = ls.HttpServer(str(self.folder), port=0, listing=listing, bind="127.0.0.1")
        srv.start()
        self.addCleanup(srv.stop)
        return f"http://127.0.0.1:{srv.port}/"

    def test_browse_the_listing_and_open_a_file(self):
        page = self.new_page()
        page.goto(self.start(listing=True))
        expect(page.get_by_role("link", name="readme.txt")).to_be_visible()
        page.get_by_role("link", name="configs/").click()
        # a .cfg file is not something a browser shows, so it downloads: check what arrives
        with page.expect_download() as info:
            page.get_by_role("link", name="switch1.cfg").click()
        download = info.value
        self.assertEqual(download.suggested_filename, "switch1.cfg")
        with open(download.path(), encoding="utf-8") as f:
            self.assertEqual(f.read(), "hostname switch1\n")
        page.goto(page.url.split("configs/")[0] + "readme.txt")
        expect(page.locator("body")).to_contain_text("hello from RC")

    def test_listing_off_shows_a_clear_message_but_files_still_open(self):
        page = self.new_page()
        base = self.start(listing=False)
        response = page.goto(base)
        self.assertEqual(response.status, 403)
        # the browser logs the 403 itself; that one is expected here
        self.js_errors[:] = [e for e in self.js_errors if "403" not in e]
        expect(page.locator("body")).to_contain_text("Folder listings are off")
        response = page.goto(base + "readme.txt")
        self.assertEqual(response.status, 200)
        expect(page.locator("body")).to_contain_text("hello from RC")


if __name__ == "__main__":
    unittest.main()
