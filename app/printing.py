"""Printing (session 9) with QtPrintSupport (part of PySide6-Essentials; imported lazily from MainWindow).

Each page is rendered with PdfDocument.render() - the same path as the screen, so the edited page list,
rotations, blank pages and unsaved highlights/notes/file-annotation edits print exactly as shown -
at up to PRINT_DPI and drawn fitted and centered on the printable area. A page whose orientation
differs from the paper is turned 90 degrees so it fills the sheet.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtPrintSupport import QPrintDialog, QPrinter

PRINT_DPI = 300


def pages_to_print(printer: QPrinter, current: int, count: int) -> list[int]:
    """0-based page indices for the range chosen in the print dialog."""
    rng = printer.printRange()
    if rng == QPrinter.PrintRange.CurrentPage:
        return [current]
    if rng == QPrinter.PrintRange.PageRange and printer.fromPage() > 0:
        first = max(1, printer.fromPage())
        last = min(count, printer.toPage() or count)
        return list(range(first - 1, last))
    return list(range(count))


def new_printer() -> QPrinter:
    return QPrinter(QPrinter.PrinterMode.HighResolution)


def make_dialog(printer: QPrinter, count: int, parent=None) -> QPrintDialog:
    dlg = QPrintDialog(printer, parent)
    opt = QPrintDialog.PrintDialogOption
    dlg.setOptions(opt.PrintPageRange | opt.PrintCurrentPage | opt.PrintToFile
                   | opt.PrintShowPageSize | opt.PrintCollateCopies)
    dlg.setMinMax(1, count)
    printer.setFromTo(1, count)
    return dlg


def print_pages(doc, printer: QPrinter, pages, progress=None) -> bool:
    """Render pages to printer. progress(i) is called before each page and returns False to cancel."""
    printer.setFullPage(False)
    painter = QPainter()
    if not painter.begin(printer):
        return False
    try:
        dpi = min(printer.resolution(), PRINT_DPI)
        area = QRectF(printer.pageLayout().paintRectPixels(printer.resolution()))
        area.moveTo(0, 0)
        for i, index in enumerate(pages):
            if progress is not None and not progress(i):
                printer.abort()
                return False
            if i and not printer.newPage():
                return False
            _draw_page(painter, doc, index, dpi, area)
    finally:
        painter.end()
    return True


def _draw_page(painter: QPainter, doc, index: int, dpi: int, area: QRectF) -> None:
    w, h = doc.page_size(index)
    turn = (w > h) != (area.width() > area.height())
    pw, ph = (h, w) if turn else (w, h)
    fit = min(area.width() / pw, area.height() / ph)
    tw, th = pw * fit, ph * fit
    target = QRectF(area.x() + (area.width() - tw) / 2, area.y() + (area.height() - th) / 2, tw, th)
    page = doc.render(index, dpi / 72)
    img = QImage(page.samples, page.width, page.height, page.stride, QImage.Format.Format_RGB888)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if turn:  # rotate the page 90 degrees clockwise onto the sheet
        painter.translate(target.right(), target.top())
        painter.rotate(90)
        target = QRectF(0, 0, th, tw)
    painter.drawImage(target, img)
    painter.restore()

