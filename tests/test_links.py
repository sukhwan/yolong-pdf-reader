"""Session 19: links on a page (to another page, the web, mail) are followed by a click."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QHelpEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QToolTip

from core import links
from core.document import PdfDocument, _to_pdf
from core.layout import MODE_SINGLE
from tests import test_editing
from tests.test_annotations import send_mouse, to_widget

ACTIONS = ("/A<</S/GoTo/D[{p} 0 R/XYZ 150 500 0]>>", "/Dest[{p} 0 R/Fit]", "/Dest(name)", "/Dest(nowhere)",
           "/A<</S/URI/URI(https://example.com/a b)>>", "/A<</S/Launch/F(calc.exe)>>",
           "/A<</S/GoToR/F(other.pdf)/D[0/Fit]>>", "/A<</S/URI/URI(mailto:a@example.com)>>")


def rect(k):
    """PDF coordinates of link k on page 0."""
    return 100, 700 - 40 * k, 200, 720 - 40 * k


def make_links(path, rot=0, crop=False, target=2, pages=4):
    d = pymupdf.open()
    for i in range(pages):
        d.new_page(width=600, height=800).insert_text((100, 95), f"page {i + 1} marker")
    for p in d:
        if crop:
            p.set_cropbox(pymupdf.Rect(50, 50, 550, 750))
        p.set_rotation(rot)
    to, refs = d.page_xref(target), []
    for k, action in enumerate(ACTIONS):
        x = d.get_new_xref()
        d.update_object(x, "<</Type/Annot/Subtype/Link/Rect[%d %d %d %d]%s>>" % (*rect(k), action.format(p=to)))
        refs.append(f"{x} 0 R")
    d.xref_set_key(d.page_xref(0), "Annots", f"[{' '.join(refs)}]")
    n = d.get_new_xref()
    d.update_object(n, f"<</Names[(name)[{to} 0 R/XYZ 150 500 0]]>>")
    d.xref_set_key(d.pdf_catalog(), "Names", f"<</Dests {n} 0 R>>")
    d.save(path)
    d.close()


class LinkDocTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)        # after the documents are closed
        self.path = os.path.join(self.tmp.name, "links.pdf")

    def spot(self, doc, k, index=0, extra=0):
        """Display point of the middle of link k."""
        page = doc._doc.load_page(0)
        x0, y0, x1, y1 = rect(k)
        pt = pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2) * ~_to_pdf(page)
        return tuple(self.turn(pt, page.rect, extra))

    @staticmethod
    def turn(pt, box, extra):
        x, y = pt
        return {0: (x, y), 90: (box.height - y, x), 180: (box.width - x, box.height - y),
                270: (y, box.width - x)}[extra]

    def test_rotated_and_cropped_pages(self):
        for rot in (0, 90, 180, 270):
            for crop in (False, True):
                for extra in (0, 90, 180, 270):
                    with self.subTest(rot=rot, crop=crop, extra=extra):
                        make_links(self.path, rot, crop)
                        doc = PdfDocument(self.path)
                        try:
                            if extra:
                                doc.rotate([0, 2], extra)
                            page = doc._doc.load_page(2)
                            want = self.turn(pymupdf.Point(150, 500) * ~_to_pdf(page), page.rect, extra)
                            for k in (0, 2):
                                link = doc.link_at(0, self.spot(doc, k, extra=extra))
                                t = doc.link_target(0, link)
                                self.assertEqual((t.kind, t.page), (links.PAGE, 2))
                                for a, b in zip(t.point, want):
                                    self.assertAlmostEqual(a, b, places=2)
                            self.assertIsNone(doc.link_at(0, (1, 1)))
                        finally:
                            doc.close()

    def test_targets_follow_page_edits(self):
        make_links(self.path)
        doc = PdfDocument(self.path)
        self.addCleanup(doc.close)
        pt = self.spot(doc, 1)
        link = doc.link_at(0, pt)
        self.assertEqual(doc.link_target(0, link), links.Target(links.PAGE, 2))    # /Fit: no point
        doc.insert_blank(1, (600, 800))
        self.assertIsNone(doc.link_at(1, pt))
        self.assertEqual(doc.link_target(0, link).page, 3)
        doc.delete([3])
        self.assertEqual(doc.link_target(0, link).kind, links.GONE)
        doc.undo()
        self.assertEqual(doc.link_target(0, link).page, 3)
        doc.save()
        self.assertEqual(doc.link_target(0, doc.link_at(0, pt)).page, 3)

    def test_inserted_file_keeps_its_own_targets(self):
        make_links(self.path)
        first = os.path.join(self.tmp.name, "first.pdf")
        test_editing.make_pdf(first, 3)
        doc, other = PdfDocument(first), PdfDocument(self.path)
        self.addCleanup(doc.close)
        doc.insert_documents([other], 3)
        link = doc.link_at(3, (150, 90))
        self.assertEqual(doc.link_target(3, link).page, 5)

    def test_what_leaves_the_document(self):
        make_links(self.path)
        doc = PdfDocument(self.path)
        self.addCleanup(doc.close)
        t = [doc.link_target(0, doc.link_at(0, self.spot(doc, k))) for k in range(len(ACTIONS))]
        self.assertEqual([x.kind for x in t[3:]],
                         [links.GONE, links.WEB, links.BLOCKED, links.BLOCKED, links.WEB])
        self.assertEqual(t[4].address, "https://example.com/a%20b")
        self.assertEqual(t[7].address, "mailto:a@example.com")

    def test_web_address(self):
        for bad in ("file:///c:/windows/calc.exe", "file:calc.exe", "javascript:alert(1)", "tel:123",
                    "ms-settings:", "\\\\server\\x", "https://", "https://a.com/\nb", "mailto:"):
            self.assertEqual(links.web_address(bad), "", bad)
        self.assertEqual(links.web_address("file://www.example.com/x"), "https://www.example.com/x")
        self.assertEqual(links.web_address("HTTP://example.com"), "HTTP://example.com")
        self.assertEqual(links.host("https://bank.com@evil.com/"), "evil.com")
        self.assertEqual(links.host(links.web_address("https://evil.com\\@bank.com/")), "bank.com")


class LinkClickTest(test_editing.EditingTest):
    """Reuses EditingTest's window; opens a file with links in it."""

    def setUp(self):
        super().setUp()
        self.asked_links, self.opened, self.yes = [], [], True
        self.win.ask_open_link = lambda url: self.asked_links.append(url) or self.yes
        self.win.open_link = lambda url: self.opened.append(url) or True
        path = os.path.join(self.tmp.name, "links.pdf")
        make_links(path)
        self.win.open_path(path)
        self.view = self.win.view
        self.doc = self.view.document()

    def at(self, k, dx=0):
        x0, y0, x1, y1 = rect(k)
        self.view.show_point(0, (0, 60))
        y = 800 - (y0 + y1) / 2
        x, top, w, _ = self.view._lay().rects[0]
        s = w / 600
        ox, oy = self.view._origin()
        return QPointF(x + (150 + dx) * s - self.view.horizontalScrollBar().value() + ox,
                       top + y * s - self.view._voffset() + oy)

    def click(self, k):
        pos = self.at(k)
        send_mouse(self.view, QEvent.Type.MouseButtonPress, pos)
        send_mouse(self.view, QEvent.Type.MouseButtonRelease, pos)

    def hover(self, pos):
        none = Qt.MouseButton.NoButton
        vp = self.view.viewport()
        QApplication.sendEvent(vp, QMouseEvent(QEvent.Type.MouseMove, pos, vp.mapToGlobal(pos), none, none,
                                               Qt.KeyboardModifier.NoModifier))
        return vp.cursor().shape()

    def test_page_link_scrolls_to_its_place(self):
        for mode in (None, MODE_SINGLE):
            if mode:
                self.view.set_view_mode(mode)
            self.view.set_zoom(2.0)
            for hand in (False, True):
                self.win.set_hand_tool(hand)
                self.click(0)
                top = to_widget(self.view, 2, (150, 300)) if not mode else None
                self.assertEqual(self.view.page(), 2)
                if top:
                    self.assertAlmostEqual(top.y(), 12, delta=3)
                else:
                    self.assertAlmostEqual(self.view._voffset(), 300 * 2, delta=3)
        self.assertEqual(self.opened, [])

    def test_web_link_asks_first(self):
        self.yes = False
        self.click(4)
        self.assertEqual((self.asked_links, self.opened), (["https://example.com/a%20b"], []))
        self.yes = True
        self.click(4)
        self.assertEqual(self.opened, ["https://example.com/a%20b"])
        self.click(5)              # starts a program: never
        self.click(6)
        self.assertEqual((len(self.asked_links), len(self.opened)), (2, 1))
        self.assertTrue(self.win.statusBar().currentMessage())

    def test_question_is_plain_text(self):
        box = self.win.link_question("https://example.com/<b>x</b>" + "y" * 1000)
        self.assertEqual(box.textFormat(), Qt.TextFormat.PlainText)
        self.assertIn("example.com", box.text())
        self.assertLess(len(box.text()), 600)
        box.deleteLater()

    def test_cursor_and_other_tools(self):
        pos, off = self.at(4), self.at(4, dx=200)
        self.assertEqual(self.hover(pos), Qt.CursorShape.PointingHandCursor)
        self.assertEqual(self.hover(off), Qt.CursorShape.IBeamCursor)
        vp = self.view.viewport()
        QApplication.sendEvent(vp, QHelpEvent(QEvent.Type.ToolTip, pos.toPoint(), vp.mapToGlobal(pos.toPoint())))
        self.assertIn("example.com", QToolTip.text())
        self.win.set_highlighter(True)
        self.assertEqual(self.hover(pos), Qt.CursorShape.IBeamCursor)
        self.click(4)
        self.assertEqual(self.asked_links, [])

    def test_drag_from_a_link_is_not_a_click(self):
        a, b = self.at(0), self.at(0, dx=60)
        send_mouse(self.view, QEvent.Type.MouseButtonPress, a)
        send_mouse(self.view, QEvent.Type.MouseMove, b)
        self.assertIsNotNone(self.view._drag)          # selecting text as usual
        send_mouse(self.view, QEvent.Type.MouseMove, a)
        send_mouse(self.view, QEvent.Type.MouseButtonRelease, a)
        self.assertEqual(self.view.page(), 0)


# only the setup is reused, not EditingTest's own tests
for _name in [n for n in dir(test_editing.EditingTest) if n.startswith("test_")]:
    setattr(LinkClickTest, _name, None)


if __name__ == "__main__":
    unittest.main()
