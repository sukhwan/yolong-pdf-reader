"""Format conversion (session 10): images (PNG/JPEG) and light Office files (docx text, xlsx tables, pptx page images).
Session 10.5: docx goes through pdf2docx (core.export.word) when it is installed; otherwise the text-only writer.

No extra libraries: images come from PdfDocument.page_image() (the screen render, so every unsaved edit shows),
text and tables from PdfDocument.build() (an in-memory PDF with the edits applied; tables via PyMuPDF's built-in
find_tables()), and the Office files are written as minimal OOXML with zipfile (core.export.ooxml / pptx).
Every writer goes to a temp file in the target folder and is swapped in with os.replace.
Qt-free; the submodules are imported lazily by convert().
"""
from __future__ import annotations

import os
import tempfile

from core.i18n import tr

IMAGE_DPI = 150      # PNG/JPEG export
SLIDE_DPI = 150      # page pictures in pptx
USE_PDF2DOCX = True  # docx via pdf2docx when installed (session 10.5); False forces the text-only writer
EXTENSIONS = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".docx": "docx", ".xlsx": "xlsx", ".pptx": "pptx"}


class Cancelled(Exception):
    """Raised inside a writer when the progress callback returns False."""


class Job:
    """A prepared conversion. run(progress) does the work; progress(i) is called before each page and returns
    False to cancel. run() returns the written paths ([] when cancelled; several for images of more than one page)
    and raises DocumentError on failure.

    threaded: run() no longer touches the PdfDocument (pdf2docx gets bytes made by prepare()), so the UI may run
    it on a worker thread -- needed because pdf2docx's document analysis has no progress hook and takes seconds.
    The other formats call doc.render()/build() page by page and stay on the UI thread (MuPDF handles are not
    shared between threads; the progress dialog keeps the window alive between pages)."""

    def __init__(self, target: str, fn, steps: int, threaded: bool = False):
        self.target, self._fn, self.threaded = target, fn, threaded
        self.steps = steps  # progress maximum: step(i) gets 0..steps-1

    def run(self, progress=None) -> list[str]:
        from core.document import DocumentError
        try:
            return self._fn(progress or (lambda i: True))
        except Cancelled:
            return []
        except DocumentError:
            raise
        except Exception as e:
            raise DocumentError(str(e)) from e


def prepare(doc, path: str, pages=None) -> Job:
    """A Job converting pages (0-based; default all) of doc to the format given by path's extension."""
    from core.document import DocumentError
    target = os.path.abspath(path)
    fmt = EXTENSIONS.get(os.path.splitext(target)[1].lower())
    if fmt is None:
        raise DocumentError(tr("err.unknown_format"))
    pages = list(range(doc.page_count)) if pages is None else sorted(set(pages))
    if not pages:
        raise DocumentError(tr("err.no_target"))

    def to_file(make):
        def fn(step):
            write_atomic(target, make(step))
            return [target]
        return fn

    if fmt in ("png", "jpeg"):
        from core.export.images import write_images
        return Job(target, lambda step: write_images(doc, pages, target, fmt, step), len(pages))
    if fmt == "pptx":
        from core.export.pptx import write_pptx
        return Job(target, to_file(lambda step: write_pptx(doc, pages, step)), len(pages))
    from core.export import ooxml, word
    if fmt == "docx" and USE_PDF2DOCX and word.available():
        built = doc.build(pages)
        try:
            data = word.upright(built)   # bytes: the thread never sees this document's MuPDF handles
        except Exception as e:
            raise DocumentError(str(e)) from e
        finally:
            built.close()
        return Job(target, to_file(lambda step: word.write_docx(data, step)),
                   len(pages) * word.STEPS_PER_PAGE, threaded=True)
    writer = ooxml.write_docx if fmt == "docx" else ooxml.write_xlsx

    def office(step):
        built = doc.build(pages)
        try:
            return writer(built, step)
        finally:
            built.close()
    return Job(target, to_file(office), len(pages))


def convert(doc, path: str, pages=None, progress=None) -> list[str]:
    """prepare() + run() in the calling thread (see Job)."""
    return prepare(doc, path, pages).run(progress)


def write_temp(target: str, data: bytes) -> str:
    """data in a new temp file next to target; returns its path (the caller moves or removes it)."""
    fd, tmp = tempfile.mkstemp(suffix=".tmp", prefix="~yolong", dir=os.path.dirname(target))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
    except BaseException:
        remove_quietly(tmp)
        raise
    return tmp


def write_atomic(target: str, data: bytes) -> None:
    tmp = write_temp(target, data)
    try:
        os.replace(tmp, target)
    except BaseException:
        remove_quietly(tmp)
        raise


def remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
