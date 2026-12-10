"""Page editing (rotate, delete, move) and Undo/Redo -- independent of Qt and PyMuPDF.

Design: edits never touch the source PDF directly; they only change the "page list" (a tuple of PageRef).
PageRef(src, rot) = show page src of the source file, rotated a further rot degrees (clockwise).
- Undo/Redo is exact (deleted pages are still in the source). Command objects only deal with the list.
- The file on disk stays unchanged until saving, so the render worker and search thread just reopen the file
  and receive the same page list (immutable tuple) to draw the edited result.
- On save, PdfDocument.save builds the real PDF with select() + set_rotation.
Merging (session 6): PageRef.source picks the source file (0 = the document itself, 1+ = inserted PDFs,
listed by PdfDocument). Source ids are never reused or dropped before saving, so Undo/Redo stays exact.
Blank pages: source == BLANK and size = (width, height) in points before rot. A blank page has no content,
so it needs no file at all; keeping the size inside the immutable PageRef means reopen() copies and
saving need no extra state (save uses new_page(width, height)).
Highlights (session 7): annots = tuple of core.annotations.Highlight in unrotated source page coordinates,
so they follow the page through every edit for free (see core.annotations).
"""
from __future__ import annotations

from typing import NamedTuple

from core.i18n import tr


class PageRef(NamedTuple):
    src: int        # page number in the source file (from 0)
    rot: int = 0    # extra rotation (0/90/180/270, clockwise)
    source: int = 0  # source file id (0 = the document itself), BLANK for a blank page
    size: tuple[float, float] | None = None   # blank pages only: (width, height) before rot
    annots: tuple = ()   # unsaved highlights (core.annotations.Highlight)

    @property
    def blank(self) -> bool:
        return self.source == BLANK


BLANK = -1


def blank_page(width: float, height: float) -> PageRef:
    return PageRef(-1, 0, BLANK, (float(width), float(height)))


def identity(n: int) -> tuple[PageRef, ...]:
    return tuple(PageRef(i) for i in range(n))


def _norm(pages, n: int) -> list[int]:
    out = sorted({p for p in pages if 0 <= p < n})
    if not out:
        raise ValueError(tr("err.no_target"))
    return out


class Command:
    """apply/undo modify the list (list[PageRef]) in place and return the pages to select."""
    text_key = ""

    @property
    def text(self) -> str:
        """Name shown in the undo history (current language)."""
        return tr(self.text_key) if self.text_key else ""

    def apply(self, refs: list[PageRef]) -> list[int]:
        raise NotImplementedError

    def undo(self, refs: list[PageRef]) -> list[int]:
        raise NotImplementedError


class RotateCmd(Command):
    text_key = "cmd.rotate"

    def __init__(self, pages, degrees: int):
        if degrees % 90:
            raise ValueError(tr("err.rotate_step"))
        self.pages = list(pages)
        self.degrees = degrees % 360

    def _turn(self, refs, d) -> list[int]:
        self.pages = _norm(self.pages, len(refs))
        for i in self.pages:
            r = refs[i]
            refs[i] = r._replace(rot=(r.rot + d) % 360)
        return list(self.pages)

    def apply(self, refs):
        return self._turn(refs, self.degrees)

    def undo(self, refs):
        return self._turn(refs, -self.degrees)


class DeleteCmd(Command):
    text_key = "cmd.delete"

    def __init__(self, pages):
        self.pages = list(pages)
        self._removed: list[tuple[int, PageRef]] = []

    def apply(self, refs):
        self.pages = _norm(self.pages, len(refs))
        if len(self.pages) >= len(refs):
            raise ValueError(tr("err.delete_all"))
        self._removed = [(i, refs[i]) for i in self.pages]
        for i in reversed(self.pages):
            del refs[i]
        return [min(self.pages[0], len(refs) - 1)]

    def undo(self, refs):
        for i, r in self._removed:   # inserting in ascending order restores the original positions
            refs.insert(i, r)
        return list(self.pages)


