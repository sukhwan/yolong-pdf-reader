"""PageView integration tests (run offscreen, without a display)."""
import os
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtWidgets import QApplication

from core.document import PdfDocument
from core.layout import MODE_CONTINUOUS, MODE_SINGLE, MODE_TWO
from ui.page_view import FIT_PAGE, FIT_WIDTH, MARGIN, PageView
from ui.render_worker import RenderWorker
from ui.thumbnail_panel import ThumbnailPanel

app = QApplication.instance() or QApplication([])


def pump(seconds=0.0):
    end = time.monotonic() + seconds
    while True:
        app.processEvents()
        if time.monotonic() >= end:
            break
        time.sleep(0.005)


class PageViewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.pdf = os.path.join(cls.tmp.name, "big.pdf")
        d = pymupdf.open()
        for i in range(300):
            d.new_page(width=595, height=842).insert_text((72, 72), f"Page {i + 1}")
        d.save(cls.pdf)
        d.close()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.doc = PdfDocument(self.pdf)
        self.worker = RenderWorker()
        self.view = PageView(self.worker)
        self.view.resize(800, 600)
        self.view.show()
        self.view.set_document(self.doc)
        self.view.set_active(self.worker.set_document(self.doc))
        pump(0.05)

    def tearDown(self):
        self.worker.stop()
        self.view.close()
        self.doc.close()

    def test_big_zoom_settles(self):
        """Pages rendered ahead must not push each other out of the cache and be rendered forever."""
        self.view.go_to(5)
        for zoom in (6.4, 12.0):
            self.view.set_zoom(zoom)
            pump(1.5)
            count = []
            slot = lambda gen, kind, page, key, image: count.append(page)
            self.worker.rendered.connect(slot)
            pump(0.5)
            self.worker.rendered.disconnect(slot)
            self.assertEqual(count, [], zoom)

    def test_continuous_scroll_tracks_page_and_bounds_memory(self):
        v = self.view
        v.set_view_mode(MODE_CONTINUOUS)
        v.set_fit_mode(FIT_WIDTH)
        bar = v.verticalScrollBar()
        self.assertGreater(bar.maximum(), 100 * 600)
        v._cache._budget = 30 * 1024 * 1024
        for value in range(0, bar.maximum(), bar.maximum() // 60):
            bar.setValue(value)
            pump(0.01)
        pump(0.3)
        self.assertLessEqual(v.cache_bytes(), 30 * 1024 * 1024)
        self.assertGreater(v.page(), 200)
        bar.setValue(bar.maximum())
        pump()
        self.assertEqual(v.page(), 299)

    def test_visible_pages_get_rendered(self):
        v = self.view
        v.go_to(150)
        deadline = time.monotonic() + 5
        while v._cache.get((150, v._zoom_key())) is None and time.monotonic() < deadline:
            pump(0.02)
        self.assertIsNotNone(v._cache.get((150, v._zoom_key())))

    def test_go_to_scrolls(self):
        v = self.view
        v.set_view_mode(MODE_CONTINUOUS)
        v.go_to(42)
        self.assertEqual(v.page(), 42)
        self.assertEqual(v.verticalScrollBar().value(),
                         round(v._lay().rects[42][1] - MARGIN))

    def test_fit_in_all_modes(self):
        v = self.view
        vw, vh = v.viewport().width(), v.viewport().height()
        for mode in (MODE_CONTINUOUS, MODE_SINGLE, MODE_TWO):
            v.set_view_mode(mode, cover=False)
            v.set_fit_mode(FIT_WIDTH)
            self.assertLessEqual(v._lay().width, vw + 1, mode)
            self.assertGreater(v._lay().width, vw - 4, mode)
            v.set_fit_mode(FIT_PAGE)
            x, y, w, h = v._lay().rects[v.page()]
            self.assertLessEqual(h, vh - 2 * MARGIN + 1, mode)
            v.set_zoom(2.0)
            self.assertAlmostEqual(v.zoom(), 2.0)
            self.assertAlmostEqual(v._lay().rects[v.page()][2], 595 * 2.0)

    def test_two_page_navigation(self):
        v = self.view
        v.set_view_mode(MODE_TWO, cover=True)
        v.go_to(0)
        v.next_page()
        self.assertEqual(v.page(), 1)
        v.next_page()
        self.assertEqual(v.page(), 3)
        v.go_to(4)
        v.prev_page()
        self.assertEqual(v.page(), 3)
        v.prev_page()
        self.assertEqual(v.page(), 1)

    def test_request_after_new_generation_is_not_skipped(self):
        """A page being rendered for the old generation must be rendered again for the new one."""
        w = self.worker
        w.stop()                                  # inspect the queue without the thread taking items
        w._current = ("page", 5, 1000)            # an old-generation render of page 5 in progress
        w.set_document(self.doc)                  # e.g. a highlight was added
        w.request("page", [(5, 1.0, 1000)])
        self.assertEqual(w._queues["page"], [(5, 1.0, 1000)])

    def test_drag_ends_when_page_leaves_layout(self):
        """Single-page view: turning the page during a drag cancels it instead of raising on every move."""
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent

        def mouse(kind, button, buttons):
            pos = QPointF(200, 200)
            return QMouseEvent(kind, pos, v.viewport().mapToGlobal(pos), button, buttons,
                               Qt.KeyboardModifier.NoModifier)

        v = self.view
        v.set_view_mode(MODE_SINGLE)
        v.go_to(10)
        left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        v.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, left, left))
        self.assertIsNotNone(v._drag)
        v.go_to(11)                              # e.g. wheel past the edge while dragging
        v.mouseMoveEvent(mouse(QEvent.Type.MouseMove, none, left))
        self.assertIsNone(v._drag)
        v.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, left, none))
        v.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, left, left))
        v.reload_document()                      # pages edited during a drag
        self.assertIsNone(v._drag)

    def test_single_mode_layout_has_one_page(self):
        v = self.view
        v.set_view_mode(MODE_SINGLE)
        v.go_to(10)
        self.assertEqual(list(v._lay().rects), [10])

    def test_single_mode_scroll_bar_covers_the_document(self):
        v = self.view
        bar = v.verticalScrollBar()
        v.set_view_mode(MODE_SINGLE)
        for fit in (FIT_PAGE, FIT_WIDTH):
            v.set_fit_mode(fit)
            v.go_to(0, force=True)
            self.assertGreaterEqual(bar.maximum(), 299 * v.viewport().height())
            bar.setValue(bar.maximum() // 2)                 # drag to the middle
            self.assertIn(v.page(), (149, 150))
            self.assertEqual(list(v._lay().rects), [v.page()])
            bar.setValue(bar.maximum())
            self.assertEqual((v.page(), v._voffset()), (299, v._voffset_max()))
            bar.setValue(0)
            self.assertEqual((v.page(), v._voffset()), (0, 0))
            v.go_to(150)                                     # and the bar follows the page
            self.assertAlmostEqual(bar.value() / bar.maximum(), 0.5, delta=0.01)

    def test_single_mode_steps_stop_at_the_page_edge(self):
        v = self.view
        bar = v.verticalScrollBar()
        act = bar.SliderAction
        v.set_view_mode(MODE_SINGLE)
        v.set_fit_mode(FIT_WIDTH)
        v.go_to(10)
        end = v._voffset_max()
        self.assertGreater(end, 40)
        bar.triggerAction(act.SliderSingleStepAdd)
        self.assertEqual((v.page(), v._voffset()), (10, 40))
        bar.triggerAction(act.SliderPageStepAdd)
        self.assertEqual((v.page(), v._voffset()), (10, end))
        bar.triggerAction(act.SliderPageStepAdd)
        self.assertEqual((v.page(), v._voffset()), (11, 0))
        bar.triggerAction(act.SliderSingleStepSub)
        self.assertEqual((v.page(), v._voffset()), (10, end))

    def test_single_mode_wheel(self):
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent

        def wheel(target, dy):
            pos = QPointF(5, 5)
            app.sendEvent(target, QWheelEvent(pos, target.mapToGlobal(pos), QPoint(), QPoint(0, dy),
                                              Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                              Qt.ScrollPhase.NoScrollPhase, False))

        v = self.view
        v.set_view_mode(MODE_SINGLE)
        v.set_fit_mode(FIT_WIDTH)
        for target in (v.viewport(), v.verticalScrollBar()):
            v.go_to(10, force=True)
            wheel(target, -120)
            self.assertEqual(v.page(), 10)
            self.assertGreater(v._voffset(), 0)
            for _ in range(50):                              # down to the edge, never past it
                if v._voffset() >= v._voffset_max():
                    break
                wheel(target, -120)
                self.assertEqual(v.page(), 10)
            wheel(target, -120)
            self.assertEqual((v.page(), v._voffset()), (11, 0))
            wheel(target, 120)
            self.assertEqual((v.page(), v._voffset()), (10, v._voffset_max()))

    def test_single_mode_resize_and_zoom_keep_the_page(self):
        v = self.view
        v.set_view_mode(MODE_SINGLE)
        v.set_fit_mode(FIT_WIDTH)
        v.go_to(120)
        for change in (lambda: v.resize(500, 400), lambda: v.set_zoom(3.0), lambda: v.set_zoom(0.3),
                       lambda: v.resize(900, 700), lambda: v.set_fit_mode(FIT_PAGE)):
            change()
            pump()
            self.assertEqual(v.page(), 120)
            self.assertEqual(v.verticalScrollBar().value(), v._scroll().starts[120] + v._voffset())

    def test_single_mode_mixed_page_sizes(self):
        """Dragging over pages of different sizes: each is fitted, and the bar's range stays the same."""
        path = os.path.join(self.tmp.name, "mixed.pdf")
        d = pymupdf.open()
        for i in range(20):
            d.new_page(width=842 if i % 2 else 595, height=595 if i % 2 else 842)
        d.save(path)
        d.close()
        doc = PdfDocument(path)
        v = self.view
        v.set_document(doc)
        v.set_view_mode(MODE_SINGLE)
        bar = v.verticalScrollBar()
        for fit in (FIT_WIDTH, FIT_PAGE):
            v.set_fit_mode(fit)
            maximum = bar.maximum()
            seen = []
            for value in range(0, maximum + 1, 25):
                bar.setValue(value)
                self.assertEqual((bar.value(), bar.maximum()), (value, maximum))
                seen.append(v.page())
            self.assertEqual(seen, sorted(seen))
            self.assertEqual(set(seen), set(range(20)))
        v.set_document(None)
        doc.close()


class ThumbnailTest(unittest.TestCase):
    def test_thumbnails_render_lazily(self):
        tmp = tempfile.TemporaryDirectory()
        path = os.path.join(tmp.name, "t.pdf")
        d = pymupdf.open()
        for _ in range(200):
            d.new_page()
        d.save(path)
        d.close()
        doc = PdfDocument(path)
        worker = RenderWorker()
        panel = ThumbnailPanel(worker)
        panel.resize(170, 500)
        panel.show()
        worker.set_document(doc)
        panel.set_document(doc)
        deadline = time.monotonic() + 5
        while not panel._loaded and time.monotonic() < deadline:
            pump(0.02)
        pump(0.3)
        self.assertIn(0, panel._loaded)
        self.assertLess(len(panel._loaded), 30)  # only visible items + margin
        worker.stop()
        panel.close()
        doc.close()
        tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
