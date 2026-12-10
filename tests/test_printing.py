"""Printing tests (session 9): the dialog is replaced and QPrinter writes a PDF file instead of a real printer."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf

from app import printing
from tests import test_editing

GREEN = (0.0, 0.8, 0.0)


def mid(rect):
    x0, y0, x1, y1 = rect
    return (x0 + 1, (y0 + y1) / 2), (x1 - 1, (y0 + y1) / 2)


class PrintTest(test_editing.EditingTest):
    def setUp(self):
        super().setUp()
        self.out = os.path.join(self.tmp.name, "printed.pdf")
        self.dialogs = []
        self.range = None  # None = all pages, "current", or (first, last) 1-based

        def ask(printer, view):
            self.dialogs.append(view.page_count())
            printer.setOutputFormat(printer.OutputFormat.PdfFormat)
            printer.setOutputFileName(self.out)
            printer.setResolution(72)
            if self.range == "current":
                printer.setPrintRange(printer.PrintRange.CurrentPage)
            elif self.range:
                printer.setPrintRange(printer.PrintRange.PageRange)
                printer.setFromTo(*self.range)
            return True

        self.win.ask_print = ask

    def printed(self):
        d = pymupdf.open(self.out)
        try:
            return [(p.rect.width < p.rect.height, p.get_pixmap(dpi=36)) for p in d]
        finally:
            d.close()

    def test_print_all_with_edits(self):
        self.win.delete_pages([5])
        self.win.rotate_pages(90, [0])
        a, b = mid(self.doc.search_page(1, "marker")[0])
        self.doc.add_highlight(1, a, b, GREEN)
        self.assertTrue(self.win.insert_blank_page())  # after the current page 0, so the highlight moves to 2
        self.assertTrue(self.win.print_document())
        pages = self.printed()
        self.assertEqual(len(pages), self.doc.page_count)
        # every sheet stays portrait: the rotated (landscape) page is turned to fit the paper
        self.assertTrue(all(portrait for portrait, _ in pages))
        self.assertLess(min(pages[0][1].samples), 100)  # the turned page is drawn, not left white
        blank = [i for i, r in enumerate(self.doc.pages) if r.blank][0]
        pix = pages[blank][1]
        self.assertEqual(set(pix.samples), {255})
        # the unsaved green highlight is on the printed page
        hl = pages[2][1]
        greens = sum(1 for i in range(0, len(hl.samples), 3)
                     if hl.samples[i + 1] > 150 and hl.samples[i] < 120 and hl.samples[i + 2] < 120)
        self.assertGreater(greens, 0)
        self.assertTrue(self.doc.modified)  # printing keeps the edits unsaved

    def test_current_page_and_range(self):
        self.view.go_to(3)
        self.range = "current"
        self.assertTrue(self.win.print_document())
        self.assertEqual(len(self.printed()), 1)
        self.range = (2, 4)
        self.assertTrue(self.win.print_document())
        self.assertEqual(len(self.printed()), 3)
        self.range = (5, 99)
        self.assertTrue(self.win.print_document())
        self.assertEqual(len(self.printed()), 2)

    def test_cancelled_dialog(self):
        self.win.ask_print = lambda printer, view: False
        self.assertFalse(self.win.print_document())
        self.assertFalse(os.path.exists(self.out))

    def test_pages_to_print(self):
        p = printing.new_printer()
        self.assertEqual(printing.pages_to_print(p, 2, 4), [0, 1, 2, 3])
        p.setPrintRange(p.PrintRange.CurrentPage)
        self.assertEqual(printing.pages_to_print(p, 2, 4), [2])


for _name in [n for n in dir(test_editing.EditingTest) if n.startswith("test_")]:
    setattr(PrintTest, _name, None)


if __name__ == "__main__":
    unittest.main()
