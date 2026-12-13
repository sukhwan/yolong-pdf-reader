"""Text search and extraction (Qt-independent).

- search_document / extract_text: run synchronously on one PdfDocument.
- SearchJob: searches on a background thread. PyMuPDF documents must not be shared across threads,
  so the worker thread opens its own copy with src.reopen(). Callbacks are called on the worker thread.
- SearchState: one per tab (document) -- query, results, current position.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from core.i18n import tr

Rect = tuple[float, float, float, float]
YIELD_EVERY = 0.02       # seconds of searching between pauses for the UI thread
YIELD_SLEEP = 0.002


@dataclass(frozen=True)
class Match:
    page: int      # from 0
    rect: Rect     # points, display coordinates (rotation applied)
    before: str = ""   # context for the result list: text of the line before the hit,
    hit: str = ""      # the hit as written in the document,
    after: str = ""    # and the text after it


def search_document(doc, text: str, cancel=None) -> list[Match] | None:
    """Search text on every page (case-insensitive). Returns None if cancel() is true."""
    if not text.strip():
        return []
    out: list[Match] = []
    for i in range(doc.page_count):
        if cancel and cancel():
            return None
        out.extend(Match(i, r) for r in doc.search_page(i, text))
    return out


def extract_text(doc) -> str:
    """Whole text, with a header line for each page."""
    parts = []
    for i in range(doc.page_count):
        parts.append(f"{tr('search.page_header', page=i + 1)}\n{doc.page_text(i).rstrip()}\n")
    return "\n".join(parts)


class SearchJob:
    """Calls on_batch(list[Match]) a little at a time, then on_done(success). No on_done if cancelled."""

    def __init__(self, src, text: str, on_batch, on_done, batch_sec: float = 0.1):
        self._src, self._text = src, text
        self._on_batch, self._on_done = on_batch, on_done
        self._batch_sec = batch_sec
        self._cancel = threading.Event()
        self._thread = threading.Thread(target=self._run, name="search", daemon=True)

    def start(self) -> "SearchJob":
        self._thread.start()
        return self

    def cancel(self) -> None:
        self._cancel.set()

    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def join(self, timeout=None) -> None:
        self._thread.join(timeout)

    def alive(self) -> bool:
        return self._thread.is_alive()

    def _run(self) -> None:
        try:
            doc = self._src.reopen()
        except Exception:
            if not self.cancelled():
                self._on_done(False)
            return
        try:
            batch: list[Match] = []
            t = rest = time.monotonic()
            for i in range(doc.page_count):
                if self.cancelled():
                    return
                batch.extend(Match(i, *found) for found in doc.search_page_context(i, self._text))
                if time.monotonic() - rest >= YIELD_EVERY:
                    # PyMuPDF keeps the interpreter lock during its C calls, and sleep(0) lets this thread take
                    # it straight back: a real pause gives the UI thread its turn (about 10 % slower).
                    time.sleep(YIELD_SLEEP)
                    rest = time.monotonic()
                if batch and time.monotonic() - t >= self._batch_sec:
                    self._on_batch(batch)
                    batch, t = [], time.monotonic()
            if self.cancelled():
                return
            if batch:
                self._on_batch(batch)
            self._on_done(True)
        except Exception:
            if not self.cancelled():
                self._on_done(False)
        finally:
            doc.close()


@dataclass
class SearchState:
    query: str = ""
    matches: list[Match] = field(default_factory=list)
    index: int = -1          # current match, -1 if none
    done: bool = True        # the search ran to completion (False if cancelled or in progress)
    start_page: int = 0      # first item to pick: the first match on or after this page
    pages: dict[int, list[Rect]] = field(default_factory=dict)

    def reset(self, query: str = "", start_page: int = 0) -> None:
        self.query, self.start_page = query, start_page
        self.matches, self.pages = [], {}
        self.index = -1
        self.done = not query.strip()

    def add(self, batch: list[Match]) -> bool:
        """Add results. Returns True if a current item was newly chosen."""
        base = len(self.matches)
        self.matches.extend(batch)
        for m in batch:
            self.pages.setdefault(m.page, []).append(m.rect)
        if self.index < 0:
            for k, m in enumerate(batch):
                if m.page >= self.start_page:
                    self.index = base + k
                    return True
        return False

    def finish(self) -> bool:
        self.done = True
        if self.index < 0 and self.matches:
            self.index = 0
            return True
        return False

    def step(self, d: int) -> Match | None:
        if not self.matches:
            return None
        if self.index < 0:
            self.index = 0 if d > 0 else len(self.matches) - 1
        else:
            self.index = (self.index + d) % len(self.matches)
        return self.matches[self.index]

    def current(self) -> Match | None:
        return self.matches[self.index] if self.index >= 0 else None

    def label(self) -> str:
        if not self.query.strip():
            return ""
        if self.matches:
            text = tr("search.count", index=self.index + 1, total=len(self.matches))
            return text if self.done else text + tr("search.more")
        return tr("search.none") if self.done else tr("search.searching")
