"""docx with pdf2docx (session 10.5): paragraphs, fonts, tables and pictures are rebuilt as editable Word content.

pdf2docx (MIT) pulls in opencv-python-headless, numpy, lxml, python-docx and fonttools (~200 MB in the venv), so it
is imported only here, on the first Word conversion. If it is missing, convert() falls back to the light text-only
writer (core.export.ooxml.write_docx). Input is the in-memory PDF from PdfDocument.build() (edits applied; unsaved
notes are page content, highlights are annots and are dropped by pdf2docx), handed over as bytes (no temp file).

Converter.convert() has no progress or cancel hook, so its steps are run here: load_pages + parse_document
(document-wide analysis), then each page's parse() with step(i) before it -- the same loop as
Converter.parse_pages() -- and finally make_docx() into memory. Checked with pdf2docx 0.5.13 and PyMuPDF 1.28.2.
"""
from __future__ import annotations

import io
import logging

from core.export import Cancelled


STEPS_PER_PAGE = 2  # progress units per page: document analysis + page parsing


def available() -> bool:
    try:
        import pdf2docx  # noqa: F401
    except ImportError:
        return False
    return True


def upright(pdf) -> bytes:
    """pdf as bytes, with every rotated page redrawn upright (show_pdf_page onto a page of the displayed size).

    pdf2docx 0.5.13 drops the text of pages with /Rotate 90 or 180; the redrawn page looks the same and its
    text stays text. Unrotated pages are copied as they are (no Form XObject wrapping that could change parsing)."""
    if not any(page.rotation for page in pdf):
        return pdf.tobytes()
    import pymupdf
    out = pymupdf.open()
    try:
        for page in pdf:
            if page.rotation:
                new = out.new_page(width=page.rect.width, height=page.rect.height)
                new.show_pdf_page(new.rect, pdf, page.number)
            else:
                out.insert_pdf(pdf, from_page=page.number, to_page=page.number)
        return out.tobytes()
    finally:
        out.close()


class _Steps:
    """Stands in for the PyMuPDF document during pdf2docx's document analysis (Pages.parse), which fetches each
    page with doc[i] and has no progress hook of its own: report step(i) there and cancel by raising Cancelled.
    Everything else (iteration for fonts, extract_font, ...) goes to the real document."""

    def __init__(self, doc, step):
        self._doc, self._step = doc, step

    def __getitem__(self, i):
        if not self._step(i):
            raise Cancelled
        return self._doc[i]

    def __iter__(self):
        return iter(self._doc)

    def __len__(self):
        return len(self._doc)

    def __getattr__(self, name):
        return getattr(self._doc, name)


def write_docx(data: bytes, step) -> bytes:
    """docx from PDF bytes (from upright()). Touches no PdfDocument, so it may run on a worker thread.

    Progress has 2 x pages steps (see STEPS_PER_PAGE): the document analysis reports 0..n-1, page parsing n..2n-1."""
    from pdf2docx import Converter
    logging.getLogger().setLevel(logging.WARNING)  # pdf2docx calls basicConfig(INFO) on import: no per-page chatter
    cv = Converter(stream=data)
    try:
        settings = cv.default_settings
        if not step(0):
            raise Cancelled
        cv.load_pages()
        n = len(cv.pages)
        cv.pages.parse(_Steps(cv.fitz_doc, step), **settings)  # = Converter.parse_document(), with progress
        for i, page in enumerate(p for p in cv.pages if not p.skip_parsing):
            if not step(n + i):
                raise Cancelled
            try:
                page.parse(**settings)
            except Exception as e:  # like pdf2docx's ignore_page_error: lose one page, not the whole file
                logging.warning("pdf2docx: page %d skipped: %s", page.id + 1, e)
        buf = io.BytesIO()
        cv.make_docx(buf, **settings)
        return buf.getvalue()
    finally:
        cv.close()
