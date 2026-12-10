"""Session 8.5: deleting and recoloring annotations that are already in the file."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf

from core.annotations import COLORS
from core.document import PdfDocument
from tests import test_editing
from tests.test_editing import make_pdf
from tests.test_tabs import pump

GREEN = COLORS["green"]


def add_file_annots(path, page):
    """A highlight on 'marker' and a text (sticky note) annotation, saved into the file."""
    d = pymupdf.open(path)
    p = d[page]
    p.add_highlight_annot(p.search_for("marker")[0])
    p.add_text_annot((300, 300), "note")
    d.saveIncr()
    d.close()


def kinds(path, page):
    d = pymupdf.open(path)
    try:
        return [(a.type[1], tuple(round(c, 2) for c in a.colors["stroke"] or ())) for a in d[page].annots()]
    finally:
        d.close()


def centre(rect):
    return (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2


class DocumentFileAnnotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "doc.pdf")
        make_pdf(self.path, 3)
        add_file_annots(self.path, 1)
        self.doc = PdfDocument(self.path)

    def tearDown(self):
        self.doc.close()
        self.tmp.cleanup()

    def marker(self, index):
        return centre(self.doc.search_page(index, "marker")[0])

    def test_list_hit_delete_recolor_undo(self):
        found = self.doc.file_annots(1)
        self.assertEqual([(f.kind, f.recolorable) for f in found], [("Highlight", True), ("Text", False)])
        self.assertEqual(self.doc.file_annots(0), [])
        self.doc.rotate([1], 90)                       # hit testing uses display points
        fa = self.doc.file_annot_at(1, self.marker(1))
        self.assertEqual(fa.idx, 0)
        self.assertIsNone(self.doc.file_annot_at(1, (5, 5)))
        before = self.doc.render(1, 1.0).samples
        self.doc.edit_file_annot(1, 0)
        self.assertIsNone(self.doc.file_annot_at(1, self.marker(1)))
        self.assertNotEqual(self.doc.render(1, 1.0).samples, before)
        self.assertEqual(len(list(self.doc._docs[0][1].annots())), 2)    # source untouched
        self.doc.undo()
        self.assertEqual(self.doc.render(1, 1.0).samples, before)
        self.doc.edit_file_annot(1, 0, GREEN)
        self.assertEqual(self.doc.file_annot_at(1, self.marker(1)).color, GREEN)
        self.doc.edit_file_annot(1, 0)                 # replaces the recolor edit
        with self.assertRaises(ValueError):
            self.doc.edit_file_annot(1, 0)             # already deleted
        self.assertEqual(len(self.doc.pages[1].annots), 1)
        copy = self.doc.reopen()
        try:
            self.assertEqual(copy.render(1, 1.0).samples, self.doc.render(1, 1.0).samples)
        finally:
            copy.close()

    def test_save_select_path(self):
        self.doc.edit_file_annot(1, 0, GREEN)
        self.doc.edit_file_annot(1, 1)                 # delete the sticky note
        self.doc.add_highlight(1, *[self.marker(1)] * 2, COLORS["pink"])   # a new one on top
        self.doc.rotate([1], 180)
        self.doc.move([1], 0)
        self.doc.save()
        self.assertEqual(kinds(self.path, 0),
                         [("Highlight", tuple(round(c, 2) for c in GREEN)),
                          ("Highlight", tuple(round(c, 2) for c in COLORS["pink"]))])
        self.assertEqual(self.doc.pages[0].annots, ())
        self.assertEqual(len(self.doc.file_annots(0)), 2)   # cache refreshed after saving

    def test_save_build_path_and_export(self):
        self.doc.edit_file_annot(1, 0)
        self.doc.insert_blank(0, (100, 100))
        out = os.path.join(self.tmp.name, "part.pdf")
        self.doc.export_pages([2], out)
        self.assertEqual([k for k, _ in kinds(out, 0)], ["Text"])
        self.doc.save()
        self.assertEqual([k for k, _ in kinds(self.path, 2)], ["Text"])


class WindowFileAnnotTest(test_editing.EditingTest):
    """Reuses EditingTest's setup (6-page doc.pdf, dialogs replaced); its own tests are not re-run."""

    def test_delete_file_highlight(self):
        other = os.path.join(self.tmp.name, "annots.pdf")
        make_pdf(other, 4)
        add_file_annots(other, 2)
        self.assertTrue(self.win.open_path(other))
        doc = self.win.doc
        self.assertTrue(self.win.edit_file_annot(2, 0))
        self.assertTrue(self.win.tabs.tabText(self.win.tabs.currentIndex()).endswith("*"))
        self.assertTrue(self.win.undo())
        self.assertEqual(doc.pages[2].annots, ())
        self.assertTrue(self.win.redo())
        pump(0.3)
        self.assertTrue(self.win.save())
        self.assertEqual([k for k, _ in kinds(other, 2)], ["Text"])


for _name in [n for n in dir(test_editing.EditingTest) if n.startswith("test_")]:
    setattr(WindowFileAnnotTest, _name, None)


if __name__ == "__main__":
    unittest.main()
