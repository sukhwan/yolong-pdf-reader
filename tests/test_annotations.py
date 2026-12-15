"""Session 7: highlighter -- core selection, commands, saving/export (incl. rotated pages) and window tests."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QMenu

from core import annotations
from core.annotations import COLORS, AnnotCmd, Highlight, select_rects, select_span, span_text
from core.document import PdfDocument
from core.page_ops import MoveCmd, PageRef, RotateCmd
from tests import test_editing
from tests.test_editing import make_pdf
from tests.test_tabs import pump

GREEN = COLORS["green"]


def words_of(lines):
    """Fake get_text('words'): each line is a list of (x0, x1); y from the line number."""
    out = []
    for li, line in enumerate(lines):
        for wi, (x0, x1) in enumerate(line):
            out.append((x0, li * 20, x1, li * 20 + 10, "w", 0, li, wi))
    return out


def mid(rect):
    """Left-middle and right-middle points of a display rect (a drag across the word)."""
    x0, y0, x1, y1 = rect
    return (x0 + 1, (y0 + y1) / 2), (x1 - 1, (y0 + y1) / 2)


def saved_highlights(path, page):
    d = pymupdf.open(path)
    try:
        p = d[page]
        out = []
        for a in p.annots():
            v = a.vertices
            xs, ys = [x for x, _ in v], [y for _, y in v]
            out.append((a.type[1], tuple(round(c, 2) for c in a.colors["stroke"]),
                        (min(xs), min(ys), max(xs), max(ys)), p.search_for("marker")[0]))
        return out
    finally:
        d.close()


class SelectRectsTest(unittest.TestCase):
    def test_flow_selection_merges_lines(self):
        words = words_of([[(10, 30), (40, 60)], [(10, 30), (40, 60)], [(10, 30)]])
        rects = select_rects(words, (45, 5), (15, 25))      # backwards drag works too
        self.assertEqual(rects, ((40, 0, 60, 10), (10, 20, 30, 30)))

    def test_span_text_breaks_lines(self):
        words = words_of([[(10, 30), (40, 60)], [(10, 30), (40, 60)]])
        self.assertEqual(span_text(select_span(words, (45, 5), (15, 25))), "w\nw")
        self.assertEqual(span_text(select_span(words, (12, 5), (55, 25))), "ww\nww")
        self.assertEqual(select_span(words, (200, 200), (200, 200)), [])

    def test_click(self):
        words = words_of([[(10, 30), (40, 60)]])
        self.assertEqual(select_rects(words, (12, 5), (12, 5)), ((10, 0, 30, 10),))
        self.assertEqual(select_rects(words, (200, 200), (200, 200)), ())
        self.assertEqual(select_rects([], (0, 0), (5, 5)), ())

    def test_contains(self):
        h = Highlight(((0, 0, 10, 10), (20, 0, 30, 10)))
        self.assertTrue(h.contains(25, 5))
        self.assertFalse(h.contains(15, 5))


class AnnotCmdTest(unittest.TestCase):
    def test_follows_page_edits(self):
        h = Highlight(((1, 2, 3, 4),), GREEN)
        refs = [PageRef(i) for i in range(3)]
        cmd = AnnotCmd(1, (h,), "cmd.highlight")
        self.assertEqual(cmd.apply(refs), [1])
        RotateCmd([1], 90).apply(refs)
        MoveCmd([1], 3).apply(refs)
        self.assertEqual(refs[2], PageRef(1, 90, annots=(h,)))
        MoveCmd([2], 1).apply(refs)
        RotateCmd([1], -90).apply(refs)
        cmd.undo(refs)
        self.assertEqual(refs, [PageRef(i) for i in range(3)])


class DocumentHighlightTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "doc.pdf")
        make_pdf(self.path, 3)
        self.doc = PdfDocument(self.path)

    def tearDown(self):
        self.doc.close()
        self.tmp.cleanup()

    def highlight(self, index, color=GREEN):
        """Drag along "marker" in its reading direction (selection is per character since session 12.5)."""
        ref = self.doc.pages[index]
        r = self.doc._docs[ref.source][ref.src].search_for("marker")[0]
        m = self.doc._matrix(ref)
        y = (r.y0 + r.y1) / 2
        a, b = pymupdf.Point(r.x0 + 1, y) * m, pymupdf.Point(r.x1 - 1, y) * m
        return self.doc.add_highlight(index, tuple(a), tuple(b), color)

    def test_selection_is_per_character(self):
        """A line without spaces is one word; dragging inside it selects only the characters passed over."""
        page = self.doc._doc[0]
        page.insert_text((72, 300), "abcdefghij", fontsize=20)
        self.doc._words.clear()
        box = {ch[4]: ch[:4] for ch in annotations.page_chars(page)}
        c, e = box["c"], box["e"]
        a, b = ((c[0] + c[2]) / 2, (c[1] + c[3]) / 2), ((e[0] + e[2]) / 2, (e[1] + e[3]) / 2)
        self.assertEqual(self.doc.selected_text(0, a, b), "cde")
        (x0, _, x1, _), = self.doc.text_rects(0, a, b)
        self.assertAlmostEqual(x0, c[0], delta=0.5)
        self.assertAlmostEqual(x1, e[2], delta=0.5)

    def check_saved(self, path, page, rotation=0):
        (kind, color, box, word), = saved_highlights(path, page)
        self.assertEqual(kind, "Highlight")
        self.assertEqual(color, tuple(round(c, 2) for c in GREEN))
        for got, want in zip(box, word):
            self.assertAlmostEqual(got, want, delta=1.0)
        d = pymupdf.open(path)
        self.assertEqual(d[page].rotation, rotation)
        d.close()

    def test_add_undo_delete_render(self):
        before = self.doc.render(1, 1.0).samples
        self.assertEqual(self.highlight(1), [1])
        self.assertTrue(self.doc.modified)
        self.assertEqual(len(self.doc.pages[1].annots), 1)
        self.assertNotEqual(self.doc.render(1, 1.0).samples, before)
        # the temporary drawing annotation is removed again
        self.assertEqual(list(self.doc._docs[0][1].annots()), [])
        word = self.doc.search_page(1, "marker")[0]
        k = self.doc.annot_at(1, ((word[0] + word[2]) / 2, (word[1] + word[3]) / 2))
        self.assertEqual(k, 0)
        self.assertEqual(self.doc.annot_at(1, (5, 5)), -1)
        self.doc.delete_annot(1, 0)
        self.assertEqual(self.doc.pages[1].annots, ())
        self.doc.undo()
        self.assertEqual(len(self.doc.pages[1].annots), 1)
        self.doc.undo()
        self.assertFalse(self.doc.modified)
        self.assertEqual(self.doc.render(1, 1.0).samples, before)
        self.assertIsNone(self.doc.add_highlight(1, (500, 800), (500, 800), GREEN))

    def test_reopen_copy_draws_highlight(self):
        self.highlight(0)
        copy = self.doc.reopen()
        try:
            self.assertEqual(copy.pages, self.doc.pages)
            self.assertEqual(copy.render(0, 1.0).samples, self.doc.render(0, 1.0).samples)
        finally:
            copy.close()

    def test_save_select_path_rotated(self):
        self.doc.rotate([1], 90)
        self.highlight(1)                # drawn on the rotated page (display coordinates)
        self.doc.rotate([2], 270)
        self.highlight(2)
        self.doc.rotate([2], 90)         # highlight first, rotate afterwards
        self.doc.move([0], 3)
        self.doc.save()
        self.check_saved(self.path, 0, 90)
        self.check_saved(self.path, 1, 0)
        self.assertEqual(self.doc.pages[0].annots, ())   # now real annotations of the file

    def test_save_build_path_and_export(self):
        self.doc.rotate([0], 180)
        self.highlight(0)
        self.doc.insert_blank(1, (100, 100))
        self.assertIsNone(self.doc.add_highlight(1, (1, 1), (90, 90), GREEN))   # no text
        out = os.path.join(self.tmp.name, "part.pdf")
        self.doc.export_pages([0], out)
        self.check_saved(out, 0, 180)
        self.doc.save()
        self.check_saved(self.path, 0, 180)
        self.assertEqual(self.doc.page_count, 4)


def send_mouse(view, kind, pos):
    btn = Qt.MouseButton.LeftButton
    held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else btn
    vp = view.viewport()
    ev = QMouseEvent(kind, pos, vp.mapToGlobal(pos), btn, held, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(vp, ev)


def to_widget(view, page, pt):
    x, y, w, _ = view._lay().rects[page]
    s = w / view._sizes[page][0]
    ox, oy = view._origin()
    return QPointF(x + pt[0] * s - view.horizontalScrollBar().value() + ox,
                   y + pt[1] * s - view.verticalScrollBar().value() + oy)


class WindowHighlightTest(test_editing.EditingTest):
    """Reuses EditingTest's setup (6-page doc.pdf, dialogs replaced); its own tests are not re-run."""

    def drag(self, page):
        a, b = mid(self.doc.search_page(page, "marker")[0])
        send_mouse(self.view, QEvent.Type.MouseButtonPress, to_widget(self.view, page, a))
        send_mouse(self.view, QEvent.Type.MouseMove, to_widget(self.view, page, b))
        self.assertTrue(self.view._preview)
        send_mouse(self.view, QEvent.Type.MouseButtonRelease, to_widget(self.view, page, b))

    def test_drag_highlight_undo_delete_save(self):
        w = self.win
        self.assertEqual(self.view.tool(), "select")
        w.set_highlight_color("green")       # also turns the tool on
        self.assertTrue(w.a_highlight.isChecked())
        self.assertEqual(self.settings.highlight_color(), "green")
        self.assertEqual(self.view.tool(), "highlight")
        self.view.verticalScrollBar().setValue(40)
        pump(0.05)
        self.drag(0)
        self.assertEqual(self.view.verticalScrollBar().value(), 40)   # no jump
        self.assertEqual(self.doc.pages[0].annots[0].color, GREEN)
        self.assertTrue(self.doc.modified)
        self.assertTrue(w.tabs.tabText(0).endswith("*"))
        self.assertTrue(w.undo())
        self.assertEqual(self.doc.pages[0].annots, ())
        self.assertTrue(w.redo())
        word = self.doc.search_page(0, "marker")[0]
        k = self.doc.annot_at(0, ((word[0] + word[2]) / 2, (word[1] + word[3]) / 2))
        self.assertTrue(w.delete_highlight(0, k))
        self.assertEqual(self.doc.pages[0].annots, ())
        self.assertTrue(w.undo())
        pump(0.3)                             # the worker renders the page with its own copy
        self.assertTrue(w.save())
        self.assertEqual(len(saved_highlights(self.path, 0)), 1)
        w.set_highlighter(False)
        self.assertEqual(self.view.tool(), "select")

    def test_select_copy_and_hand_scroll(self):
        """Session 12.5: the select tool (default) keeps a drag selection and copies it; the hand tool pans."""
        from PySide6.QtWidgets import QApplication
        w = self.win
        self.assertTrue(w.a_select.isChecked())
        QApplication.clipboard().setText("")
        self.assertFalse(w.copy_selection())        # nothing selected yet
        self.drag(0)
        self.assertEqual(self.view.selected_text(), "marker")
        self.assertTrue(w.copy_selection())
        self.assertEqual(QApplication.clipboard().text(), "marker")
        self.assertEqual(self.doc.pages[0].annots, ())   # selecting does not edit the document
        self.assertFalse(self.doc.modified)
        w.set_select_tool(False)                    # unchecking the select button keeps it on
        self.assertTrue(w.a_select.isChecked())
        w.set_hand_tool(True)
        self.assertEqual(self.view.tool(), "hand")
        self.assertFalse(w.a_select.isChecked())
        self.assertEqual(self.view.selected_text(), "")  # a tool change drops the selection
        self.view.set_zoom(3.0)
        pump(0.05)
        v = self.view.verticalScrollBar()
        v.setValue(100)
        start = QPointF(300, 400)
        send_mouse(self.view, QEvent.Type.MouseButtonPress, start)
        send_mouse(self.view, QEvent.Type.MouseMove, start - QPointF(0, 60))
        send_mouse(self.view, QEvent.Type.MouseButtonRelease, start - QPointF(0, 60))
        self.assertEqual(v.value(), 160)            # dragging up scrolls down
        w.set_hand_tool(False)
        self.assertEqual(self.view.tool(), "select")

    def test_select_all(self):
        """Ctrl+A: all the text of the document on the page view (back to the select tool), every page in the
        thumbnail panel when it has the focus."""
        from PySide6.QtWidgets import QApplication
        w = self.win
        w.set_hand_tool(True)
        w.view.setFocus()
        w.select_all()
        self.assertEqual(self.view.tool(), "select")
        text = self.view.selected_text()
        for i in range(self.doc.page_count):
            self.assertIn(self.doc.page_text(i).strip(), text)
        self.view.grab()                             # paints the selection of the pages in view
        self.assertTrue(self.view._all)
        self.assertTrue(w.copy_selection())
        self.assertEqual(QApplication.clipboard().text(), text)
        self.drag(0)                                 # a new drag replaces it
        self.assertEqual(self.view.selected_text(), "marker")
        w.dock.show()
        w.side_tabs.setCurrentWidget(w.thumbs)
        w.thumbs.setFocus()
        w.activateWindow()
        pump(0.05)
        self.assertIs(QApplication.focusWidget(), w.thumbs)
        w.select_all()
        self.assertEqual(w.thumbs.selected_pages(), list(range(self.doc.page_count)))
        self.assertEqual(self.view.selected_text(), "marker")   # the page view's selection is untouched
        w.thumbs.select_pages([1])
        w.thumbs.pageRequested.emit(1)               # a thumbnail click: the page view gets the focus
        self.assertIsNot(QApplication.focusWidget(), w.thumbs)
        w.select_all()                               # still means the thumbnails
        self.assertEqual(w.thumbs.selected_pages(), list(range(self.doc.page_count)))
        send_mouse(self.view, QEvent.Type.MouseButtonPress, QPointF(5, 5))    # back on the page
        send_mouse(self.view, QEvent.Type.MouseButtonRelease, QPointF(5, 5))
        w.select_all()
        self.assertIsNotNone(self.view._all)

    def test_toolbar_buttons_show_drawn_icons(self):
        """The highlighter and text buttons show a drawn icon (not a bare color square); the name is the tooltip."""
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QToolBar
        tb = self.win.findChild(QToolBar, "main_toolbar")
        for act in (self.win.a_highlight, self.win.a_text):
            btn = tb.widgetForAction(act)
            self.assertEqual(btn.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonIconOnly)
            self.assertFalse(act.icon().isNull())
            self.assertTrue(act.toolTip().startswith(act.iconText()))
        before = self.win.a_text.icon().cacheKey()
        self.win.set_text_color("red")
        self.assertNotEqual(self.win.a_text.icon().cacheKey(), before)   # the icon follows the color

    def test_view_mode_buttons(self):
        """Continuous / single / two pages are toolbar buttons with drawn icons, checked like the View menu."""
        from PySide6.QtWidgets import QToolBar
        from core.layout import MODE_SINGLE, MODE_TWO
        tb = self.win.findChild(QToolBar, "main_toolbar")
        acts = self.win.mode_actions
        keys = {a.icon().cacheKey() for a in acts.values()}
        self.assertEqual(len(keys), 3)
        for a in acts.values():
            self.assertIsNotNone(tb.widgetForAction(a))
            self.assertFalse(a.icon().isNull())
        tb.widgetForAction(acts[MODE_TWO]).click()
        self.assertEqual(self.view.view_mode(), MODE_TWO)
        self.assertTrue(acts[MODE_TWO].isChecked())
        tb.widgetForAction(acts[MODE_SINGLE]).click()
        self.assertEqual(self.view.view_mode(), MODE_SINGLE)
        self.assertFalse(acts[MODE_TWO].isChecked())

    def test_zoom_fit_slideshow_fullscreen_buttons_show_drawn_icons(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QToolBar
        tb = self.win.findChild(QToolBar, "main_toolbar")
        for acts in ((self.win.a_zoom_in, self.win.a_zoom_out), (self.win.a_fit_width, self.win.a_fit_page),
                     (self.win.a_slideshow, self.win.a_fullscreen)):
            self.assertNotEqual(acts[0].icon().cacheKey(), acts[1].icon().cacheKey())
            for act in acts:
                self.assertFalse(act.icon().isNull())
                self.assertEqual(tb.widgetForAction(act).toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonIconOnly)

    def test_new_tab_gets_tool(self):
        self.win.set_highlighter(True)
        other = os.path.join(self.tmp.name, "other.pdf")
        make_pdf(other, 2)
        self.assertTrue(self.win.open_path(other))
        self.assertEqual(self.win.view.tool(), "highlight")

    def test_context_menu_copies_the_selection(self):
        shown = []

        class Menu(QMenu):          # patching QMenu.exec itself has no effect: the real menu would wait for a click
            def exec(self, *_):
                shown.append(self.actions())

        with mock.patch("app.annotate.QMenu", Menu):
            self.win._page_context(0, (300, 300), QPoint(0, 0))
            self.view.select_all()
            self.win._page_context(0, (300, 300), QPoint(0, 0))
        self.assertNotIn(self.win.a_copy, shown[0])
        self.assertIs(shown[1][0], self.win.a_copy)
        QApplication.clipboard().clear()
        shown[1][0].trigger()
        self.assertIn("page 1 marker", QApplication.clipboard().text())


for _name in [n for n in dir(test_editing.EditingTest) if n.startswith("test_")]:
    setattr(WindowHighlightTest, _name, None)


if __name__ == "__main__":
    unittest.main()
