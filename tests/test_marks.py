"""Session 19: underline and strikeout, the highlighter tool's other two kinds."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QEvent

from app.main_window import plain_text
from app.settings import Settings
from core.annotations import TEXT_COLORS
from core.document import PdfDocument
from core.i18n import tr
from tests import test_editing
from tests.test_annotations import mid, send_mouse, to_widget

RED = TEXT_COLORS["red"]
SCALE = 3


def make_turned(path):
    """Page i has /Rotate 90 * i and the word "marker" upright as displayed."""
    d = pymupdf.open()
    for i in range(4):
        p = d.new_page(width=400, height=500)
        p.set_rotation(90 * i)
        p.insert_text(pymupdf.Point(100, 200) * p.derotation_matrix, "marker", fontsize=30, rotate=90 * i)
    d.save(path)
    d.close()


class MarkDocTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "doc.pdf")
        make_turned(self.path)
        self.doc = PdfDocument(self.path)
        self.addCleanup(self.doc.close)

    def red_box(self, index):
        """Bounding box (display points) of the red pixels of page index."""
        img = self.doc.render(index, SCALE)
        xs, ys = [], []
        for y in range(img.height):
            row = img.samples[y * img.stride:y * img.stride + 3 * img.width]
            hits = [x for x in range(img.width) if row[3 * x] > 170 and row[3 * x + 1] < 90]
            if hits:
                xs += (hits[0], hits[-1])
                ys.append(y)
        self.assertTrue(xs, "no line drawn")
        return min(xs) / SCALE, min(ys) / SCALE, max(xs) / SCALE, max(ys) / SCALE

    def check_line(self, index, kind):
        x0, y0, x1, y1 = self.doc.search_page(index, "marker")[0]
        bx0, by0, bx1, by1 = self.red_box(index)
        self.assertAlmostEqual(bx0, x0, delta=3)
        self.assertAlmostEqual(bx1, x1, delta=3)
        self.assertLess(by1 - by0, 6)                           # a thin horizontal line ...
        at = ((by0 + by1) / 2 - y0) / (y1 - y0)                 # ... at this part of the text's height
        self.assertTrue(0.75 < at < 1.1 if kind == "underline" else 0.35 < at < 0.75, (kind, index, at))

    def test_lines_fit_the_text_however_the_page_is_turned(self):
        for kind in ("underline", "strikeout"):
            for i in range(4):
                with self.subTest(kind=kind, rotate=90 * i):
                    self.doc.add_highlight(i, *mid(self.doc.search_page(i, "marker")[0]), RED, kind)
                    self.check_line(i, kind)
                    self.doc.undo()

    def test_saved_as_annotations_after_rotating(self):
        for i, kind in enumerate(("underline", "strikeout")):
            self.doc.add_highlight(i, *mid(self.doc.search_page(i, "marker")[0]), RED, kind)
        self.doc.rotate([0], 90)
        self.doc.save()
        with pymupdf.open(self.path) as d:
            self.assertEqual([[a.type[1] for a in p.annots()] for p in d], [["Underline"], ["StrikeOut"], [], []])
        self.doc.rotate([0], -90)
        self.check_line(0, "underline")
        self.check_line(1, "strikeout")

    def test_undo_names(self):
        self.doc.add_highlight(0, *mid(self.doc.search_page(0, "marker")[0]), RED, "strikeout")
        self.assertEqual(self.doc.history.peek_undo().text_key, "cmd.strikeout")
        self.doc.delete_annot(0, 0)
        self.assertEqual(self.doc.history.peek_undo().text_key, "cmd.delete_strikeout")


class MarkToolTest(unittest.TestCase):
    """EditingTest's window, without running its tests again."""
    setUp = test_editing.EditingTest.setUp
    tearDown = test_editing.EditingTest.tearDown

    def drag(self, page=0):
        a, b = mid(self.doc.search_page(page, "marker")[0])
        for kind, pos in ((QEvent.Type.MouseButtonPress, a), (QEvent.Type.MouseMove, b),
                          (QEvent.Type.MouseButtonRelease, b)):
            send_mouse(self.view, kind, to_widget(self.view, page, pos))

    def test_kinds_and_button(self):
        w = self.win
        for kind in ("underline", "strikeout", "highlight"):
            icon = w.a_highlight.icon().cacheKey()
            w.mark_actions[kind].trigger()
            self.assertEqual(self.view.tool(), "highlight")
            self.assertTrue(w.a_highlight.isChecked())
            self.assertEqual([k for k, a in w.mark_actions.items() if a.isChecked()], [kind])
            self.assertNotEqual(w.a_highlight.icon().cacheKey(), icon)
            self.assertTrue(w.a_highlight.toolTip().startswith(plain_text(tr(f"act.{kind}"))))
            self.drag()
            self.assertEqual(self.doc.pages[0].annots[-1].kind, kind)
            self.assertEqual(self.settings.mark_kind(), kind)
        w.mark_actions["highlight"].trigger()               # again: off
        self.assertEqual(self.view.tool(), "select")
        self.assertFalse(any(a.isChecked() for a in w.mark_actions.values()))

    def test_button_repeats_the_last_kind(self):
        w = self.win
        w.set_mark("strikeout")
        w.set_select_tool()
        w.a_highlight.trigger()
        self.drag()
        self.assertEqual(self.doc.pages[0].annots[0].kind, "strikeout")

    def test_colors_fit_the_kind(self):
        w = self.win

        def shown(actions):
            return {a.isVisible() for a in actions.values()}
        self.assertEqual((shown(w.color_actions), shown(w.line_color_actions)), ({True}, {False}))
        w.set_mark("underline")
        self.assertEqual((shown(w.color_actions), shown(w.line_color_actions)), ({False}, {True}))
        self.drag()
        self.assertEqual(self.doc.pages[0].annots[0].color, RED)
        w.line_color_actions["blue"].trigger()
        self.assertEqual(w.mark_kind, "underline")
        self.drag()
        self.assertEqual(self.doc.pages[0].annots[1].color, TEXT_COLORS["blue"])
        again = type(w)(Settings(self.settings._s.fileName()))      # remembered
        self.assertEqual((again.mark_kind, again.line_color), ("underline", "blue"))
        again.close()


if __name__ == "__main__":
    unittest.main()
