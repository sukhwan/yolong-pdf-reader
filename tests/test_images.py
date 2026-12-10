"""Images open as PDF pages that fit on A4 (portrait or landscape like the image) and can be inserted into a PDF."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtWidgets import QApplication

from app.main_window import MainWindow
from app.settings import Settings
from core.document import PdfDocument
from tests.test_editing import make_pdf

app = QApplication.instance() or QApplication([])


def make_image(path, w, h):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, w, h), False)
    pix.clear_with(200)
    pix.set_rect(pymupdf.IRect(0, 0, w // 2, h // 2), (255, 0, 0))   # red top-left quarter
    pix.save(path)


class ImageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.photo = os.path.join(self.tmp.name, "photo.jpg")      # landscape, 28 inches wide at 72 dpi
        make_image(self.photo, 2000, 1500)
        self.scan = os.path.join(self.tmp.name, "scan.png")        # portrait
        make_image(self.scan, 600, 1000)

    def tearDown(self):
        self.tmp.cleanup()

    def test_image_page_fits_a4(self):
        for path, size in ((self.photo, (793.3, 595)), (self.scan, (505.2, 842))):
            doc = PdfDocument(path)
            try:
                self.assertTrue(doc.converted)                       # Save goes to a new .pdf
                self.assertEqual(doc.page_count, 1)
                w, h = doc.page_size(0)
                self.assertAlmostEqual(w, size[0], delta=0.5)
                self.assertAlmostEqual(h, size[1], delta=0.5)
                page = doc.render(0, 0.2)
                pix = pymupdf.Pixmap(pymupdf.csRGB, page.width, page.height, page.samples, 0)
                r, g, b = pix.pixel(2, 2)
                self.assertGreater(r, 200)                           # the image is drawn, not a blank page
                self.assertLess(g, 80)
            finally:
                doc.close()

    def test_insert_image_into_pdf(self):
        pdf = os.path.join(self.tmp.name, "doc.pdf")
        make_pdf(pdf, 2)
        settings = Settings(os.path.join(self.tmp.name, "s.ini"))
        win = MainWindow(settings)
        win.confirm_save = lambda v: "discard"
        win.show()
        try:
            self.assertTrue(win.open_path(pdf))
            self.assertTrue(win.insert_files([self.scan], at=2))
            doc = win.doc
            self.assertEqual(doc.page_count, 3)
            self.assertAlmostEqual(doc.page_size(2)[1], 842, delta=0.5)
            out = os.path.join(self.tmp.name, "out.pdf")
            self.assertTrue(win.save_as(out))
            with pymupdf.open(out) as saved:
                self.assertEqual(saved.page_count, 3)
                self.assertEqual(len(saved[2].get_images()), 1)     # the original image, embedded once
        finally:
            win.close()


if __name__ == "__main__":
    unittest.main()
