"""Page layout calculation (UI-independent).

Groups pages into 'rows' per view mode and computes each page's rectangle for the zoom.
- continuous: one page per row, all rows stacked vertically
- single:     only the current page (one row)
- two:        two pages per row (with cover=True the first page is alone), stacked vertically
"""
from __future__ import annotations

from bisect import bisect_right

MODE_CONTINUOUS, MODE_SINGLE, MODE_TWO = "continuous", "single", "two"
MODES = (MODE_CONTINUOUS, MODE_SINGLE, MODE_TWO)


def make_rows(count: int, mode: str, cover: bool = True) -> list[list[int]]:
    """Group page numbers into rows. single uses the same rows as continuous and shows only one row."""
    if mode != MODE_TWO:
        return [[i] for i in range(count)]
    rows = [[0]] if cover and count else []
    start = 1 if cover else 0
    rows += [list(range(i, min(i + 2, count))) for i in range(start, count, 2)]
    return rows


class Layout:
    """Lay out rows at zoom. Coordinates are content coordinates, in screen pixels.

    The margin and gap are fixed pixels, independent of zoom.
    """

    def __init__(self, sizes, rows, zoom: float, margin: int = 12, gap: int = 8):
        self.rows = rows
        self.zoom = zoom
        self.margin = margin
        self.gap = gap
        self.rects: dict[int, tuple[float, float, float, float]] = {}
        self.row_tops: list[float] = []
        self.row_bottoms: list[float] = []
        self.row_of: dict[int, int] = {}
        widths = [sum(sizes[p][0] for p in row) * zoom + gap * (len(row) - 1) for row in rows]
        self.width = (max(widths) if widths else 0) + 2 * margin
        y = margin
        for r, row in enumerate(rows):
            h = max(sizes[p][1] for p in row) * zoom
            x = margin + ((self.width - 2 * margin) - widths[r]) / 2  # center the row
            for p in row:
                pw, ph = sizes[p][0] * zoom, sizes[p][1] * zoom
                self.rects[p] = (x, y + (h - ph) / 2, pw, ph)
                self.row_of[p] = r
                x += pw + gap
            self.row_tops.append(y)
            self.row_bottoms.append(y + h)
            y += h + gap
        self.height = (y - gap if rows else y) + margin

    def row_at(self, y: float) -> int:
        """Index of the row containing y (or the row just above y)."""
        return max(0, min(len(self.rows) - 1, bisect_right(self.row_tops, y) - 1))

    def visible_rows(self, y0: float, y1: float, extra: int = 0) -> range:
        """Range of rows overlapping [y0, y1] (+extra rows on each side)."""
        if not self.rows:
            return range(0)
        first = self.row_at(y0)
        if self.row_bottoms[first] < y0 and first + 1 < len(self.rows):
            first += 1
        last = self.row_at(y1)
        return range(max(0, first - extra), min(len(self.rows), last + 1 + extra))

    def pages_in(self, rows: range) -> list[int]:
        return [p for r in rows for p in self.rows[r]]


class SingleScroll:
    """Scroll bar positions of the single-page view: one bar for the whole document.

    Page i owns the slot starts[i] .. starts[i] + maxes[i] + view_h. The first maxes[i] + 1 positions scroll within
    the page; the rest (view_h) lead to the next page, so one page step from the end of a page is the next page's top.
    """

    def __init__(self, heights, view_h: int):
        self.starts: list[int] = []
        self.maxes: list[int] = []
        y = 0
        for h in heights:
            m = max(0, round(h - view_h))
            self.starts.append(y)
            self.maxes.append(m)
            y += m + view_h
        self.maximum = max(0, y - view_h)

    def at(self, value: int) -> tuple[int, int]:
        """Bar value -> (page, offset within the page). Between two pages the nearer one counts."""
        i = max(0, bisect_right(self.starts, value) - 1)
        off = value - self.starts[i]
        if off > self.maxes[i] and i + 1 < len(self.starts):
            if self.starts[i + 1] - value < off - self.maxes[i]:
                return i + 1, 0
        return i, min(off, self.maxes[i])


def fit_zoom(sizes, row: list[int], view_w: float, view_h: float, fit: str,
             margin: int = 12, gap: int = 8) -> float:
    """Zoom that makes row (one row) fit the view. fit: 'width' or 'page'."""
    pw = sum(sizes[p][0] for p in row)
    ph = max(sizes[p][1] for p in row)
    avail_w = view_w - 2 * margin - gap * (len(row) - 1)
    z = avail_w / pw
    if fit == "page":
        z = min(z, (view_h - 2 * margin) / ph)
    return z
