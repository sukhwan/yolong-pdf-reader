"""Session 6: merging (insert PDF), blank pages and page extraction -- core and window tests."""
import os
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QMimeData, QUrl

from core.document import DocumentError, PdfDocument
from core.page_ops import BLANK, InsertCmd, PageRef, RotateCmd, blank_page
from tests import test_editing
from tests.test_editing import make_pdf
from tests.test_tabs import pump


def make_named(path, names, password=None):
    d = pymupdf.open()
    for name in names:
        d.new_page(width=400, height=500).insert_text((72, 72), f"{name} marker")
    kw = ({"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": password,
           "owner_pw": password} if password else {})
    d.save(path, **kw)
    d.close()


def texts(doc):
    return [doc.page_text(i).split(" marker")[0].strip() for i in range(doc.page_count)]


class PageOpsInsertTest(unittest.TestCase):
    def test_insert_and_undo(self):
        refs = [PageRef(i) for i in range(3)]
        cmd = InsertCmd(1, [PageRef(0, 0, 1), blank_page(10, 20)])
        self.assertEqual(cmd.apply(refs), [1, 2])
        self.assertEqual([(r.src, r.source) for r in refs],
                         [(0, 0), (0, 1), (-1, BLANK), (1, 0), (2, 0)])
        self.assertTrue(refs[2].blank)
        self.assertEqual(cmd.undo(refs), [1])
        self.assertEqual(refs, [PageRef(i) for i in range(3)])
        with self.assertRaises(ValueError):
            InsertCmd(0, [])

    def test_rotate_keeps_source_and_size(self):
        refs = [PageRef(2, 0, 3), blank_page(10, 20)]
        RotateCmd([0, 1], 90).apply(refs)
        self.assertEqual(refs, [PageRef(2, 90, 3), PageRef(-1, 90, BLANK, (10.0, 20.0))])


class DocumentMergeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.main = os.path.join(self.tmp.name, "main.pdf")
        self.extra = os.path.join(self.tmp.name, "extra.pdf")
        make_pdf(self.main, 3)
        make_named(self.extra, ["x1", "x2"])
        self.doc = PdfDocument(self.main)
        self.copies = []

    def tearDown(self):
        self.doc.close()
        for c in self.copies:
            c.close()
        self.tmp.cleanup()

    def merged(self):
        self.doc.insert_documents([PdfDocument(self.extra)], 1)
        self.doc.insert_blank(4, (300, 200))
        self.doc.rotate([2], 90)
        return self.doc

    def test_pages_text_sizes_search_outline(self):
        d = self.merged()
        self.assertEqual(texts(d), ["page 1", "x1", "x2", "page 2", "", "page 3"])
        self.assertEqual(d.page_size(2), (500, 400))         # rotated inserted page
        self.assertEqual(d.page_size(4), (300, 200))
        self.assertEqual(d.search_page(4, "x"), [])
        self.assertEqual(len(d.search_page(1, "x1")), 1)
        self.assertEqual(d.outline(), [(1, "First", 0), (1, "Last", 5)])
        img = d.render(4, 0.5)
        self.assertEqual((img.width, img.height), (150, 100))
        self.assertEqual(set(img.samples), {255})
        other = d.reopen()                                    # render/search copies see inserted files
        self.copies.append(other)
        self.assertEqual(texts(other), texts(d))
        self.assertEqual(d.source_paths(), [self.main, self.extra])
        d.insert_documents([PdfDocument(self.extra)], 0)      # the same file is one source
        self.assertEqual(len(d.source_paths()), 2)
        d.undo()
        d.undo()
        d.undo()
        d.undo()
        self.assertEqual(texts(d), ["page 1", "page 2", "page 3"])

    def test_save_builds_real_pdf(self):
        d = self.merged()
        out = os.path.join(self.tmp.name, "out.pdf")
        d.save(out)
        self.assertEqual(d.source_paths(), [out])
        self.assertFalse(d.modified)
        r = pymupdf.open(out)
        self.assertEqual([p.get_text().split(" marker")[0].strip() for p in r],
                         ["page 1", "x1", "x2", "page 2", "", "page 3"])
        self.assertEqual(r[2].rotation, 90)
        self.assertEqual(tuple(r[4].rect)[2:], (300, 200))
        self.assertEqual([t[2] for t in r.get_toc()], [1, 6])
        r.close()

    def test_save_overwrite_with_merge(self):
        d = self.merged()
        d.save()
        self.assertEqual(texts(d), ["page 1", "x1", "x2", "page 2", "", "page 3"])
        self.assertEqual(pymupdf.open(self.extra).page_count, 2)   # inserted file untouched

    def test_encrypted_main_stays_encrypted(self):
        locked = os.path.join(self.tmp.name, "locked.pdf")
        make_named(locked, ["a"], password="pw")
        d = PdfDocument(locked)
        self.copies.append(d)
        self.assertTrue(d.authenticate("pw"))
        d.insert_documents([PdfDocument(self.extra)], 1)
        d.save()
        r = pymupdf.open(locked)
        self.assertTrue(r.needs_pass)
        self.assertTrue(r.authenticate("pw"))
        self.assertEqual(r.page_count, 3)
        r.close()

    def test_export_pages(self):
        d = self.merged()
        out = os.path.join(self.tmp.name, "part.pdf")
        d.export_pages([2, 0], out)
        r = pymupdf.open(out)
        self.assertEqual([p.get_text().split(" marker")[0].strip() for p in r],
                         ["page 1", "x2"])
        self.assertEqual([p.rotation for p in r], [0, 90])
        r.close()
        self.assertTrue(d.modified)                    # the document itself is unchanged
        self.assertEqual(d.page_count, 6)
        with self.assertRaises(DocumentError):
            d.export_pages([0], self.extra)            # an open source file


