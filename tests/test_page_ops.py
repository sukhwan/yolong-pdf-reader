"""core.page_ops (independent of Qt and PyMuPDF) + PdfDocument editing and saving tests."""
import os
import tempfile
import unittest

import pymupdf

from core.document import PdfDocument
from core.page_ops import DeleteCmd, History, MoveCmd, PageRef, RotateCmd, identity


def srcs(refs):
    return [r.src for r in refs]


class CommandTest(unittest.TestCase):
    def run_cmd(self, cmd, n=6):
        refs = list(identity(n))
        sel = cmd.apply(refs)
        after = list(refs)
        back = cmd.undo(refs)
        self.assertEqual(refs, list(identity(n)))   # undo restores exactly
        return after, sel, back

    def test_rotate(self):
        after, sel, back = self.run_cmd(RotateCmd([1, 3], -90))
        self.assertEqual(after[1], PageRef(1, 270))
        self.assertEqual(after[3], PageRef(3, 270))
        self.assertEqual(after[0], PageRef(0, 0))
        self.assertEqual(sel, [1, 3])
        with self.assertRaises(ValueError):
            RotateCmd([0], 45)

    def test_delete(self):
        after, sel, back = self.run_cmd(DeleteCmd([5, 0, 2]))
        self.assertEqual(srcs(after), [1, 3, 4])
        self.assertEqual(sel, [0])
        self.assertEqual(back, [0, 2, 5])
        after, sel, _ = self.run_cmd(DeleteCmd([4, 5]))
        self.assertEqual(sel, [3])          # deleting the end selects the new last page
        refs = list(identity(3))
        with self.assertRaises(ValueError):
            DeleteCmd([0, 1, 2]).apply(refs)
        self.assertEqual(refs, list(identity(3)))   # unchanged on failure

    def test_move(self):
        after, sel, _ = self.run_cmd(MoveCmd([4], 1))
        self.assertEqual(srcs(after), [0, 4, 1, 2, 3, 5])
        self.assertEqual(sel, [1])
        after, sel, _ = self.run_cmd(MoveCmd([0, 2], 6))      # to the end, order kept
        self.assertEqual(srcs(after), [1, 3, 4, 5, 0, 2])
        self.assertEqual(sel, [4, 5])
        after, sel, _ = self.run_cmd(MoveCmd([1, 4], 3))      # gather scattered pages
        self.assertEqual(srcs(after), [0, 2, 1, 4, 3, 5])
        self.assertEqual(sel, [2, 3])
        self.assertTrue(MoveCmd([2, 3], 2).is_noop)
        self.assertTrue(MoveCmd([2, 3], 4).is_noop)
        self.assertFalse(MoveCmd([2, 4], 3).is_noop)


class HistoryTest(unittest.TestCase):
    def test_modified_tracks_clean_point(self):
        h = History()
        self.assertFalse(h.modified)
        h.push(RotateCmd([0], 90))
        self.assertTrue(h.modified)
        h.take_undo()
        self.assertFalse(h.modified)
        self.assertTrue(h.can_redo)
        h.take_redo()
        h.clear()                          # save
        self.assertFalse(h.modified)
        h.push(RotateCmd([0], 90))
        h.take_undo()
        h.take_undo()                      # cannot go back past the save (history cleared)
        self.assertFalse(h.modified)

    def test_new_edit_after_undo_past_save(self):
        h = History()
        h.push(RotateCmd([0], 90))
        h.clear()
        h.push(RotateCmd([0], 90))
        h.take_undo()
        h.push(DeleteCmd([0]))
        self.assertFalse(h.can_redo)
        self.assertTrue(h.modified)

    def test_limit(self):
        h = History(limit=3)
        for _ in range(5):
            h.push(RotateCmd([0], 90))
        n = 0
        while h.take_undo():
            n += 1
        self.assertEqual(n, 3)
        self.assertTrue(h.modified)        # the saved point was cut off -> stays modified


class DocumentEditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "e.pdf")
        d = pymupdf.open()
        for i in range(5):
            d.new_page(width=200, height=300).insert_text((20, 40), f"page{i + 1}")
        d.set_toc([[1, "One", 1], [1, "Three", 3], [1, "Five", 5]])
        d.save(self.path)
        d.close()
        self.doc = PdfDocument(self.path)

    def tearDown(self):
        self.doc.close()
        self.tmp.cleanup()

    def texts(self, doc):
        return [doc.page_text(i).strip() for i in range(doc.page_count)]

    def test_edits_visible_before_save_and_in_reopen(self):
        d = self.doc
        d.rotate([0], 90)
        d.delete([1])
        d.move([3], 0)                     # [p5, p1, p3, p4]
        self.assertEqual(self.texts(d), ["page5", "page1", "page3", "page4"])
        self.assertEqual(d.page_size(1), (300, 200))
        self.assertEqual(d.outline(), [(1, "One", 1), (1, "Three", 2), (1, "Five", 0)])
        r = d.render(1, 1.0)
        self.assertEqual((r.width, r.height), (300, 200))
        other = d.reopen()                 # copies used by the render worker and search also see the edits
        self.assertEqual(self.texts(other), self.texts(d))
        self.assertEqual(other.page_size(1), (300, 200))
        other.close()
        self.assertTrue(d.modified)
        while d.undo() is not None:
            pass
        self.assertFalse(d.modified)
        self.assertEqual(self.texts(d), [f"page{i}" for i in range(1, 6)])

    def test_search_rect_follows_rotation(self):
        d = self.doc
        (x0, y0, x1, y1), = d.search_page(0, "page1")
        d.rotate([0], 90)
        (a0, b0, a1, b1), = d.search_page(0, "page1")
        # 90° clockwise: (x, y) -> (H - y, x), H = 300
        self.assertAlmostEqual(a0, 300 - y1, places=3)
        self.assertAlmostEqual(b0, x0, places=3)
        self.assertAlmostEqual(a1 - a0, y1 - y0, places=3)

    def test_save_overwrite_and_save_as(self):
        d = self.doc
        d.rotate([2], 180)
        d.delete([0])
        d.save()                           # overwrite the same file while it is open
        self.assertFalse(d.modified)
        self.assertFalse(d.history.can_undo)
        self.assertEqual(d.pages, identity(4))
        re = pymupdf.open(self.path)
        self.assertEqual(re.page_count, 4)
        self.assertEqual(re[1].rotation, 180)
        self.assertEqual(re[0].get_text().strip(), "page2")
        self.assertEqual([t for _, t, _ in re.get_toc()], ["Three", "Five"])
        re.close()
        d.move([3], 0)
        new = os.path.join(self.tmp.name, "copy.pdf")
        d.save(new)
        self.assertEqual(d.path, new)
        self.assertEqual(self.texts(PdfDocument(new)), ["page5", "page2", "page3", "page4"])
        self.assertEqual(pymupdf.open(self.path).page_count, 4)   # the original file is untouched
        self.assertEqual([f for f in os.listdir(self.tmp.name) if f.endswith(".tmp")], [])

    def test_save_keeps_encryption(self):
        path = os.path.join(self.tmp.name, "lock.pdf")
        d = pymupdf.open(self.path)
        d.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="own")
        d.close()
        doc = PdfDocument(path)
        self.assertTrue(doc.needs_password)
        self.assertTrue(doc.authenticate("pw"))
        doc.delete([0, 1])
        doc.save()
        self.assertEqual(doc.page_count, 3)
        doc.close()
        re = pymupdf.open(path)
        self.assertTrue(re.needs_pass)
        self.assertTrue(re.authenticate("pw"))
        self.assertEqual(re.page_count, 3)
        re.close()


if __name__ == "__main__":
    unittest.main()
