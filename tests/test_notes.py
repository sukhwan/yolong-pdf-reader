"""Session 8: text notes -- core geometry, commands, render, saving/export (Korean, rotated pages) and window tests."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QEvent

from core import annotations
from core.annotations import TEXT_COLORS, TextNote
from core.document import PdfDocument
from core.i18n import set_language
from tests import test_editing
from tests.test_annotations import send_mouse, to_widget
from tests.test_editing import make_pdf
from tests.test_tabs import pump

RED = TEXT_COLORS["red"]
KO = "안녕 한글"


def saved_words(path, page):
    """(text, bbox in display points) of every word on a saved page."""
    d = pymupdf.open(path)
    try:
        p = d[page]
        m = p.rotation_matrix
        return [(w[4], tuple(pymupdf.Rect(w[:4]) * m)) for w in p.get_text("words")]
    finally:
        d.close()


class NoteGeometryTest(unittest.TestCase):
    def test_rect_follows_rotation(self):
        n = TextNote((100, 100), "가나\n다", 10)
        x0, y0, x1, y1 = n.rect()
        self.assertEqual((x0, ), (100,))
        self.assertLess(y0, 100)
        self.assertGreater(y1, 113)                  # two lines
        r = TextNote((100, 100), "가나\n다", 10, rotate=90).rect()
        self.assertAlmostEqual(r[2] - r[0], y1 - y0, places=3)   # width and height swap
        self.assertAlmostEqual(r[3], 100, places=3)  # text runs "up" in source space
        self.assertTrue(n.contains(105, 98))
        self.assertFalse(n.contains(300, 300))


class DocumentNoteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "doc.pdf")
        make_pdf(self.path, 3)
        self.doc = PdfDocument(self.path)

    def tearDown(self):
        self.doc.close()
        self.tmp.cleanup()

    def check_saved(self, path, page, at, text=KO):
        """The note's words are in the saved file, top-left near at (display points)."""
        words = [w for w in saved_words(path, page) if w[0] in text.split()]
        self.assertEqual(" ".join(w for w, _ in words), text)
        x0 = min(b[0] for _, b in words)
        y0 = min(b[1] for _, b in words)
        self.assertAlmostEqual(x0, at[0], delta=2.0)
        self.assertAlmostEqual(y0, at[1], delta=4.0)

    def test_add_move_edit_delete_undo_render(self):
        before = self.doc.render(1, 1.0).samples
        self.assertIsNone(self.doc.add_note(1, (100, 200), "  \n", 14, RED))
        self.assertEqual(self.doc.add_note(1, (100, 200), KO, 14, RED), [1])
        self.assertTrue(self.doc.modified)
        drawn = self.doc.render(1, 1.0).samples
        self.assertNotEqual(drawn, before)
        self.assertEqual(self.doc._docs[0][1].get_text().count("안녕"), 0)   # source untouched
        r = self.doc.note_rect(1, 0)
        self.assertAlmostEqual(r[0], 100, delta=0.5)
        self.assertAlmostEqual(r[1], 200, delta=0.5)
        self.assertEqual(self.doc.annot_at(1, (r[0] + 3, r[1] + 5)), 0)
        self.doc.move_note(1, 0, 50, -20)
        self.assertAlmostEqual(self.doc.note_rect(1, 0)[0], 150, delta=0.5)
        self.doc.edit_note(1, 0, "고침", 20)
        self.assertEqual(self.doc.pages[1].annots[0].text, "고침")
        self.doc.delete_annot(1, 0)
        self.assertEqual(self.doc.pages[1].annots, ())
        self.doc.undo()
        self.doc.undo()
        self.doc.undo()
        self.assertEqual(self.doc.pages[1].annots[0].text, KO)
        self.assertEqual(self.doc.render(1, 1.0).samples, drawn)
        self.doc.undo()
        self.assertFalse(self.doc.modified)
        self.assertEqual(self.doc.render(1, 1.0).samples, before)

    def test_reopen_copy_draws_note(self):
        self.doc.add_note(0, (50, 300), KO, 14, RED)
        copy = self.doc.reopen()
        try:
            self.assertEqual(copy.render(0, 1.0).samples, self.doc.render(0, 1.0).samples)
        finally:
            copy.close()

    def test_save_select_path_rotated(self):
        self.doc.rotate([1], 90)
        self.doc.add_note(1, (100, 150), KO, 14, RED)      # written on the rotated page
        self.doc.add_note(2, (60, 400), KO, 12, RED)
        self.doc.rotate([2], 270)                          # note first, rotate afterwards
        size_before = os.path.getsize(self.path)
        self.doc.save()
        self.check_saved(self.path, 1, (100, 150))
        d = pymupdf.open(self.path)
        self.assertEqual(d[2].rotation, 270)
        self.assertLess(os.path.getsize(self.path) - size_before, 200_000)   # font subset, not 2 MB
        d.close()
        # page 2 was turned 270 after writing: the note turned with it
        words = [w for w in saved_words(self.path, 2) if w[0] == "안녕"]
        (_, (x0, y0, x1, y1)), = words
        self.assertGreater(y1 - y0, x1 - x0)               # now vertical
        self.assertEqual(self.doc.pages[1].annots, ())     # now part of the file

    def test_save_build_path_blank_and_export(self):
        self.doc.rotate([0], 180)
        self.doc.add_note(0, (200, 300), KO, 14, RED)
        self.doc.insert_blank(1, (300, 200))
        self.doc.rotate([1], 90)
        self.doc.add_note(1, (20, 30), KO, 10, RED)
        out = os.path.join(self.tmp.name, "part.pdf")
        self.doc.export_pages([0, 1], out)
        self.check_saved(out, 0, (200, 300))
        self.check_saved(out, 1, (20, 30))
        self.doc.save()
        self.check_saved(self.path, 0, (200, 300))
        self.check_saved(self.path, 1, (20, 30))

    def test_fallback_font_for_other_scripts(self):
        """Accented Latin, Cyrillic and Mongolian letters come from Noto Sans (session 12.7), on rotated pages too."""
        text = "Größe café 한글\nПривет өү ñ"
        self.assertEqual(annotations.missing_chars(text), "")
        self.assertEqual(annotations.missing_chars("日本 あ日"), "日本あ")
        self.assertEqual([n for n, _, _ in annotations.runs("aä한")],
                         [annotations.FONT_NAME, annotations.FALLBACK_NAME, annotations.FONT_NAME])
        self.doc.add_note(0, (50, 100), text, 14, RED)
        self.doc.rotate([1], 90)
        self.doc.add_note(1, (50, 100), text, 14, RED)
        self.doc.save()
        d = pymupdf.open(self.path)
        try:
            for i in range(2):
                self.assertIn(text, d[i].get_text())
            fonts = " ".join(f[3] for f in d[0].get_fonts(full=True))
            self.assertIn("Noto", fonts)
        finally:
            d.close()
        # the note's box covers both fonts' widths: the longest line ends after the last fallback character
        n = TextNote((0, 20), "ПППП", 10)
        self.assertAlmostEqual(n.rect()[2], annotations.line_length("ПППП", 10), places=3)


