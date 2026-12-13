"""Search and text export tests. core without Qt, UI with offscreen Qt + temp INI."""
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtWidgets import QApplication

from app.main_window import MainWindow
from app.settings import Settings
from core import i18n
from core.document import PdfDocument
from core.layout import MODE_SINGLE
from core.search import Match, SearchJob, SearchState, extract_text, search_document
from ui import search_panel
from ui.search_panel import HTML_ROLE

app = QApplication.instance() or QApplication([])


def setUpModule():
    i18n.set_language("en")   # the assertions below use the English strings


def pump(seconds=0.0):
    end = time.monotonic() + seconds
    while True:
        app.processEvents()
        if time.monotonic() >= end:
            break
        time.sleep(0.005)


def make_pdf(path, n, rotate_last=False, dense=False):
    d = pymupdf.open()
    for i in range(n):
        p = d.new_page(width=595, height=842)
        if dense:   # text-heavy pages (so search time is close to a real document)
            p.insert_textbox(pymupdf.Rect(30, 120, 565, 680),
                             "lorem ipsum dolor sit amet " * 120, fontsize=7)
        p.insert_text((72, 100), f"Page {i + 1} Hello", fontname="helv")
        if i % 10 == 4:
            p.insert_text((72, 700), "안녕하세요 world", fontname="korea")
    if rotate_last:
        d[-1].set_rotation(90)
    d.save(path)
    d.close()


class CoreSearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = os.path.join(cls.tmp.name, "s.pdf")
        make_pdf(cls.path, 20, rotate_last=True)
        cls.doc = PdfDocument(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.doc.close()
        cls.tmp.cleanup()

    def test_case_insensitive_and_korean(self):
        self.assertEqual(len(search_document(self.doc, "hello")), 20)
        hits = search_document(self.doc, "안녕")
        self.assertEqual([m.page for m in hits], [4, 14])
        self.assertEqual(search_document(self.doc, "   "), [])
        self.assertEqual(search_document(self.doc, "없는말"), [])

    def test_rects_in_points_and_rotation(self):
        m = search_document(self.doc, "page 1 ")[0]
        x0, y0, x1, y1 = m.rect
        self.assertAlmostEqual(x0, 72, delta=1)
        self.assertTrue(80 < y0 < 100 < y1 < 110)
        # rotated last page: must be within the display coordinates (842x595)
        w, h = self.doc.page_size(19)
        r = [m for m in search_document(self.doc, "hello") if m.page == 19][0].rect
        self.assertTrue(0 <= r[0] < r[2] <= w and 0 <= r[1] < r[3] <= h)
        self.assertGreater(r[0], w / 2)   # 90° rotation -> to the right

    def test_cancel(self):
        self.assertIsNone(search_document(self.doc, "hello", cancel=lambda: True))

    def test_extract_text(self):
        text = extract_text(self.doc)
        self.assertIn("--- Page 1 ---", text)
        self.assertIn("Page 20 Hello", text)
        self.assertIn("안녕하세요", text)

    def test_job_in_background(self):
        got, done = [], threading.Event()
        SearchJob(self.doc, "HELLO", got.extend,
                  lambda ok: (got.append(ok), done.set())).start()
        self.assertTrue(done.wait(5))
        self.assertIs(got[-1], True)
        self.assertEqual(len(got) - 1, 20)

    def test_state(self):
        st = SearchState()
        st.reset("x", start_page=3)
        self.assertEqual(st.label(), "Searching…")
        self.assertFalse(st.add([Match(1, (0, 0, 1, 1))]))   # before the start page
        self.assertTrue(st.add([Match(3, (0, 0, 1, 1)), Match(5, (0, 0, 1, 1))]))
        self.assertEqual(st.index, 1)
        self.assertFalse(st.finish())
        self.assertEqual(st.label(), "2 of 3")
        self.assertEqual(st.step(1).page, 5)
        self.assertEqual(st.step(1).page, 1)    # wraps from the end to the start
        self.assertEqual(st.step(-1).page, 5)
        self.assertEqual(sorted(st.pages), [1, 3, 5])
        st.reset("y")
        st.finish()
        self.assertEqual(st.label(), "No results")


class SearchUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.big = os.path.join(cls.tmp.name, "big.pdf")
        cls.small = os.path.join(cls.tmp.name, "small.pdf")
        make_pdf(cls.big, 400, dense=True)
        make_pdf(cls.small, 30)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.ini = os.path.join(self.tmp.name, "settings.ini")
        if os.path.exists(self.ini):
            os.remove(self.ini)
        settings = Settings(self.ini)
        settings.set_language("en")
        self.win = MainWindow(settings)
        self.win.resize(1000, 800)
        self.win.show()
        pump(0.05)

    def tearDown(self):
        self.win.close()
        pump(0.02)

    def search(self, text):
        bar = self.win.search_panel
        self.win.a_find.trigger()
        bar.edit.setText(text)
        bar.start_search()
        return bar

    def test_release_waits_for_cancelled_searches(self):
        """Before saving, an earlier (cancelled) search thread must have closed its file copy too."""
        self.assertTrue(self.win.open_path(self.small))
        doc = self.win.view.document()
        delays = [1.0, 0.05]                     # the first search is still opening the file when replaced
        orig = doc.reopen

        def slow_reopen():
            time.sleep(delays.pop(0) if delays else 0)
            return orig()
        doc.reopen = slow_reopen
        bar = self.search("Page")
        first = bar._job
        bar.edit.setText("Page 1")
        bar.start_search()                       # cancels the first search without waiting for it
        bar.release()
        self.assertFalse(first._thread.is_alive())

    def wait_done(self, bar, timeout=10):
        deadline = time.monotonic() + timeout
        while bar.is_busy() and time.monotonic() < deadline:
            pump(0.01)
        self.assertFalse(bar.is_busy())

    def test_find_next_prev_and_highlight(self):
        w = self.win
        w.open_path(self.small)
        bar = self.search("안녕")
        self.assertTrue(bar.isVisible())
        self.wait_done(bar)
        st = w.view.search_state
        self.assertEqual(len(st.matches), 3)
        self.assertEqual(bar.status.text(), "1 of 3")
        self.assertEqual(w.view.page(), 4)       # jumps to the first matching page
        w.a_find_next.trigger()
        self.assertEqual((st.index, w.view.page()), (1, 14))
        bar.step(-1)
        bar.step(-1)
        self.assertEqual((st.index, w.view.page()), (2, 24))   # wraps from the start to the end
        self.assertEqual(bar.status.text(), "3 of 3")
        # single-page view also goes to that page
        w._set_view_mode(MODE_SINGLE)
        w.a_find_next.trigger()
        self.assertEqual(w.view.page(), 4)
        bar.close_bar()
        self.assertFalse(bar.isVisible())
        self.assertEqual(st.matches, [])

    def test_ui_stays_responsive_on_big_document(self):
        w = self.win
        w.open_path(self.big)
        ticks = []
        from PySide6.QtCore import QTimer
        t = QTimer(interval=10, timeout=lambda: ticks.append(1))
        t.start()
        start = time.monotonic()
        bar = self.search("hello")
        self.assertLess(time.monotonic() - start, 0.3)   # returns immediately
        self.assertTrue(bar.is_busy())
        self.wait_done(bar)
        t.stop()
        self.assertGreater(len(ticks), 3)                # events are processed during the search
        self.assertEqual(len(w.view.search_state.matches), 400)
        self.assertEqual(bar.status.text(), "1 of 400")

    def test_state_per_tab_and_cancel_on_switch(self):
        w = self.win
        w.open_path(self.small)
        a = w.view
        bar = self.search("world")
        self.wait_done(bar)
        bar.step(1)
        w.open_path(self.big)
        b = w.view
        self.assertEqual(bar.edit.text(), "")          # a new tab starts empty
        self.search("hello")
        self.assertTrue(bar.is_busy())
        w.tabs.setCurrentIndex(0)                       # cancels the running search
        self.assertFalse(b.search_state.done)
        self.assertEqual(bar.edit.text(), "world")
        self.assertEqual(bar.status.text(), "2 of 3")
        n_b = len(b.search_state.matches)
        pump(0.3)
        self.assertEqual(len(b.search_state.matches), n_b)   # stale results are dropped
        self.assertEqual(a.search_state.index, 1)
        w.tabs.setCurrentIndex(1)                       # coming back searches again
        self.assertEqual(bar.edit.text(), "hello")
        self.wait_done(bar)
        self.assertEqual(len(b.search_state.matches), 400)
        w.close_tab(1)
        self.assertIs(w.view, a)
        self.assertEqual(bar.status.text(), "2 of 3")
        w.close_tab(0)
        self.assertFalse(bar.isVisible())
        self.assertFalse(w.a_find.isEnabled())

    def test_typing_debounce_starts_search(self):
        w = self.win
        w.open_path(self.small)
        bar = w.search_panel
        w.a_find.trigger()
        bar.edit.setText("pag")
        bar.edit.textEdited.emit("pag")
        pump(0.5)
        self.wait_done(bar)
        self.assertEqual(len(w.view.search_state.matches), 30)

    def test_result_list(self):
        """The side panel lists every hit with its page and line; clicking or the arrow keys go there."""
        w = self.win
        w.open_path(self.small)
        bar = self.search("world")
        self.wait_done(bar)
        self.assertIs(w.side_tabs.currentWidget(), bar)       # Ctrl+F opened the search tab of the side panel
        self.assertGreaterEqual(w.dock.width(), w.SEARCH_WIDTH)
        st = w.view.search_state
        self.assertEqual(bar.results.count(), 3)
        m = st.matches[1]
        self.assertEqual((m.before, m.hit, m.after), ("안녕하세요 ", "world", ""))
        html = bar.results.item(1).data(HTML_ROLE)
        self.assertIn("p. 15", html)
        self.assertIn("<b>world</b>", html)
        self.assertEqual(bar.results.currentRow(), st.index)  # the list follows F3
        bar.results.setCurrentRow(2)                          # choosing a row goes there
        self.assertEqual((st.index, w.view.page()), (2, 24))
        self.assertEqual(bar.status.text(), "3 of 3")
        w.a_find_prev.trigger()
        self.assertEqual(bar.results.currentRow(), 1)

    def test_panel_comes_back_as_it_was(self):
        w = self.win
        w.open_path(self.small)
        w.dock.hide()
        w.side_tabs.setCurrentWidget(w.outline)
        bar = self.search("world")
        self.assertTrue(w.dock.isVisible())
        self.wait_done(bar)
        bar.close_bar()                                       # Esc: back to the hidden panel on its outline tab
        self.assertFalse(w.dock.isVisible())
        self.assertIs(w.side_tabs.currentWidget(), w.outline)
        self.assertEqual(bar.results.count(), 0)
        self.assertEqual(w.settings.side_tab(), 1)            # the search tab is never the remembered tab
        w.dock.show()
        self.search("world")
        self.assertTrue(w.dock.isVisible())
        bar.close_bar()
        self.assertTrue(w.dock.isVisible())                   # it was open before: it stays open

    def test_list_limit(self):
        w = self.win
        w.open_path(self.small)
        with mock.patch.object(search_panel, "MAX_LIST", 10):    # 30 hits, 10 listed
            bar = self.search("page")
            self.wait_done(bar)
            self.assertEqual(len(w.view.search_state.matches), 30)
            self.assertEqual(bar.results.count(), 10)
            self.assertIn("10", bar.status.text())
            w.a_find_prev.trigger()                               # hit 30: F3 still reaches unlisted hits
            self.assertEqual((w.view.search_state.index, w.view.page()), (29, 29))
            self.assertEqual(bar.results.currentRow(), -1)

    def test_save_text(self):
        w = self.win
        w.open_path(self.small)
        out = os.path.join(self.tmp.name, "out.txt")
        self.assertTrue(w.save_text(out))
        with open(out, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("Page 30 Hello", text)
        self.assertIn("안녕하세요", text)


if __name__ == "__main__":
    unittest.main()