class WindowMergeTest(test_editing.EditingTest):
    """Reuses EditingTest's setup (6-page doc.pdf, dialogs replaced); its own tests are not re-run."""

    def setUp(self):
        super().setUp()
        self.extra = os.path.join(self.tmp.name, "extra.pdf")
        make_named(self.extra, ["x1", "x2"])
        self.win.ask_insert_paths = lambda: [self.extra]

    def test_links_between_pages_survive(self):
        """Links whose pages are copied by different insert_pdf calls (a blank page between them) are restored."""
        path, out = (os.path.join(self.tmp.name, n) for n in ("links.pdf", "links_out.pdf"))
        for rot in (0, 90, 180, 270):
            with self.subTest(rot=rot):
                d = pymupdf.open()
                for _ in range(4):
                    d.new_page(width=400, height=600)
                for to in (1, 3):
                    d[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(50, 60 * to, 120, 60 * to + 20),
                                      "page": to, "to": pymupdf.Point(30, 200)})
                d[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(50, 300, 120, 320), "page": 3})
                xref = d[0].get_links()[2]["xref"]             # this one by name
                d.xref_set_key(xref, "A", "null")
                d.xref_set_key(xref, "Dest", "(ch3)")
                d.xref_set_key(d.pdf_catalog(), "Names",
                               f"<</Dests<</Names[(ch3)[{d[3].xref} 0 R/XYZ 30 400 0]]>>>>")
                for page in d:
                    page.set_cropbox(pymupdf.Rect(20, 30, 380, 560))
                d[0].set_rotation(rot)
                d[3].set_rotation(rot)
                d.save(path)
                want = [(tuple(map(round, l["from"])), l["page"] + (l["page"] > 1)) for l in d[0].get_links()]
                target = tuple(map(round, d[0].get_links()[1]["to"]))
                d.close()
                doc = PdfDocument(path)
                doc.insert_blank(2, (400, 600))
                doc.save(out)
                doc.close()
                d = pymupdf.open(out)
                links = d[0].get_links()
                got = [(tuple(map(round, l["from"])), l["page"]) for l in links]
                tos = {tuple(map(round, l["to"])) for l in links if l["page"] == 4}
                d.close()
                self.assertEqual(sorted(got), sorted(want))
                self.assertEqual(tos, {target})                # the named link went to the same place

    def test_failed_export_leaves_no_temp_file(self):
        folder = os.path.join(self.tmp.name, "busy")
        os.mkdir(folder)
        target = os.path.join(folder, "t.pdf")
        make_pdf(target, 1)
        with open(target, "rb"):                               # open in another program
            with self.assertRaises(DocumentError):
                self.doc.export_pages([0], target)
        self.assertEqual(os.listdir(folder), ["t.pdf"])

    def test_insert_undo_redo_consistent(self):
        w = self.win
        self.assertTrue(w.insert_files(at=2))
        self.assert_consistent(8)
        self.assertEqual(self.texts()[:5], ["page 1", "page 2", "x1", "x2", "page 3"])
        self.assertEqual(w.thumbs.selected_pages(), [2, 3])
        self.assertEqual(w.tabs.tabText(0), "doc.pdf *")
        self.assertIsNotNone(self.wait_render(2))    # the worker's copy opened extra.pdf
        w.search_panel.open()
        w.search_panel.edit.setText("x2")
        w.search_panel.start_search()
        deadline = time.monotonic() + 5
        while not self.view.search_state.done and time.monotonic() < deadline:
            pump(0.02)
        self.assertEqual([m.page for m in self.view.search_state.matches], [3])
        self.assertEqual(self.doc.outline()[-1][2], 7)
        w.undo()
        self.assert_consistent(6)
        self.assertEqual(self.doc.outline()[-1][2], 5)
        w.redo()
        self.assert_consistent(8)

    def test_insert_default_position(self):
        w = self.win
        w.dock.hide()
        self.assertTrue(w.insert_files())             # no thumbnail selection -> at the end
        self.assertEqual(self.texts()[-2:], ["x1", "x2"])
        w.dock.show()
        w.side_tabs.setCurrentWidget(w.thumbs)
        w.thumbs.select_pages([0])
        w.a_insert_pdf.trigger()                      # after the selection
        self.assertEqual(self.texts()[:3], ["page 1", "x1", "x2"])
        self.assertFalse(w.insert_files([]))

    def test_insert_encrypted_asks_password(self):
        import ui.dialogs.password_dialog as pd
        locked = os.path.join(self.tmp.name, "locked.pdf")
        make_named(locked, ["secret"], password="pw")
        answers = iter(["bad", "pw"])
        orig = pd.ask_password
        pd.ask_password = lambda parent, name, retry: next(answers)
        try:
            self.assertTrue(self.win.insert_files([locked], 0))
        finally:
            pd.ask_password = orig
        self.assertEqual(self.texts()[0], "secret")
        self.assertIsNotNone(self.wait_render(0))

    def test_thumbnail_drop_inserts(self):
        w = self.win
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(self.extra), QUrl.fromLocalFile(self.path + ".txt")])
        self.assertEqual(w.thumbs.pdf_paths(md), [self.extra.replace("\\", "/")])
        w.thumbs.insertFiles.emit([self.extra], 1)    # same path as a drop
        pump(0.01)
        self.assertEqual(self.texts()[:3], ["page 1", "x1", "x2"])

    def test_blank_page_and_undo(self):
        w = self.win
        self.doc.rotate([1], 90)
        w.dock.hide()
        self.view.go_to(1, force=True)
        w.a_insert_blank.trigger()
        self.assert_consistent(7)
        self.assertEqual(self.doc.page_size(2), (842, 595))   # same size as the (rotated) page
        self.assertEqual(self.texts()[2], "")
        img = self.wait_render(2)
        self.assertGreater(img.width(), img.height())
        w.undo()
        self.assert_consistent(6)

    def test_save_merged_and_reopen(self):
        w = self.win
        w.insert_files(at=1)
        w.rotate_pages(90, [1])
        w.delete_pages([0])
        expect = self.texts()
        self.assertTrue(w.save())
        self.assert_consistent(7)
        self.assertIsNotNone(self.wait_render(0))
        w.close_document()
        self.assertEqual(self.asked, [])
        self.assertTrue(w.open_path(self.path))
        self.doc = w.view.document()
        self.assertEqual(self.texts(), expect)
        self.assertEqual(self.doc.page_size(0), (500, 400))

    def test_extract_pages(self):
        w = self.win
        out = os.path.join(self.tmp.name, "part.pdf")
        w.ask_extract_path = lambda v: out
        w.insert_files(at=0)
        w.rotate_pages(90, [1])
        w.side_tabs.setCurrentWidget(w.thumbs)
        w.dock.show()
        w.thumbs.select_pages([1, 3])
        w.a_extract.trigger()
        r = pymupdf.open(out)
        self.assertEqual([p.get_text().split(" marker")[0].strip() for p in r], ["x2", "page 2"])
        self.assertEqual([p.rotation for p in r], [90, 0])
        r.close()
        self.assertEqual(self.doc.page_count, 8)
        self.assertTrue(self.doc.modified)

    def test_file_inserted_in_another_tab_is_not_overwritten(self):
        """Session 12: saving/extracting onto a file that another tab uses as an inserted source failed with a
        bare 'WinError 5'; now a clear warning, and nothing is touched."""
        from PySide6.QtWidgets import QMessageBox
        warned = []
        orig = QMessageBox.warning
        QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a[2]))
        self.addCleanup(setattr, QMessageBox, "warning", orig)
        w = self.win
        self.assertTrue(w.insert_files(at=0))
        self.assertTrue(w.open_path(self.extra))
        extra_view = w.view
        w.rotate_pages(90, [0])
        self.assertFalse(w.save())
        self.assertEqual(len(warned), 1)
        self.assertIn("doc.pdf", warned[0])
        self.assertTrue(extra_view.document().modified)      # edit state kept
        w.tabs.setCurrentIndex(0)
        w.thumbs.select_pages([])
        w.ask_extract_path = lambda v: self.extra
        self.assertFalse(w.extract_pages(pages=[2]))
        self.assertEqual(len(warned), 2)
        self.assertEqual(pymupdf.open(self.extra).page_count, 2)
        self.assertTrue(w.save())                             # after saving doc.pdf, extra.pdf is free
        w.tabs.setCurrentWidget(extra_view)
        self.assertTrue(w.save())
        self.assertEqual(len(warned), 2)


# Do not run EditingTest's tests a second time through the subclass.
for _name in [n for n in dir(test_editing.EditingTest) if n.startswith("test_")]:
    setattr(WindowMergeTest, _name, None)


if __name__ == "__main__":
    unittest.main()
