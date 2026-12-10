"""Background rendering thread.

PyMuPDF document objects must not be shared across threads, so the worker thread opens its own copy
(PdfDocument.reopen). Requests arrive as one list per kind ('page' first, then 'thumb'),
and a new request replaces that kind's previous list entirely -> pages scrolled past quickly
are never rendered. Results go to the UI thread as QImage via the rendered signal.

Editing (session 5): after an edit set_document is called again with the same document to bump the generation. The worker thread
receives the new page list when it reopens, so unsaved edits are drawn (no byte serialization needed).
When saving, release() makes sure the file handle is closed before the file is replaced (Windows file locking).
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

KINDS = ("page", "thumb")  # earlier kinds have higher priority


class RenderWorker(QObject):
    # generation (incremented on every document change), kind, page, key, image
    rendered = Signal(int, str, int, int, QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cv = threading.Condition()
        self._queues: dict[str, list[tuple[int, float, int]]] = {k: [] for k in KINDS}
        self._current = None
        self._src = None
        self._gen = 0
        self._ready_gen = 0      # generation for which the worker thread has opened (or closed) the document
        self._stop = False
        self._thread = threading.Thread(target=self._run, name="render", daemon=True)
        self._thread.start()

    # ---------------- Called from the UI thread ----------------
    def gen(self) -> int:
        return self._gen

    def set_document(self, doc) -> int:
        with self._cv:
            self._gen += 1
            self._src = doc
            # a render still running belongs to the old generation and will be dropped as stale, so request()
            # must not skip the same page for the new one (it would never be rendered again)
            self._current = None
            for q in self._queues.values():
                q.clear()
            self._cv.notify_all()
            return self._gen

    def release(self, timeout: float = 5.0) -> bool:
        """Drop the document and wait until the worker thread has closed the file (before saving)."""
        gen = self.set_document(None)
        with self._cv:
            return self._cv.wait_for(
                lambda: self._ready_gen >= gen or self._stop or not self._thread.is_alive(),
                timeout)

    def request(self, kind: str, items) -> None:
        """items: [(page, render scale, key)] -- rendered front to back. Earlier requests of the same kind are dropped."""
        with self._cv:
            self._queues[kind] = [it for it in items if (kind, it[0], it[2]) != self._current]
            self._cv.notify_all()

    def stop(self) -> None:
        with self._cv:
            self._stop = True
            self._cv.notify_all()
        self._thread.join(timeout=2)

    # ---------------- Worker thread ----------------
    def _next(self, doc_gen):
        with self._cv:
            while not self._stop and doc_gen == self._gen and not any(self._queues.values()):
                self._cv.wait()
            if self._stop:
                return None
            if doc_gen != self._gen:
                return self._gen, self._src, None
            kind = next(k for k in KINDS if self._queues[k])
            page, scale, key = self._queues[kind].pop(0)
            self._current = (kind, page, key)
            return self._gen, self._src, (kind, page, scale, key)

    def _run(self) -> None:
        doc, doc_gen = None, 0
        while True:
            job = self._next(doc_gen)
            if job is None:
                break
            gen, src, task = job
            if gen != doc_gen:
                if doc is not None:
                    doc.close()
                doc, doc_gen = None, gen
                if src is not None:
                    try:
                        doc = src.reopen()
                    except Exception:
                        doc = None
                with self._cv:
                    self._ready_gen = gen
                    self._cv.notify_all()
            if task is None or doc is None:
                continue
            kind, page, scale, key = task
            try:
                r = doc.render(page, scale)
                img = QImage(r.samples, r.width, r.height, r.stride,
                             QImage.Format.Format_RGB888).copy()  # detach from the samples' lifetime
            except Exception:
                img = None
            with self._cv:
                self._current = None
                stale = gen != self._gen
            if img is not None and not stale:
                self.rendered.emit(gen, kind, page, key, img)
        if doc is not None:
            doc.close()
