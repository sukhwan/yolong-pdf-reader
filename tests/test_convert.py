"""Conversion tests (session 10): images, docx, xlsx and pptx from the edited document; dialogs replaced.
Session 10.5: docx via pdf2docx (skipped when it is not installed)."""
import os
import unittest
import zipfile
from xml.etree import ElementTree

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf

from core import export
from core.document import DocumentError, PdfDocument
from core.export.images import image_paths
from core.export import word
from core.export.ooxml import col_name
from tests import test_editing


def parts(path):
    """All XML parts of an OOXML package, parsed (fails if one is not well-formed)."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        self_check = names[0] == "[Content_Types].xml"
        xml = {n: ElementTree.fromstring(z.read(n)) for n in names if n.endswith((".xml", ".rels"))}
    return names, xml, self_check


def all_text(root):
    return [t.text or "" for t in root.iter() if t.tag.endswith("}t")]


def make_table_pdf(path):
    d = pymupdf.open()
    page = d.new_page()
    rows = [["Name", "Qty"], ["apple", "3"], ["pear", "12.5"]]
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            rect = pymupdf.Rect(72 + c * 120, 100 + r * 30, 192 + c * 120, 130 + r * 30)
            page.draw_rect(rect, color=(0, 0, 0), width=1)
            page.insert_text((rect.x0 + 5, rect.y1 - 10), text)
    d.save(path)
    d.close()


class ConvertTest(test_editing.EditingTest):
    def setUp(self):
        super().setUp()
        self.target = None
        self.win.ask_convert_path = lambda view, fmt: self.target
        export.USE_PDF2DOCX = False  # these tests check the text-only docx writer; Pdf2DocxTest covers pdf2docx
        self.addCleanup(setattr, export, "USE_PDF2DOCX", True)

    def out(self, name):
        self.target = os.path.join(self.tmp.name, name)
        return self.target

    def test_images_with_edits(self):
        self.win.delete_pages([5])
        self.win.rotate_pages(90, [0])
        self.out("img.png")
        self.assertTrue(self.win.convert_document("image"))
        files = [os.path.join(self.tmp.name, f"img_{n:03d}.png") for n in range(1, 6)]
        self.assertTrue(all(os.path.exists(f) for f in files))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "img_006.png")))
        first = pymupdf.Pixmap(files[0])
        self.assertGreater(first.width, first.height)  # the rotated page is landscape
        self.assertAlmostEqual(first.width, 842 * export.IMAGE_DPI / 72, delta=1)

    def test_images_ask_before_overwriting_and_cancel_keeps_old_files(self):
        """Session 12: name_001.png, ... were replaced without asking, and a cancel deleted the replaced files."""
        old = os.path.join(self.tmp.name, "img_002.png")
        with open(old, "wb") as f:
            f.write(b"OLD")
        asked = []
        self.win.confirm_overwrite = lambda paths: asked.append(paths) or False
        self.out("img.png")
        self.assertFalse(self.win.convert_document("image"))
        self.assertEqual(asked, [[old]])
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "img_001.png")))
        # cancelled after some pages: nothing written, the old file untouched, no temp files left
        self.assertEqual(export.convert(self.doc, self.target, progress=lambda i: i < 3), [])
        with open(old, "rb") as f:
            self.assertEqual(f.read(), b"OLD")
        self.assertEqual(sorted(f for f in os.listdir(self.tmp.name) if f.endswith((".png", ".tmp"))),
                         ["img_002.png"])
        self.win.confirm_overwrite = lambda paths: True
        self.assertTrue(self.win.convert_document("image"))
        self.assertEqual(pymupdf.Pixmap(old).width, round(595 * export.IMAGE_DPI / 72))

    def test_single_jpeg_and_names(self):
        path = os.path.join(self.tmp.name, "one.jpg")
        self.assertEqual(export.convert(self.doc, path, pages=[2]), [path])
        with open(path, "rb") as f:
            self.assertEqual(f.read(2), b"\xff\xd8")
        self.assertEqual(image_paths("a.png", [0, 9]), ["a_001.png", "a_010.png"])
        self.assertEqual(col_name(0) + col_name(25) + col_name(26), "AZAA")

    def test_docx_text_follows_edits(self):
        self.win.delete_pages([1])
        self.doc.add_note(0, (100, 300), "안녕 note", 14, (0, 0, 0))  # unsaved note -> page content
        self.out("doc.docx")
        self.assertTrue(self.win.convert_document("docx"))
        names, xml, first = parts(self.target)
        self.assertTrue(first)
        root = xml["word/document.xml"]
        text = " ".join(all_text(root))
        self.assertNotIn("page 2 marker", text)
        self.assertIn("안녕 note", text)
        self.assertEqual(sum(text.count(f"page {n} marker") for n in (1, 3, 4, 5, 6)), 5)
        breaks = [e for e in root.iter() if e.tag.endswith("}br")]
        self.assertEqual(len(breaks), self.doc.page_count - 1)

    def test_xlsx_fallback_text(self):
        self.out("doc.xlsx")
        self.assertTrue(self.win.convert_document("xlsx"))
        _, xml, _ = parts(self.target)
        sheets = [e.get("name") for e in xml["xl/workbook.xml"].iter() if e.tag.endswith("}sheet")]
        self.assertEqual(sheets, ["Text"])
        self.assertIn("page 6 marker", all_text(xml["xl/worksheets/sheet1.xml"]))

    def test_xlsx_table(self):
        src = os.path.join(self.tmp.name, "table.pdf")
        make_table_pdf(src)
        doc = PdfDocument(src)
        try:
            out = os.path.join(self.tmp.name, "table.xlsx")
            export.convert(doc, out)
        finally:
            doc.close()
        _, xml, _ = parts(out)
        sheets = [e.get("name") for e in xml["xl/workbook.xml"].iter() if e.tag.endswith("}sheet")]
        self.assertEqual(sheets, ["P1-1"])
        sheet = xml["xl/worksheets/sheet1.xml"]
        self.assertEqual(all_text(sheet), ["Name", "Qty", "apple", "pear"])
        numbers = [v.text for v in sheet.iter() if v.tag.endswith("}v")]
        self.assertEqual(numbers, ["3", "12.5"])  # numeric cells are numbers, not text

    def test_pptx_one_slide_per_page(self):
        self.assertTrue(self.win.insert_blank_page())
        self.out("doc.pptx")
        self.assertTrue(self.win.convert_document("pptx"))
        names, xml, first = parts(self.target)
        self.assertTrue(first)
        slides = [n for n in names if n.startswith("ppt/slides/slide")]
        media = [n for n in names if n.startswith("ppt/media/")]
        self.assertEqual(len(slides), self.doc.page_count)
        self.assertEqual(len(media), self.doc.page_count)
        ids = [e for e in xml["ppt/presentation.xml"].iter() if e.tag.endswith("}sldId")]
        self.assertEqual(len(ids), self.doc.page_count)
        size = next(e for e in xml["ppt/presentation.xml"].iter() if e.tag.endswith("}sldSz"))
        self.assertEqual(int(size.get("cx")), 595 * 12700)

    def test_cancel_and_errors(self):
        path = os.path.join(self.tmp.name, "c.png")
        self.assertEqual(export.convert(self.doc, path, progress=lambda i: i < 2), [])
        self.assertEqual([f for f in os.listdir(self.tmp.name) if f.endswith(".png")], [])
        with self.assertRaises(DocumentError):
            export.convert(self.doc, os.path.join(self.tmp.name, "x.bmp"))
        self.assertTrue(self.win.insert_blank_page())
        with self.assertRaises(DocumentError):  # a blank page has no text
            export.convert(self.doc, os.path.join(self.tmp.name, "x.docx"), pages=[1])
        self.target = None
        self.assertFalse(self.win.convert_document("docx"))


@unittest.skipUnless(word.available(), "pdf2docx is not installed")
class Pdf2DocxTest(test_editing.EditingTest):
    """Session 10.5: docx via pdf2docx (rotated pages redrawn upright, progress and cancel per page)."""

    def convert(self, doc, name, **kw):
        path = os.path.join(self.tmp.name, name)
        written = export.convert(doc, path, **kw)
        if not written:
            return None
        with zipfile.ZipFile(path) as z:
            return ElementTree.fromstring(z.read("word/document.xml"))

    def test_edits_and_rotation(self):
        self.win.delete_pages([1])
        self.win.rotate_pages(90, [0])
        self.win.rotate_pages(180, [2])
        self.doc.add_note(1, (100, 300), "안녕 note", 14, (0, 0, 0))
        steps = []
        root = self.convert(self.doc, "doc.docx", progress=lambda i: steps.append(i) or True)
        text = " ".join(all_text(root))
        self.assertNotIn("page 2 marker", text)
        for n in (1, 3, 4, 5, 6):  # pdf2docx alone loses the text of pages rotated by 90/180
            self.assertIn(f"page {n} marker", text)
        self.assertIn("안녕 note", text)
        n = self.doc.page_count  # analysis reports 0..n-1, page parsing n..2n-1
        self.assertEqual(steps, [0] + list(range(2 * n)))

    def test_table_and_cancel(self):
        src = os.path.join(self.tmp.name, "table.pdf")
        make_table_pdf(src)
        doc = PdfDocument(src)
        try:
            root = self.convert(doc, "table.docx")
            seen = []  # cancel inside the document analysis (the 2nd call is its first page)
            self.assertIsNone(self.convert(doc, "d.docx", progress=lambda i: seen.append(i) or len(seen) < 2))
            self.assertEqual(seen, [0, 0])
            self.assertIsNone(self.convert(doc, "c.docx", progress=lambda i: False))
        finally:
            doc.close()
        tables = [e for e in root.iter() if e.tag.endswith("}tbl")]
        self.assertEqual(len(tables), 1)
        self.assertEqual([t for t in all_text(tables[0]) if t], ["Name", "Qty", "apple", "3", "pear", "12.5"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "c.docx")))

    def test_ui_converts_on_a_worker_thread(self):
        import threading
        threads = []
        real = word.write_docx

        def spy(data, step):
            threads.append(threading.current_thread().name)
            return real(data, step)

        word.write_docx = spy
        self.addCleanup(setattr, word, "write_docx", real)
        target = os.path.join(self.tmp.name, "ui.docx")
        self.win.ask_convert_path = lambda view, fmt: target
        self.assertTrue(self.win.convert_document("docx"))
        self.assertEqual(threads, ["convert"])  # not the UI thread, so the window keeps painting
        self.assertTrue(os.path.exists(target))
        self.assertFalse(export.prepare(self.doc, target.replace(".docx", ".xlsx")).threaded)

    def test_upright_keeps_unrotated_pages(self):
        b = self.doc.build()
        try:
            self.assertEqual(word.upright(b)[:5], b"%PDF-")
        finally:
            b.close()


for _name in [n for n in dir(test_editing.EditingTest) if n.startswith("test_")]:
    setattr(ConvertTest, _name, None)
    setattr(Pdf2DocxTest, _name, None)


if __name__ == "__main__":
    unittest.main()
