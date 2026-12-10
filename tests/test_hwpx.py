"""Hangul documents: .hwpx opens through an in-memory PDF copy (MuPDF lays out its text), is saved only as a new
PDF and converts like a PDF; a damaged or pre-5.0 .hwp is refused with a clear message (see test_hwp)."""
import os
import unittest
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QFileDialog

from core import export
from core.document import DocumentError, PdfDocument
from core.i18n import set_language, tr
from tests import test_editing

SECTION = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
           'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">'
           '<hp:p><hp:run><hp:t>hwpx marker</hp:t></hp:run></hp:p>'
           '<hp:p><hp:run><hp:t>한글 문장</hp:t></hp:run></hp:p></hs:sec>')
PACKAGE = ('<?xml version="1.0" encoding="UTF-8"?><opf:package xmlns:opf="http://www.idpf.org/2007/opf/">'
           '<opf:manifest><opf:item id="section0" href="Contents/section0.xml" media-type="application/xml"/>'
           '</opf:manifest><opf:spine><opf:itemref idref="section0"/></opf:spine></opf:package>')
CONTAINER = ('<?xml version="1.0" encoding="UTF-8"?>'
             '<ocf:container xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container"><ocf:rootfiles>'
             '<ocf:rootfile full-path="Contents/content.hpf" media-type="application/hwpml-package+xml"/>'
             '</ocf:rootfiles></ocf:container>')


def make_hwpx(path):
    """The smallest HWPX MuPDF 1.28 opens: mimetype, container, package and one section."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("Contents/content.hpf", PACKAGE)
        z.writestr("Contents/section0.xml", SECTION)


class HwpxTest(test_editing.EditingTest):
    def setUp(self):
        super().setUp()
        self.hwpx = os.path.join(self.tmp.name, "note.hwpx")
        make_hwpx(self.hwpx)
        with open(self.hwpx, "rb") as f:
            self.original = f.read()

    def test_document_is_an_a4_pdf_copy(self):
        doc = PdfDocument(self.hwpx)
        try:
            self.assertTrue(doc.converted)
            self.assertEqual(doc.page_size(0), (595, 842))   # laid out on A4, not MuPDF's 400 x 600
            self.assertIn("hwpx marker", doc.page_text(0))
            self.assertIn("한글", doc.page_text(0))
            copy = doc.reopen()                              # render/search threads get the same pages
            self.assertIn("hwpx marker", copy.page_text(0))
            copy.close()
        finally:
            doc.close()
        self.assertFalse(PdfDocument(self.path).converted)

    def test_hwp_is_refused(self):
        hwp = os.path.join(self.tmp.name, "old.hwp")
        with open(hwp, "wb") as f:
            f.write(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(504))   # compound file header
        with self.assertRaises(DocumentError) as cm:
            PdfDocument(hwp)
        self.assertEqual(str(cm.exception), tr("err.hwp_unsupported"))

    def test_save_goes_to_a_new_pdf(self):
        w = self.win
        self.assertTrue(w.open_path(self.hwpx))
        asked = []
        w.ask_save_path = lambda v: asked.append(v) or None
        self.assertFalse(w.save())                 # Ctrl+S asks for a new name instead of writing over the hwpx
        self.assertEqual(len(asked), 1)
        calls = []
        real = QFileDialog.getSaveFileName
        QFileDialog.getSaveFileName = staticmethod(lambda *a: calls.append(a) or ("", ""))
        self.addCleanup(setattr, QFileDialog, "getSaveFileName", real)
        type(w).ask_save_path(w, w.view)
        self.assertEqual(os.path.basename(calls[0][2]), "note.pdf")   # default name: .pdf, not .hwpx
        w.rotate_pages(90, [0])
        out = os.path.join(self.tmp.name, "note.pdf")
        self.assertTrue(w.save(path=out))
        self.assertEqual(w.doc.path, out)
        self.assertFalse(w.doc.converted)
        self.assertIn("hwpx marker", w.doc.page_text(0))
        with open(self.hwpx, "rb") as f:
            self.assertEqual(f.read(), self.original)

    def test_convert_to_docx_and_xlsx(self):
        w = self.win
        self.assertTrue(w.open_path(self.hwpx))
        export.USE_PDF2DOCX = False
        self.addCleanup(setattr, export, "USE_PDF2DOCX", True)
        for name in ("note.docx", "note.xlsx"):
            target = os.path.join(self.tmp.name, name)
            self.assertTrue(w.convert_document(name[-4:], target))
            with zipfile.ZipFile(target) as z:
                text = "".join(z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".xml"))
            self.assertIn("hwpx marker", text)

    def test_open_filter_lists_hangul_files(self):
        set_language("en")
        self.assertIn("*.hwpx", tr("filter.open").split(";;")[0])


for _name in [n for n in dir(test_editing.EditingTest) if n.startswith("test_")]:
    setattr(HwpxTest, _name, None)


if __name__ == "__main__":
    unittest.main()
