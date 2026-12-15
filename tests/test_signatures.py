"""Session 19: a warning before saving breaks an electronic signature. Signed with a test certificate made here."""
import io
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf

from core import pubsec
from core.document import PdfDocument
from tests import test_editing
from tests.test_editing import make_pdf
from tests.test_pubsec import PFX_PASSWORD, make_identity


def sign(src, dst, password=None, only_field=False):
    """dst = src with a signature field, signed by pyHanko unless only_field."""
    pubsec._pyhanko()               # imports it with its warnings filtered
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers
    with open(src, "rb") as f:
        w = IncrementalPdfFileWriter(io.BytesIO(f.read()))
    if password:
        w.encrypt(password)
    fields.append_signature_field(w, fields.SigFieldSpec("Sig1", box=(20, 20, 120, 60), on_page=0))
    out = io.BytesIO()
    if only_field:
        w.write(out)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            pfx = os.path.join(tmp, "a.pfx")
            with open(pfx, "wb") as f:
                f.write(make_identity("Signer")[1])
            signer = signers.SimpleSigner.load_pkcs12(pfx, passphrase=PFX_PASSWORD.encode())
        signers.sign_pdf(w, signers.PdfSignatureMetadata(field_name="Sig1"), signer=signer, output=out)
    with open(dst, "wb") as f:
        f.write(out.getvalue())


class SignatureTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.plain = os.path.join(tmp.name, "plain.pdf")
        self.path = os.path.join(tmp.name, "signed.pdf")
        make_pdf(self.plain, 2)

    def signed(self, path, password=None):
        doc = PdfDocument(path)
        self.addCleanup(doc.close)
        if password:
            self.assertTrue(doc.authenticate(password))
        return doc.signed()

    def test_plain_and_empty_field(self):
        self.assertFalse(self.signed(self.plain))
        sign(self.plain, self.path, only_field=True)
        self.assertFalse(self.signed(self.path))

    def test_signed_until_saved(self):
        sign(self.plain, self.path)
        doc = PdfDocument(self.path)
        self.addCleanup(doc.close)
        self.assertTrue(doc.signed())
        doc.rotate([0], 90)
        self.assertTrue(doc.signed())
        doc.save()
        self.assertFalse(doc.signed())
        self.assertFalse(self.signed(self.path))

    def test_later_incremental_update_keeps_it(self):
        sign(self.plain, self.path)
        d = pymupdf.open(self.path)
        d.set_metadata({"title": "x"})
        d.saveIncr()
        d.close()
        self.assertTrue(self.signed(self.path))

    def test_password_file(self):
        locked = os.path.join(os.path.dirname(self.path), "locked.pdf")
        reader, writer, _ = pubsec._pyhanko()       # pyHanko can't sign MuPDF's encrypted files
        with open(self.plain, "rb") as f, open(locked, "wb") as out:
            w = writer.copy_into_new_writer(reader.PdfFileReader(f))
            w.encrypt("pw", "pw")
            w.write(out)
        sign(locked, self.path, "pw")
        self.assertTrue(self.signed(self.path, "pw"))


class SignedSaveTest(unittest.TestCase):
    """The main window asks before it saves a signed file (EditingTest's window, without running its tests again)."""
    tearDown = test_editing.EditingTest.tearDown

    def setUp(self):
        test_editing.EditingTest.setUp(self)
        self.path = os.path.join(self.tmp.name, "signed.pdf")
        self.new = os.path.join(self.tmp.name, "new.pdf")
        sign(os.path.join(self.tmp.name, "doc.pdf"), self.path)
        with open(self.path, "rb") as f:
            self.original = f.read()
        self.questions, self.signed_answer = [], "cancel"
        self.win.confirm_signed = lambda v, replace: self.questions.append(replace) or self.signed_answer
        self.win.open_path(self.path)
        self.view = self.win.view
        self.doc = self.view.document()
        self.doc.rotate([0], 90)

    def unchanged(self):
        with open(self.path, "rb") as f:
            return f.read() == self.original

    def test_cancel_keeps_file_and_edits(self):
        self.assertFalse(self.win.save())
        self.assertEqual(self.questions, [True])
        self.assertTrue(self.unchanged() and self.doc.modified)
        self.answer = "save"                        # closing the tab: cancelled as well
        self.assertFalse(self.win.close_tab(self.win.tabs.indexOf(self.view)))
        self.assertTrue(self.doc.modified)

    def test_save_anyway_asks_once(self):
        self.signed_answer = "save"
        self.assertTrue(self.win.save())
        self.assertFalse(self.unchanged() or self.doc.modified)
        self.doc.rotate([1], 90)
        self.assertTrue(self.win.save())
        self.assertEqual(self.questions, [True])

    def test_new_file_keeps_the_original(self):
        self.signed_answer = "new"
        self.assertFalse(self.win.save())           # the file dialog was cancelled
        self.win.ask_save_path = lambda v: self.new
        self.assertTrue(self.win.save(password="pw"))
        self.assertEqual(self.questions, [True, True])
        self.assertTrue(self.unchanged())
        self.assertEqual(self.doc.path, self.new)
        self.assertTrue(self.doc.has_password)      # Save with Password carried on

    def test_save_as_another_file(self):
        self.signed_answer = "save"
        self.assertTrue(self.win.save_as(self.new))
        self.assertEqual(self.questions, [False])
        self.assertTrue(self.unchanged())

    def test_box(self):
        for replace, default, want in ((True, "new", {"new", "save", "cancel"}), (False, "save", {"save", "cancel"})):
            box, answers = self.win.signed_question(self.view, replace)
            self.assertEqual(set(answers.values()), want)
            self.assertEqual(answers[box.defaultButton()], default)
            self.assertEqual(answers[box.escapeButton()], "cancel")
            for button, answer in answers.items():
                button.click()
                self.assertEqual(answers[box.clickedButton()], answer)
            box.deleteLater()


if __name__ == "__main__":
    unittest.main()