class WindowNoteTest(test_editing.EditingTest):
    """Reuses EditingTest's setup (6-page doc.pdf, dialogs replaced); its own tests are not re-run."""

    def setUp(self):
        super().setUp()
        set_language("en")
        self.replies = []
        self.win.ask_note_text = lambda text="", size=14: self.replies.pop(0) if self.replies else None

    def click(self, page, a, b=None):
        send_mouse(self.view, QEvent.Type.MouseButtonPress, to_widget(self.view, page, a))
        if b is not None:
            send_mouse(self.view, QEvent.Type.MouseMove, to_widget(self.view, page, b))
        send_mouse(self.view, QEvent.Type.MouseButtonRelease, to_widget(self.view, page, b or a))

    def test_click_add_move_edit_delete_save(self):
        w = self.win
        w.set_text_color("red")                       # also turns the text tool on
        self.assertTrue(w.a_text.isChecked())
        self.assertEqual(self.view.tool(), "text")
        w.set_highlighter(True)                       # tools are exclusive
        self.assertFalse(w.a_text.isChecked())
        w.set_text_tool(True)
        self.assertFalse(w.a_highlight.isChecked())
        self.replies.append((KO, 16))
        self.click(0, (100, 300))
        (note,) = self.doc.pages[0].annots
        self.assertEqual((note.text, note.size, note.color), (KO, 16, RED))
        self.assertEqual(self.settings.text_size(), 16)
        self.assertTrue(w.tabs.tabText(0).endswith("*"))
        r = self.doc.note_rect(0, 0)
        self.click(0, (r[0] + 3, r[1] + 5), (r[0] + 43, r[1] + 25))     # drag moves it
        self.assertAlmostEqual(self.doc.note_rect(0, 0)[0], r[0] + 40, delta=1)
        r = self.doc.note_rect(0, 0)
        self.replies.append(("둘째", 16))
        self.click(0, (r[0] + 3, r[1] + 5))           # click on a note edits it
        self.assertEqual(self.doc.pages[0].annots[0].text, "둘째")
        self.assertTrue(w.undo())
        self.assertTrue(w.undo())
        self.assertAlmostEqual(self.doc.note_rect(0, 0)[0], 100, delta=1)
        self.assertTrue(w.delete_note(0, 0))
        self.assertEqual(self.doc.pages[0].annots, ())
        self.assertTrue(w.undo())
        self.click(0, (300, 600))                     # cancelled dialog adds nothing
        self.assertEqual(len(self.doc.pages[0].annots), 1)
        pump(0.3)
        self.assertTrue(w.save())
        self.assertIn("안녕", " ".join(t for t, _ in saved_words(self.path, 0)))

    def test_missing_glyph_warning(self):
        w = self.win
        shown = []
        w.notify = shown.append
        w.set_text_tool(True)
        self.replies.append(("Привет", 14))
        self.click(0, (100, 300))
        self.assertEqual(shown, [])                   # covered by the fallback font
        self.replies.append(("漢字 abc", 14))
        self.click(0, (100, 500))
        self.assertEqual(len(self.doc.pages[0].annots), 2)   # still added
        self.assertEqual(len(shown), 1)
        self.assertIn("漢 字", shown[0])


for _name in [n for n in dir(test_editing.EditingTest) if n.startswith("test_")]:
    setattr(WindowNoteTest, _name, None)


if __name__ == "__main__":
    unittest.main()
