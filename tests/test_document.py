"""core.document tests.  Run: .venv\\Scripts\\python -m unittest"""
import os
import tempfile
import unittest

import pymupdf

from core.document import DocumentError, PdfDocument


def make_pdf(path, pages=3, password=None):
    doc = pymupdf.open()
    for i in range(pages):
        doc.new_page(width=595, height=842).insert_text((72, 72), f"Page {i + 1}")
    if password:
        doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                 user_pw=password, owner_pw=password)
    else:
        doc.save(path)
    doc.close()


class DocumentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def test_open_and_render(self):
        make_pdf(self.path("a.pdf"), pages=5)
        doc = PdfDocument(self.path("a.pdf"))
        self.assertFalse(doc.needs_password)
        self.assertEqual(doc.page_count, 5)
        self.assertEqual(doc.page_size(0), (595, 842))
        r = doc.render(0, 0.5)
        self.assertEqual((r.width, r.height), (298, 421))
        self.assertEqual(len(r.samples), r.stride * r.height)
        doc.close()

    def test_save_retries_reopen_of_locked_file(self):
        """A file briefly held (virus scanner) right after the replace: save retries instead of leaving
        the document with closed handles."""
        from unittest import mock
        import core.document as cd
        make_pdf(self.path("a.pdf"), pages=3)
        doc = PdfDocument(self.path("a.pdf"))
        doc.delete([0])
        real_open, real_replace = PdfDocument._open, os.replace
        state = {"locked": 0}

        def replace(src, dst):
            real_replace(src, dst)
            state["locked"] = 2                 # the next two opens fail

        def flaky(path, password=None):
            if state["locked"]:
                state["locked"] -= 1
                raise DocumentError("locked")
            return real_open(path, password)
        with mock.patch.object(cd.PdfDocument, "_open", staticmethod(flaky)),                 mock.patch.object(cd.os, "replace", replace), mock.patch("time.sleep"):
            doc.save()
        self.assertEqual(doc.page_count, 2)
        self.assertEqual(doc.page_text(0).strip(), "Page 2")
        doc.close()

    def test_render_pixel_cap(self):
        make_pdf(self.path("a.pdf"), pages=1)
        doc = PdfDocument(self.path("a.pdf"))
        r = doc.render(0, 10.0, max_pixels=1_000_000)
        self.assertLessEqual(r.width * r.height, 1_010_000)
        doc.close()

    def test_password(self):
        make_pdf(self.path("p.pdf"), password="secret")
        doc = PdfDocument(self.path("p.pdf"))
        self.assertTrue(doc.needs_password)
        self.assertFalse(doc.authenticate("wrong"))
        self.assertTrue(doc.authenticate("secret"))
        self.assertFalse(doc.needs_password)
        self.assertEqual(doc.page_count, 3)
        doc.close()

    def test_reopen_with_password(self):
        make_pdf(self.path("p.pdf"), pages=2, password="secret")
        doc = PdfDocument(self.path("p.pdf"))
        doc.authenticate("secret")
        other = doc.reopen()
        self.assertFalse(other.needs_password)
        self.assertEqual(other.page_count, 2)
        other.close()
        doc.close()

    def test_sizes_and_outline(self):
        make_pdf(self.path("a.pdf"), pages=3)
        d = pymupdf.open(self.path("a.pdf"))
        d.set_toc([[1, "Chapter 1", 1], [2, "Section", 2], [1, "Chapter 2", 3]])
        d.save(self.path("b.pdf"))
        d.close()
        doc = PdfDocument(self.path("b.pdf"))
        self.assertEqual(doc.page_sizes(), [(595, 842)] * 3)
        self.assertEqual(doc.outline(), [(1, "Chapter 1", 0), (2, "Section", 1),
                                         (1, "Chapter 2", 2)])
        doc.close()

    def test_missing_file(self):
        with self.assertRaises(DocumentError):
            PdfDocument(self.path("nope.pdf"))


if __name__ == "__main__":
    unittest.main()