class MoveCmd(Command):
    """Move pages before index to of the original list (to == page count means the end). Order is kept."""
    text_key = "cmd.move"

    def __init__(self, pages, to: int):
        self.pages = list(pages)
        self.to = to
        self._start = 0

    def apply(self, refs):
        self.pages = _norm(self.pages, len(refs))
        to = max(0, min(self.to, len(refs)))
        picked = set(self.pages)
        items = [refs[i] for i in self.pages]
        rest = [r for k, r in enumerate(refs) if k not in picked]
        start = to - sum(1 for p in self.pages if p < to)
        refs[:] = rest[:start] + items + rest[start:]
        self._start = start
        return list(range(start, start + len(items)))

    def undo(self, refs):
        n = len(self.pages)
        items = refs[self._start:self._start + n]
        del refs[self._start:self._start + n]
        for i, r in zip(self.pages, items):
            refs.insert(i, r)
        return list(self.pages)

    @property
    def is_noop(self) -> bool:
        """Whether this move would not change the order (checked before apply)."""
        pages = sorted(set(self.pages))
        if not pages:
            return True
        contiguous = pages[-1] - pages[0] + 1 == len(pages)
        return contiguous and pages[0] <= self.to <= pages[-1] + 1


class InsertCmd(Command):
    """Insert new page refs before index at (at == page count means the end)."""

    def __init__(self, at: int, items, text_key: str = "cmd.insert"):
        self.at = at
        self.items = tuple(items)
        self.text_key = text_key
        if not self.items:
            raise ValueError(tr("err.no_pages_to_insert"))

    def apply(self, refs):
        self.at = max(0, min(self.at, len(refs)))
        refs[self.at:self.at] = self.items
        return list(range(self.at, self.at + len(self.items)))

    def undo(self, refs):
        del refs[self.at:self.at + len(self.items)]
        return [min(self.at, len(refs) - 1)]


class History:
    """Undo/Redo stack. Reports whether the document is modified compared to the saved point (clean)."""

    def __init__(self, limit: int = 200):
        self.limit = limit
        self._undo: list[Command] = []
        self._redo: list[Command] = []
        self._clean = 0          # undo stack length at the saved point, -1 if unreachable

    def push(self, cmd: Command) -> None:
        if self._clean > len(self._undo):
            self._clean = -1     # the saved point was on the redo side and a new edit discarded it
        self._undo.append(cmd)
        self._redo.clear()
        if len(self._undo) > self.limit:
            self._undo.pop(0)
            self._clean = self._clean - 1 if self._clean > 0 else -1

    def peek_undo(self) -> Command | None:
        return self._undo[-1] if self._undo else None

    def peek_redo(self) -> Command | None:
        return self._redo[-1] if self._redo else None

    def take_undo(self) -> Command | None:
        if not self._undo:
            return None
        cmd = self._undo.pop()
        self._redo.append(cmd)
        return cmd

    def take_redo(self) -> Command | None:
        if not self._redo:
            return None
        cmd = self._redo.pop()
        self._undo.append(cmd)
        return cmd

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def modified(self) -> bool:
        return self._clean != len(self._undo)

    def clear(self) -> None:
        """After saving: page numbers now refer to the new file, so clear the history."""
        self._undo.clear()
        self._redo.clear()
        self._clean = 0


def parse_range(text: str, count: int) -> list[int]:
    """'2-5, 7' -> [1, 2, 3, 4, 6] (0-based, sorted, no duplicates) for a document of count pages.
    Raises ValueError (translated) for bad syntax, a page outside 1..count or an empty text."""
    out: set[int] = set()
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        a, sep, b = (x.strip() for x in part.replace("~", "-").partition("-"))
        try:
            lo = int(a) if a else 1
            hi = (int(b) if b else count) if sep else lo
        except ValueError:
            raise ValueError(tr("err.bad_range", text=part)) from None
        if not (1 <= lo <= hi <= count):
            raise ValueError(tr("err.bad_range", text=part))
        out.update(range(lo - 1, hi))
    if not out:
        raise ValueError(tr("err.bad_range", text=text.strip()))
    return sorted(out)
