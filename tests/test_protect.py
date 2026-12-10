"""Save with Password: encrypt with a new password (AES-256), remove a file's password, or keep it (plain Save)."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtWidgets import QApplication

from app.main_window import MainWindow
from app.settings import Settings
from core.document import PdfDocument
from core.i18n import set_language, tr
from tests.test_editing import make_pdf
from ui.dialogs.protect_dialog import ProtectDialog

app = QApplication.instance() or QApplication([])


def needs_pass(path) -> bool:
    with pymupdf.open(path) as d:
        return bool(d.needs_pass)


class ProtectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.plain = os.path.join(self.tmp.name, "plain.pdf")
        make_pdf(self.plain, 3)
        self.locked = os.path.join(self.tmp.name, "locked.pdf")
        with pymupdf.open(self.plain) as d:
            d.save(self.locked, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="old", owner_pw="old")

    def tearDown(self):
        self.tmp.cleanup()

    def out(self, name="out.pdf"):
        return os.path.join(self.tmp.name, name)

    def test_encrypt_plain_file(self):
        doc = PdfDocument(self.plain)
        try:
            self.assertFalse(doc.has_password)
            doc.save(self.out(), "new pw")
            self.assertTrue(doc.has_password)                # the tab keeps working with the new password
            copy = doc.reopen()                              # render/search threads reopen with it too
            self.assertEqual(copy.page_count, 3)
            copy.close()
        finally:
            doc.close()
        self.assertTrue(needs_pass(self.out()))
        with pymupdf.open(self.out()) as d:
            self.assertFalse(d.authenticate("wrong"))
            self.assertTrue(d.authenticate("new pw"))
            self.assertIn("AES", d.metadata["encryption"])
        self.assertFalse(needs_pass(self.plain))             # the original is untouched

    def test_remove_and_replace_password(self):
        doc = PdfDocument(self.locked)
        try:
            self.assertTrue(doc.authenticate("old"))
            self.assertTrue(doc.has_password)
            doc.save(self.out("open.pdf"), "")
            self.assertFalse(doc.has_password)
        finally:
            doc.close()
        self.assertFalse(needs_pass(self.out("open.pdf")))
        doc = PdfDocument(self.locked)
        try:
            doc.authenticate("old")
            doc.insert_blank(1, (595, 842))                  # merged/blank pages: the _build() path
            doc.save(self.out("other.pdf"), "other")
        finally:
            doc.close()
        with pymupdf.open(self.out("other.pdf")) as d:
            self.assertFalse(d.authenticate("old"))
            self.assertTrue(d.authenticate("other"))
            self.assertEqual(d.page_count, 4)

    def test_plain_save_keeps_protection(self):
        doc = PdfDocument(self.locked)
        try:
            doc.authenticate("old")
            doc.save(self.out())
        finally:
            doc.close()
        with pymupdf.open(self.out()) as d:
            self.assertTrue(d.needs_pass)
            self.assertTrue(d.authenticate("old"))

    def test_window_flow(self):
        win = MainWindow(Settings(os.path.join(self.tmp.name, "s.ini")))
        win.show()
        try:
            self.assertTrue(win.open_path(self.plain))
            win.ask_doc_password = lambda view: None         # cancelled: nothing is saved
            win.ask_save_path = lambda view: self.out()
            self.assertFalse(win.save_with_password())
            self.assertFalse(os.path.exists(self.out()))
            win.ask_doc_password = lambda view: "secret"
            self.assertTrue(win.save_with_password())
            self.assertTrue(needs_pass(self.out()))
            self.assertTrue(win.doc.has_password)
            self.assertEqual(os.path.normcase(win.doc.path), os.path.normcase(self.out()))
            self.assertTrue(win.save_with_password(password="", path=self.out("again.pdf")))
            self.assertFalse(needs_pass(self.out("again.pdf")))
        finally:
            win.close()

    def test_dialog_checks(self):
        set_language("en")
        dlg = ProtectDialog(None, has_password=False)
        self.assertFalse(dlg.remove.isVisibleTo(dlg))       # nothing to remove on an unprotected file
        self.assertEqual(dlg.problem(), tr("prot.empty"))
        dlg.pw.setText("abc")
        dlg.pw2.setText("abd")
        self.assertEqual(dlg.problem(), tr("prot.mismatch"))
        dlg.accept()
        self.assertTrue(dlg.error.isVisibleTo(dlg))
        self.assertEqual(dlg.result(), 0)                    # not accepted
        dlg.pw2.setText("abc")
        self.assertEqual(dlg.problem(), "")
        self.assertEqual(dlg.password(), "abc")
        dlg = ProtectDialog(None, has_password=True)
        self.assertTrue(dlg.remove.isVisibleTo(dlg))
        dlg.remove.setChecked(True)
        self.assertFalse(dlg.pw.isEnabled())
        self.assertEqual(dlg.problem(), "")
        self.assertEqual(dlg.password(), "")


if __name__ == "__main__":
    unittest.main()
