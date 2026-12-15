"""Session 19: the pen draws free lines, saved as Ink annotations."""
import math
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QEvent, Qt

from app.settings import Settings
from core.annotations import TEXT_COLORS, make_ink
from core.document import PdfDocument
from tests import test_editing
from tests.test_annotations import send_mouse, to_widget
from tests.test_editing import pump
from tests.test_marks import make_turned

RED, BLUE = TEXT_COLORS["red"], TEXT_COLORS["blue"]
ZIGZAG = [(50, 300), (120, 350), (200, 300)]


class InkTest(unittest.TestCase):
    def test_dot(self):
        self.assertEqual(len(make_ink([(5, 5)], RED, 2).points), 2)
        self.assertEqual(make_ink([(5, 5), (5, 5)], RED, 2).points[0], (5, 5))

    def test_smooth_but_small(self):
        circle = [(100 + 50 * math.cos(t / 10), 100 + 50 * math.sin(t / 10)) for t in range(63)]
        ink = make_ink(circle, RED, 2)
        self.assertLess(len(ink.points), 130)
        self.assertTrue(all(abs(math.hypot(x - 100, y - 100) - 50) < 0.3 for x, y in ink.points))
        self.assertEqual(ink.points[0], (150, 100))
        self.assertEqual(len(make_ink([(i, 2 * i) for i in range(200)], RED, 2).points), 2)     # a straight line
        self.assertTrue(ink.contains(150, 102))
        self.assertFalse(ink.contains(100, 100))            # inside the circle


class PenDocTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "doc.pdf")
        make_turned(self.path)
        self.doc = PdfDocument(self.path)
        self.addCleanup(self.doc.close)

    def pixel(self, index, x, y):
        img = self.doc.render(index, 2)
        k = int(y * 2) * img.stride + int(x * 2) * 3
        return tuple(round(c / 255, 1) for c in img.samples[k:k + 3])

    def test_drawn_where_the_mouse_was_on_turned_pages(self):
        red = tuple(round(c, 1) for c in RED)
        for i in range(4):
            self.doc.add_ink(i, ZIGZAG, RED, 5)
            self.assertEqual(self.pixel(i, 85, 325), red)
            self.assertEqual(self.pixel(i, 120, 300), (1, 1, 1))
            self.assertEqual(self.doc.annot_at(i, (85, 326)), 0)
            self.assertEqual(self.doc.annot_at(i, (120, 300)), -1)

    def test_save_then_delete_by_its_line(self):
        self.doc.add_ink(1, ZIGZAG, RED, 5)
        self.doc.rotate([1], 90)
        self.doc.rotate([1], -90)
        self.doc.save()
        with pymupdf.open(self.path) as d:
            page = d[1]         # an annot is only valid while its page lives
            a, = page.annots()
            self.assertEqual((a.type[1], a.border["width"]), ("Ink", 5))
        self.assertIsNone(self.doc.file_annot_at(1, (120, 300)))        # between the lines
        hit = self.doc.file_annot_at(1, (85, 325))
        self.assertEqual(hit.kind, "Ink")
        self.doc.edit_file_annot(1, hit.idx)
        self.assertEqual(self.pixel(1, 85, 325), (1, 1, 1))

    def test_blank_page_and_undo(self):
        self.doc.insert_blank(1, (400, 500))
        self.doc.add_ink(1, ZIGZAG, BLUE, 2.5)
        self.assertNotEqual(self.pixel(1, 85, 325), (1, 1, 1))
        self.doc.delete_annot(1, 0)
        self.assertEqual(self.doc.history.peek_undo().text_key, "cmd.delete_pen")
        self.doc.undo()
        self.assertEqual(len(self.doc.pages[1].annots), 1)


class PenToolTest(unittest.TestCase):
    """EditingTest's window, without running its tests again."""
    setUp = test_editing.EditingTest.setUp
    tearDown = test_editing.EditingTest.tearDown

    def mouse(self, kind, pt, page=0):
        send_mouse(self.view, kind, to_widget(self.view, page, pt))

    def draw(self, *pts):
        self.mouse(QEvent.Type.MouseButtonPress, pts[0])
        for pt in pts[1:]:
            self.mouse(QEvent.Type.MouseMove, pt)
        self.mouse(QEvent.Type.MouseButtonRelease, pts[-1])

    def color_at(self, pt):
        pos = to_widget(self.view, 0, pt).toPoint()
        c = self.view.viewport().grab().toImage().pixelColor(pos)
        near = {name: all(abs(a - 255 * b) < 4 for a, b in zip((c.red(), c.green(), c.blue()), rgb))
                for name, rgb in (("blue", BLUE), ("white", (1, 1, 1)))}
        return next((name for name, ok in near.items() if ok), c.name())

    def test_draw_undo(self):
        w, blue = self.win, "blue"
        w.a_pen.trigger()
        self.assertEqual(self.view.tool(), "pen")
        w.pen_width_actions["thick"].trigger()
        self.mouse(QEvent.Type.MouseButtonPress, (50, 150))
        self.mouse(QEvent.Type.MouseMove, (150, 150))
        self.assertEqual(self.color_at((100, 150)), blue)            # while drawing
        self.mouse(QEvent.Type.MouseButtonRelease, (150, 150))
        self.assertEqual(self.color_at((100, 150)), blue)            # before the new render arrives
        self.draw((50, 180), (150, 180))
        self.assertEqual((self.color_at((100, 150)), self.color_at((100, 180))), (blue, blue))
        pump(0.5)
        self.assertEqual(self.view._fresh, {})                       # now part of the page's image
        self.assertEqual((self.color_at((100, 150)), self.color_at((100, 180))), (blue, blue))
        self.assertEqual([(a.kind, a.width) for a in self.doc.pages[0].annots], [("pen", 5.0)] * 2)
        w.undo()
        pump(0.5)
        self.assertEqual((self.color_at((100, 150)), self.color_at((100, 180))), (blue, "white"))

    def test_cursor(self):
        w, cursor = self.win, self.view.viewport().cursor
        w.set_pen(color="red")
        self.assertEqual(cursor().shape(), Qt.CursorShape.BitmapCursor)
        red, spot = cursor().pixmap().toImage(), cursor().hotSpot()
        self.assertGreater(red.pixelColor(spot.x(), spot.y()).alpha(), 0)       # the tip is where it draws
        w.set_pen(color="blue")
        self.assertNotEqual(cursor().pixmap().toImage(), red)
        w.set_select_tool()
        self.assertEqual(cursor().shape(), Qt.CursorShape.IBeamCursor)

    def test_dot_and_slow_drag(self):
        self.win.set_pen_tool()
        self.draw((60, 160))
        self.assertEqual(len(self.doc.pages[0].annots[0].points), 2)
        self.mouse(QEvent.Type.MouseButtonPress, (60, 200))
        for i in range(1, 101):
            self.mouse(QEvent.Type.MouseMove, (60 + i, 200))
        self.assertLess(len(self.view._stroke), 70)                  # not one point per pixel
        self.assertAlmostEqual(self.view._stroke[-1][0], 160, delta=1)
        self.mouse(QEvent.Type.MouseButtonRelease, (160, 200))
        self.assertAlmostEqual(self.doc.pages[0].annots[1].points[-1][0], 160, delta=1)

    def test_changing_the_tool_drops_the_stroke(self):
        self.win.set_pen_tool()
        self.mouse(QEvent.Type.MouseButtonPress, (60, 160))
        self.mouse(QEvent.Type.MouseMove, (90, 160))
        self.win.set_select_tool()
        self.mouse(QEvent.Type.MouseButtonRelease, (90, 160))
        self.assertEqual((self.view._stroke, self.doc.pages[0].annots), ([], ()))

    def test_settings_remembered(self):
        w = self.win
        self.assertEqual((w.pen_color, w.pen_width), ("blue", "medium"))
        icon = w.a_pen.icon().cacheKey()
        w.pen_color_actions["red"].trigger()
        w.pen_width_actions["thin"].trigger()
        self.assertTrue(w.a_pen.isChecked())
        self.assertNotEqual(w.a_pen.icon().cacheKey(), icon)
        again = type(w)(Settings(self.settings._s.fileName()))
        self.assertEqual((again.pen_color, again.pen_width), ("red", "thin"))
        again.close()


if __name__ == "__main__":
    unittest.main()
