"""Page display widget.

Design: "layout -> request only visible pages -> background render -> LRU cache".
- core.layout.Layout computes page rectangles per view mode (continuous/single/two pages), cached per zoom.
- paintEvent draws only visible rows. If no image at the exact zoom exists, another zoom's cache is scaled
  and drawn (instant response), and missing pages (+a margin before and after) are requested from RenderWorker.
- Right after zooming, requests are briefly deferred (debounce) so continuous wheel zooming stays smooth.
- The cache drops the oldest entries when it exceeds its byte budget, so memory does not keep growing.
- Tabs (several documents): one render worker is shared per window. Only the current tab is activated with
  set_active(generation) and sends requests; inactive tabs stop requesting and shrink their cache to INACTIVE_BUDGET.
- Highlighter (session 7): with set_tool(TOOL_HIGHLIGHT) a drag previews the selected text and emits highlightRequested;
  right-click emits contextRequested. After an annotation edit invalidate_pages() keeps the old image on screen
  until the new render arrives (no flicker, no scroll jump).
- Text tool (session 8): with TOOL_TEXT a press/release emits textRequested(page, press, release); a drag that
  starts on a note previews the moved box (the window decides: add, edit or move).
- Select and hand tools (session 12.5): TOOL_SELECT (the default) drags a text selection that stays on screen
  until the next click; selected_text()/copy_selection() give its text (Ctrl+C). TOOL_HAND drags the page around.
- Capture tool (session 18): TOOL_CAPTURE drags a rectangle on one page, captureRequested(page, start, end).
- Form fields (session 19.6, ui/form_tool.py): filled in with the select and hand tools, formFilled(page, idx, value).
- Pen (session 19): TOOL_PEN collects the points of a drag (_stroke) and emits inkRequested(page, points). Finished
  strokes stay in _fresh and are drawn over the old page image until the new render arrives, so nothing flickers.
- Stamp tool (session 19): TOOL_STAMP, see ui/stamp_tool.py.
- Links (session 19): with the select and hand tools a link shows a pointing hand and a tooltip; a click (press and
  release without moving) emits linkClicked(page, link), a drag from a link selects text or pans as usual.
- Single-page view: only one page is laid out, but the vertical scroll bar covers the whole document (SingleScroll).
  So never use the bar's value as the content offset: _voffset() / _set_voffset() work in every view mode.
"""
from __future__ import annotations

import html
import math
import time
from collections import OrderedDict

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QToolTip

from core import links
from core.i18n import tr
from core.layout import MODE_CONTINUOUS, MODE_SINGLE, Layout, SingleScroll, fit_zoom, make_rows
from core.search import SearchState
from ui.form_tool import FormToolMixin
from ui.stamp_tool import StampToolMixin

FIT_NONE, FIT_WIDTH, FIT_PAGE = "none", "width", "page"
ZOOM_MIN, ZOOM_MAX = 0.1, 6.4
ZOOM_STEPS = (0.1, 0.25, 0.33, 0.5, 0.67, 0.75, 0.9, 1.0, 1.1, 1.25, 1.5,
              1.75, 2.0, 2.5, 3.0, 4.0, 5.0, 6.4)
MARGIN, GAP = 12, 8
PREFETCH_ROWS = 2
BG = QColor(0x52, 0x56, 0x59)
# Night mode: pages are drawn with "difference" against this gray, so white paper becomes #1f1f1f and black text
# #e0e0e0 (softer than a full inversion). Display only: the cache, saving and printing keep the real colors.
NIGHT = QColor(0xE0, 0xE0, 0xE0)
HIT = QColor(255, 220, 0, 90)          # search match
HIT_CUR = QColor(255, 120, 0, 130)     # current match
TOOL_SELECT, TOOL_HAND, TOOL_HIGHLIGHT, TOOL_TEXT = "select", "hand", "highlight", "text"
TOOL_CAPTURE = "capture"
TOOL_PEN = "pen"
TOOL_STAMP = "stamp"
PEN_STEP = 3       # pixels between the points kept of a pen stroke (closer ones only follow the pixel grid)
LINK_TOOLS = (TOOL_SELECT, TOOL_HAND)
CLICK_MOVE = 4     # pixels: moving further than this from the press is a drag, not a click on a link
CAPTURE = QColor(0, 120, 215)
SELECTION = QColor(0, 120, 215, 70)    # text selection of the select tool
ACTIVE_BUDGET = 192 * 1024 * 1024
MAX_PIXELS = 40_100_000              # PdfDocument.render() makes no larger image (plus rounding)
INACTIVE_BUDGET = 16 * 1024 * 1024   # inactive tab: keep only a few recently viewed pages (instant switch)


class PixmapCache:
    """(page, zoom_key) -> QImage. Drops the oldest entries when over the byte budget."""

    def __init__(self, budget_bytes: int):
        self._budget = budget_bytes
        self._reserved = 0
        self._used = 0
        self._items: OrderedDict[tuple[int, int], QImage] = OrderedDict()

    def __len__(self):
        return len(self._items)

    @property
    def used(self) -> int:
        return self._used

    def get(self, key):
        img = self._items.get(key)
        if img is not None:
            self._items.move_to_end(key)
        return img

    def best(self, page: int):
        """The largest image of the same page at another zoom (for temporary display)."""
        cands = [img for (p, _), img in self._items.items() if p == page]
        return max(cands, key=lambda img: img.width(), default=None)

    def put(self, key, img) -> None:
        old = self._items.pop(key, None)
        if old is not None:
            self._used -= self._size(old)
        self._items[key] = img
        self._used += self._size(img)
        self._trim()

    def set_budget(self, budget_bytes: int) -> None:
        """Change the budget. Unlike put, even the last image is dropped if it exceeds the budget (inactive tab memory cap)."""
        self._budget = budget_bytes
        self._trim(keep=0)

    @property
    def budget(self) -> int:
        return self._budget

    def reserve(self, size: int) -> None:
        """Room the pages on screen need, even if that is more than the budget: dropping one of them would only
        have it rendered again at once, forever."""
        self._reserved = size

    def _trim(self, keep: int = 1) -> None:
        while self._used > max(self._budget, self._reserved) and len(self._items) > keep:
            _, dropped = self._items.popitem(last=False)
            self._used -= self._size(dropped)

    def drop_page(self, page: int) -> None:
        for key in [k for k in self._items if k[0] == page]:
            self._used -= self._size(self._items.pop(key))

    def clear(self) -> None:
        self._items.clear()
        self._used = 0

    @staticmethod
    def _size(img) -> int:
        return img.width() * img.height() * 4


class PageView(FormToolMixin, StampToolMixin, QAbstractScrollArea):
    pageChanged = Signal(int)      # from 0
    zoomChanged = Signal(float)    # 1.0 = 100%
    fitModeChanged = Signal(str)
    inkRequested = Signal(int, object)                # page, points of a pen stroke (display points)
    stampRequested = Signal(int, object)             # page, where to put a new stamp (display point)
    stampChanged = Signal(int, int, object, bool)    # page, annotation index, new display rect, resized
    stampDeleteRequested = Signal(int, int)          # page, annotation index
    highlightRequested = Signal(int, object, object)   # page, drag start, drag end (display points)
    textRequested = Signal(int, object, object)        # page, press, release (display points)
    captureRequested = Signal(int, object, object)     # page, drag start, drag end (display points)
    contextRequested = Signal(int, object, QPoint)     # page, point (display points), global position
    formFilled = Signal(int, int, object)      # page, field (position among the widgets), new value
    formTyped = Signal()           # the open editor of a field changed or closed (see form_changed())
    linkClicked = Signal(int, object)   # page, core.links.Link
    pressed = Signal()             # any mouse press on the page area (Select All: the page view is in use again)

    def __init__(self, worker, parent=None):
        super().__init__(parent)
        self._worker = worker
        worker.rendered.connect(self._on_rendered)
        self._doc = None
        self._sizes: list[tuple[float, float]] = []
        self._rows: list[list[int]] = []
        self._row_of: dict[int, int] = {}
        self._page = 0
        self._zoom = 1.0
        self._fit = FIT_WIDTH
        self._mode = MODE_CONTINUOUS
        self._cover = True
        self._lay_cache: Layout | None = None
        self._cache = PixmapCache(ACTIVE_BUDGET)
        self._gen = -1             # worker generation while active, -1 when inactive
        self._wanted: list[int] = []
        self._request_timer = QTimer(self, singleShot=True, timeout=self._send_requests)
        self._zoom_time = 0.0
        self._tracking = True      # update the current page from the scroll position
        self._offset = 0           # single-page view: scroll offset within the page
        self._scroll_cache = None  # single-page view: (key, SingleScroll)
        self._wheeling = False     # a wheel event is being passed on to the scroll bar
        self._edge_acc = 0         # single-page view: accumulate wheel at the page edge to decide on turning
        self.search_state = SearchState()   # per-tab search state (managed by SearchBar)
        self._tool = TOOL_SELECT
        self._night = False
        self._selection = None     # select tool: (page, start, end, display rects) after a drag
        self._all: dict[int, list] | None = None   # Select All: page -> display rects (filled while painting)
        self._link_press = None    # (press position, (page, link)) until released or dragged away
        self._pan = None           # hand tool: (press position, horizontal value, vertical value)
        self._tool_color = QColor(255, 235, 60)
        self._drag = None          # (page, start point) while dragging with the highlighter
        self._preview: list[tuple[float, float, float, float]] = []   # display rects of the drag selection
        self._note_start = self._note_box = None   # text tool: display box of the dragged note, moved box
        self._captured = None      # (page, box) of a capture while its menu is open
        self._tool_width = 1.0     # pen width (points)
        self._tool_cursor = None   # the tool's own cursor (pen), None = a standard shape
        self._stroke: list[tuple[float, float]] = []    # pen stroke being drawn on page _drag[0]
        self._fresh: dict[int, list] = {}     # page -> [(points, color, width)] strokes its image doesn't show yet
        self._stale: dict[int, QImage] = {}   # page -> outdated image shown until the new render arrives
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.viewport().setAutoFillBackground(False)
        self.viewport().setMouseTracking(True)      # pointing hand over links
        bar = self.verticalScrollBar()
        bar.actionTriggered.connect(self._on_bar_action)
        bar.sliderReleased.connect(self._on_bar_released)
        bar.installEventFilter(self)

    # ---------------- Public API ----------------
    def set_document(self, doc) -> None:
        self._reset_form()
        self._doc = doc
        self._selection = self._all = None
        self._cancel_drag()
        self._sizes = doc.page_sizes() if doc else []
        self._page = self._offset = 0
        self._cache.clear()
        self._stale.clear()
        self._fresh.clear()
        self._wanted = []
        self._rebuild_rows()
        self._apply_fit()
        self._update_scrollbars()
        self.verticalScrollBar().setValue(0)
        self.horizontalScrollBar().setValue(0)
        self.viewport().update()
        self.pageChanged.emit(self._page)
        self.zoomChanged.emit(self._zoom)

    def document(self):
        return self._doc

    def reload_document(self, page: int | None = None) -> None:
        """After the document is edited or saved: rebuild page sizes, layout and cache, then go to page.
        Zoom, fit and view mode are kept (the cache is keyed by page number, so it is cleared entirely)."""
        if not self._doc:
            return
        self._reset_form()
        self._sizes = self._doc.page_sizes()
        self._selection = self._all = None     # page numbers may have changed
        self._picked = None
        self._cancel_drag()
        self._cache.clear()
        self._stale.clear()
        self._fresh.clear()
        self._wanted = []
        self._page = max(0, min(self._page if page is None else page, self.page_count() - 1))
        self._rebuild_rows()
        self._apply_fit()
        self.go_to(self._page, force=True)

    def invalidate_pages(self, pages) -> None:
        """The content of pages changed but not their size (annotations): re-render, keep showing the old image meanwhile."""
        zkey = self._zoom_key()
        for p in pages:
            self._fresh.pop(p, None)
            old = self._cache.get((p, zkey)) or self._cache.best(p)
            self._cache.drop_page(p)
            if old is not None:
                self._stale[p] = old
        self.viewport().update()

    def _cancel_drag(self) -> None:
        """Forget a text/note drag in progress (its page changed or left the layout)."""
        self._drag, self._preview, self._note_box, self._note_start = None, [], None, None
        self._stroke, self._link_press, self._form_press = [], None, None
        self._stamp_drag = self._stamp_box = None

    def set_night(self, on: bool) -> None:
        self._night = bool(on)
        self.viewport().update()

    def night(self) -> bool:
        return self._night

    def set_tool(self, tool: str, color: QColor | None = None, width: float = 1.0, cursor=None) -> None:
        """cursor: a QCursor to use instead of the tool's usual shape."""
        self.finish_form()
        self._form_focus = self._form_press = None
        self._tool_cursor = cursor
        self._picked = None
        self._tool = tool
        if color is not None:
            self._tool_color = QColor(color)
        self._tool_width = width
        self._cancel_drag()
        self._selection = self._pan = self._all = self._link_press = None
        self._set_tool_cursor()
        self.viewport().update()

    def _fills_forms(self) -> bool:
        return self._doc is not None and self._tool in LINK_TOOLS

    def _set_tool_cursor(self) -> None:
        if self._tool_cursor is not None:
            self.viewport().setCursor(self._tool_cursor)
            return
        shape = {TOOL_SELECT: Qt.CursorShape.IBeamCursor, TOOL_HAND: Qt.CursorShape.OpenHandCursor,
                 TOOL_HIGHLIGHT: Qt.CursorShape.IBeamCursor, TOOL_TEXT: Qt.CursorShape.CrossCursor,
                 TOOL_CAPTURE: Qt.CursorShape.CrossCursor, TOOL_PEN: Qt.CursorShape.CrossCursor,
                 TOOL_STAMP: Qt.CursorShape.CrossCursor}
        self.viewport().setCursor(shape.get(self._tool, Qt.CursorShape.ArrowCursor))

    def link_at(self, pos: QPointF):
        """(page, link) under a widget position, None without a link or with a tool that doesn't follow links."""
        hit = self.page_at(pos) if self._tool in LINK_TOOLS else None
        link = self._doc.link_at(*hit) if hit else None
        return (hit[0], link) if link else None

    def _link_tip(self, page: int, link) -> str:
        t = self._doc.link_target(page, link)
        if t.kind == links.PAGE:
            return tr("link.page", n=t.page + 1)
        if t.kind == links.WEB:
            return t.address if len(t.address) <= 200 else t.address[:200] + "…"
        return tr("status.link_gone" if t.kind == links.GONE else "status.link_blocked")

    def tool(self) -> str:
        return self._tool

    def select_all(self) -> None:
        """Select the text of every page (shown on the pages in view; Copy takes the whole document)."""
        if self._doc:
            self._cancel_drag()
            self._selection, self._all = None, {}
            self.viewport().update()

    def has_selection(self) -> bool:
        return self._all is not None or self._selection is not None

    def selected_text(self) -> str:
        if not self._doc:
            return ""
        if self._all is not None:
            return "\n".join(self._doc.page_text(i).rstrip("\n") for i in range(self.page_count()))
        if self._selection is None:
            return ""
        page, a, b, _ = self._selection
        return self._doc.selected_text(page, a, b)

    def copy_selection(self) -> bool:
        """Put the selected text on the clipboard. False if nothing is selected."""
        text = self.selected_text()
        if text:
            QApplication.clipboard().setText(text)
        return bool(text)

    def page_at(self, pos: QPointF, page: int | None = None):
        """Widget position -> (page, (x, y) in display points). With page given, the point is clamped onto it."""
        if not self._doc:
            return None
        lay = self._lay()
        ox, oy = self._origin()
        cx = pos.x() + self.horizontalScrollBar().value() - ox
        cy = pos.y() + self._voffset() - oy
        cands = [page] if page is not None else lay.pages_in(lay.visible_rows(cy, cy))
        for i in cands:
            if i not in lay.rects:
                continue
            x, y, w, h = lay.rects[i]
            if page is None and not (x <= cx <= x + w and y <= cy <= y + h):
                continue
            s = w / self._sizes[i][0]
            px = min(max(cx - x, 0.0), w) / s
            py = min(max(cy - y, 0.0), h) / s
            return i, (px, py)
        return None

    def set_active(self, gen: int | None) -> None:
        """gen: the worker generation for this document (return value of worker.set_document). None -> inactive."""
        if gen is None:
            self.finish_form()
            self._drop_ghost()
            self._gen = -1
            self._request_timer.stop()
            self._cache.reserve(0)
            self._wanted = []
            self._cache.set_budget(INACTIVE_BUDGET)
        else:
            self._gen = gen
            self._cache.set_budget(ACTIVE_BUDGET)
            self.viewport().update()

    def is_active(self) -> bool:
        return self._gen >= 0

    def dispose(self) -> None:
        """When closing the tab: disconnect from the worker and clear the cache (the caller closes the document)."""
        self._reset_form()
        self.set_active(None)
        self._cache.clear()
        try:
            self._worker.rendered.disconnect(self._on_rendered)
        except (RuntimeError, TypeError):
            pass
        self._doc = None

    def page(self) -> int:
        return self._page

    def page_count(self) -> int:
        return len(self._sizes)

    def zoom(self) -> float:
        return self._zoom

    def fit_mode(self) -> str:
        return self._fit

    def view_mode(self) -> str:
        return self._mode

    def cover(self) -> bool:
        return self._cover

    def set_view_mode(self, mode: str, cover: bool | None = None) -> None:
        self._mode = mode
        if cover is not None:
            self._cover = cover
        if not self._doc:
            return
        self._rebuild_rows()
        self._apply_fit()
        self.go_to(self._page, force=True)

    def go_to(self, index: int, at_bottom: bool = False, force: bool = False) -> None:
        if not self._doc:
            return
        index = max(0, min(index, self.page_count() - 1))
        if index == self._page and not force and self._mode == MODE_SINGLE:
            return
        self._page = index
        self._edge_acc = 0
        self._tracking = False
        if self._mode == MODE_SINGLE:
            self._lay_cache = None
            self._apply_fit()  # pages may differ in size
            self._update_scrollbars()
            self._set_voffset(self._voffset_max() if at_bottom else 0)
        else:
            self._update_scrollbars()
            y = self._lay().rects[index][1]
            self.verticalScrollBar().setValue(round(y - MARGIN))
        self._tracking = True
        self.viewport().update()
        self.pageChanged.emit(self._page)

    def next_page(self) -> None:
        r = self._row_of.get(self._page, 0) + 1
        if r < len(self._rows):
            self.go_to(self._rows[r][0])

    def prev_page(self) -> None:
        if not self._rows:
            return
        r = self._row_of[self._page]
        if self._page != self._rows[r][0]:
            self.go_to(self._rows[r][0])   # right page in two-page view -> left page of the same row
        elif r > 0:
            self.go_to(self._rows[r - 1][0])

    def set_fit_mode(self, mode: str) -> None:
        self._fit = mode
        self._keep_top(self._apply_fit)
        self.viewport().update()
        self.fitModeChanged.emit(mode)

    def set_zoom(self, zoom: float, anchor: QPointF | None = None) -> None:
        """Change the zoom, scrolling so the content under anchor (viewport coordinates) stays in place."""
        zoom = max(ZOOM_MIN, min(ZOOM_MAX, zoom))
        if self._fit != FIT_NONE:
            self._fit = FIT_NONE
            self.fitModeChanged.emit(FIT_NONE)
        if abs(zoom - self._zoom) < 1e-4 or not self._doc:
            self._zoom = zoom
            self._lay_cache = None
            if self._doc and self._mode == MODE_SINGLE:    # the other pages no longer count at their fitted zoom
                self._update_scrollbars()
                self._set_voffset(self._offset)
            self.zoomChanged.emit(zoom)
            return
        vp = self.viewport().rect()
        if anchor is None:
            anchor = QPointF(vp.width() / 2, vp.height() / 2)
        info = self._anchor_info(anchor)
        self._set_zoom_value(zoom)
        self._update_scrollbars()
        self._restore_anchor(info, anchor)
        self.viewport().update()

    def zoom_in(self) -> None:
        self.set_zoom(next((z for z in ZOOM_STEPS if z > self._zoom * 1.01), ZOOM_MAX))

    def zoom_out(self) -> None:
        self.set_zoom(next((z for z in reversed(ZOOM_STEPS) if z < self._zoom / 1.01), ZOOM_MIN))

    # ---------------- Search ----------------
    def update_search(self) -> None:
        """Redraw highlights after search_state changed."""
        self.viewport().update()

    def show_match(self, m) -> None:
        """Scroll so that match m (core.search.Match) is visible."""
        if not self._doc or m is None or not 0 <= m.page < self.page_count():
            return
        if self._mode == MODE_SINGLE and m.page != self._page:
            self.go_to(m.page)
        r = self._match_rect(m.page, m.rect)
        ox, oy = self._origin()
        vp = self.viewport()
        h = self.horizontalScrollBar()
        sx, sy = h.value() - ox, self._voffset() - oy
        if r.top() < sy or r.bottom() > sy + vp.height():
            self._set_voffset(round(r.center().y() + oy - vp.height() / 3))
        if r.left() < sx or r.right() > sx + vp.width():
            h.setValue(round(r.center().x() + ox - vp.width() / 2))
        if self._mode != MODE_SINGLE and self._page != m.page:
            row = self._row_of.get(m.page)
            if row != self._row_of.get(self._page):
                self._page = self._rows[row][0]
                self.pageChanged.emit(self._page)
        self.viewport().update()

    def show_point(self, page: int, pt=None) -> None:
        """Go to page with the display point pt at the top of the view (None: the top of the page)."""
        self.go_to(page, force=True)
        if not self._doc or pt is None:
            return
        r = self._match_rect(page, (*pt, *pt))
        ox, oy = self._origin()
        self._set_voffset(round(r.y() + oy - MARGIN))
        h = self.horizontalScrollBar()
        if not h.value() - ox <= r.x() <= h.value() - ox + self.viewport().width():
            h.setValue(round(r.x() + ox - MARGIN))

    def _match_rect(self, page: int, rect) -> QRectF:
        """Page coordinates (points) -> content coordinates."""
        x, y, w, h = self._lay().rects[page]
        s = w / self._sizes[page][0]
        x0, y0, x1, y1 = rect
        return QRectF(x + x0 * s, y + y0 * s, (x1 - x0) * s, (y1 - y0) * s)

    def cache_bytes(self) -> int:
        return self._cache.used

    # ---------------- Layout ----------------
    def _rebuild_rows(self) -> None:
        self._rows = make_rows(self.page_count(), self._mode, self._cover)
        self._row_of = {p: r for r, row in enumerate(self._rows) for p in row}
        self._lay_cache = self._scroll_cache = None

    def _lay(self) -> Layout:
        if self._lay_cache is None:
            rows = self._rows
            if self._mode == MODE_SINGLE:
                rows = [self._rows[self._row_of[self._page]]]
            self._lay_cache = Layout(self._sizes, rows, self._zoom, MARGIN, GAP)
        return self._lay_cache

    def _origin(self) -> tuple[float, float]:
        """Centering offset when the content is smaller than the viewport."""
        if not self._doc:
            return 0.0, 0.0
        lay = self._lay()
        vp = self.viewport()
        return max(0.0, (vp.width() - lay.width) / 2), max(0.0, (vp.height() - lay.height) / 2)

    def _set_zoom_value(self, z: float) -> None:
        self._zoom = z
        self._drop_ghost()
        self._lay_cache = None
        self._zoom_time = time.monotonic()
        self.zoomChanged.emit(z)

    def _apply_fit(self) -> None:
        if not self._doc or self._fit == FIT_NONE:
            return
        row = self._rows[self._row_of[self._page]]
        vp = self.viewport()
        z = fit_zoom(self._sizes, row, vp.width(), vp.height(), self._fit, MARGIN, GAP)
        z = max(ZOOM_MIN, min(ZOOM_MAX, z))
        if abs(z - self._zoom) > 1e-4:
            self._set_zoom_value(z)

    def _scroll(self) -> SingleScroll:
        """Single-page view: where each page sits on the scroll bar. With a fit mode every page counts at its own
        fitted zoom, so the positions don't move when a page of another size is shown."""
        vp = self.viewport()
        fit = self._fit != FIT_NONE
        key = (self._fit, 0 if fit else self._zoom, vp.width(), vp.height())
        if self._scroll_cache is None or self._scroll_cache[0] != key:
            zooms = {}             # most documents have only a few page sizes
            if fit:
                for size in set(self._sizes):
                    z = fit_zoom([size], [0], vp.width(), vp.height(), self._fit, MARGIN, GAP)
                    zooms[size] = max(ZOOM_MIN, min(ZOOM_MAX, z))
            heights = [s[1] * zooms.get(s, self._zoom) + 2 * MARGIN for s in self._sizes]
            self._scroll_cache = (key, SingleScroll(heights, max(1, vp.height())))
        return self._scroll_cache[1]

    def _voffset(self) -> int:
        """Vertical scroll offset in the laid out content (single-page view: within the page)."""
        return self._offset if self._mode == MODE_SINGLE else self.verticalScrollBar().value()

    def _voffset_max(self) -> int:
        if self._mode == MODE_SINGLE and self._doc:
            return self._scroll().maxes[self._page]
        return self.verticalScrollBar().maximum()

    def _set_voffset(self, y: int) -> None:
        """Scroll to y; the single-page view stays on its page."""
        if self._mode != MODE_SINGLE or not self._doc:
            self.verticalScrollBar().setValue(y)
            return
        self._offset = max(0, min(y, self._voffset_max()))
        tracking, self._tracking = self._tracking, False
        self.verticalScrollBar().setValue(self._scroll().starts[self._page] + self._offset)
        self._tracking = tracking
        self.viewport().update()

    def _on_bar_action(self, action: int) -> None:
        """Single-page view: arrow and page steps stop at the page's edge first, the next one turns the page."""
        if self._mode != MODE_SINGLE or not self._doc:
            return
        v = self.verticalScrollBar()
        act = v.SliderAction
        step = {act.SliderSingleStepAdd.value: v.singleStep(), act.SliderSingleStepSub.value: -v.singleStep(),
                act.SliderPageStepAdd.value: v.pageStep(), act.SliderPageStepSub.value: -v.pageStep()}.get(action)
        if step is None:           # dragging the slider: _track_page() finds the page
            return
        s, page, off = self._scroll(), self._page, self._offset
        if step > 0 and off >= s.maxes[page] and page + 1 < len(s.starts):
            page, off = page + 1, 0
        elif step < 0 and off <= 0 and page > 0:
            page, off = page - 1, s.maxes[page - 1]
        else:
            off = max(0, min(off + step, s.maxes[page]))
        v.setSliderPosition(s.starts[page] + off)

    def _on_bar_released(self) -> None:
        if self._mode == MODE_SINGLE:
            self._set_voffset(self._offset)    # released between two pages: move the slider to the page shown

    def _update_scrollbars(self) -> None:
        h, v = self.horizontalScrollBar(), self.verticalScrollBar()
        vp = self.viewport()
        if not self._doc:
            h.setRange(0, 0)
            v.setRange(0, 0)
            return
        lay = self._lay()
        h.setRange(0, max(0, round(lay.width - vp.width())))
        tracking, self._tracking = self._tracking, self._tracking and self._mode != MODE_SINGLE
        v.setRange(0, self._scroll().maximum if self._mode == MODE_SINGLE
                   else max(0, round(lay.height - vp.height())))
        self._tracking = tracking
        h.setPageStep(vp.width())
        v.setPageStep(vp.height())
        h.setSingleStep(40)
        v.setSingleStep(40)

    def _anchor_info(self, pt: QPointF):
        """(page, relative x, relative y within the page) under viewport point pt."""
        lay = self._lay()
        ox, oy = self._origin()
        cx = pt.x() + self.horizontalScrollBar().value() - ox
        cy = pt.y() + self._voffset() - oy
        row = lay.rows[lay.row_at(cy)]
        page = min(row, key=lambda p: abs(lay.rects[p][0] + lay.rects[p][2] / 2 - cx))
        x, y, w, h = lay.rects[page]
        return page, (cx - x) / w, (cy - y) / h

    def _restore_anchor(self, info, pt: QPointF) -> None:
        page, fx, fy = info
        lay = self._lay()
        if page not in lay.rects:
            return
        x, y, w, h = lay.rects[page]
        ox, oy = self._origin()
        self.horizontalScrollBar().setValue(round(x + fx * w + ox - pt.x()))
        self._set_voffset(round(y + fy * h + oy - pt.y()))

    def _keep_top(self, change) -> None:
        """Keep the content at the top of the view across change() (zoom or size change)."""
        if not self._doc:
            change()
            return
        pt = QPointF(self.viewport().width() / 2, 0)
        info = self._anchor_info(pt)
        change()
        self._update_scrollbars()
        self._tracking = self._mode != MODE_SINGLE
        self._restore_anchor(info, pt)
        self._tracking = True

    def _track_page(self) -> None:
        """Compute the current page (single-page view: and the offset within it) from the scroll position."""
        if not self._doc or not self._tracking:
            return
        if self._mode == MODE_SINGLE:
            page, self._offset = self._scroll().at(self.verticalScrollBar().value())
            if page != self._page:
                self._page = page
                self._edge_acc = 0
                self._lay_cache = None
                self._tracking = False
                self._apply_fit()          # pages may differ in size
                self._update_scrollbars()
                self._tracking = True
                self.pageChanged.emit(page)
            return
        lay = self._lay()
        v = self.verticalScrollBar()
        if v.maximum() > 0 and v.value() >= v.maximum():
            r = len(lay.rows) - 1
        else:
            r = lay.row_at(v.value() - self._origin()[1] + self.viewport().height() * 0.4)
        page = lay.rows[r][0]
        if self._row_of.get(self._page) == r:
            return  # same row (including the right page in two-page view): keep it
        self._page = page
        self.pageChanged.emit(page)

    # ---------------- Rendering ----------------
    def _zoom_key(self) -> int:
        return round(self._zoom * self.devicePixelRatioF() * 1000)

    def _image_bytes(self, page: int) -> int:
        """Cache size of page at the current zoom (at most: render() shrinks huge images)."""
        w, h = self._sizes[page]
        s = self._zoom * self.devicePixelRatioF()
        return min((int(w * s) + 2) * (int(h * s) + 2), MAX_PIXELS) * 4

    def _prefetch(self, around, shown) -> list[int]:
        """The pages of around worth rendering ahead, nearest first: only as many as fit the cache together with the
        pages on screen. More would push each other out and be rendered again and again."""
        used = sum(self._image_bytes(i) for i in shown)
        self._cache.reserve(used)
        lo, hi = min(shown, default=self._page), max(shown, default=self._page)
        out = []
        for i in sorted((i for i in around if 0 <= i < self.page_count() and i not in shown),
                        key=lambda i: (lo - i if i < lo else i - hi, i < lo)):
            used += self._image_bytes(i)
            if used > self._cache.budget:
                break
            out.append(i)
        return out

    def _send_requests(self) -> None:
        if not self._doc or self._gen < 0:
            return
        scale = self._zoom * self.devicePixelRatioF()
        key = self._zoom_key()
        self._worker.request("page", [(p, scale, key) for p in self._wanted])

    def _on_rendered(self, gen, kind, page, key, img) -> None:
        if kind != "page" or gen != self._gen or not self._doc:
            return
        img.setDevicePixelRatio(self.devicePixelRatioF())
        self._cache.put((page, key), img)
        self._stale.pop(page, None)
        self._fresh.pop(page, None)
        if key == self._zoom_key():
            self._drop_ghost(page)
            self.viewport().update()

    # ---------------- Events ----------------
    def paintEvent(self, event) -> None:
        p = QPainter(self.viewport())
        p.fillRect(event.rect(), BG)
        if not self._doc:
            p.setPen(QColor(220, 220, 220))
            p.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter,
                       tr("empty.hint"))
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        lay = self._lay()
        ox, oy = self._origin()
        sx = self.horizontalScrollBar().value() - ox
        sy = self._voffset() - oy
        vh = self.viewport().height()
        visible = QRectF(event.rect())
        zkey = self._zoom_key()
        missing: list[int] = []
        shown = set(lay.pages_in(lay.visible_rows(sy, sy + vh)))
        p.setPen(QPen(QColor(0, 0, 0, 90), 1))
        for index in shown:
            x, y, w, h = lay.rects[index]
            rect = QRectF(x - sx, y - sy, w, h)
            img = self._cache.get((index, zkey))
            if img is None:
                missing.append(index)
                img = self._stale.get(index) or self._cache.best(index)
            if not rect.intersects(visible):
                continue
            if img is not None:
                p.drawImage(rect, img, QRectF(img.rect()))
            else:
                p.fillRect(rect, Qt.GlobalColor.white)
            self._paint_strokes(p, index, rect)
            if not self._night:
                self._paint_fields(p, index)
            if self._night:
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Difference)
                p.fillRect(rect, NIGHT)
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                self._paint_fields(p, index)
            p.drawRect(rect.adjusted(-0.5, -0.5, 0.5, 0.5))
        self._paint_hits(p, shown, sx, sy)
        self._paint_stamp_frame(p)
        if self._drag and self._note_box:
            box = self._match_rect(self._drag[0], self._note_box).translated(-sx, -sy)
            capture = self._tool == TOOL_CAPTURE
            if capture:
                p.fillRect(box, SELECTION)
            p.setPen(QPen(CAPTURE if capture else self._tool_color, 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(box)
        if self._captured and self._captured[0] in shown:
            box = self._match_rect(*self._captured).translated(-sx, -sy)
            p.fillRect(box, SELECTION)
            p.setPen(QPen(CAPTURE, 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(box)
        if self._drag and self._preview:
            c = QColor(self._tool_color)
            c.setAlpha(110)
            if self._tool == TOOL_SELECT:
                c = SELECTION
            for rect in self._preview:
                p.fillRect(self._match_rect(self._drag[0], rect).translated(-sx, -sy), c)
        elif self._selection:
            for rect in self._selection[3]:
                p.fillRect(self._match_rect(self._selection[0], rect).translated(-sx, -sy), SELECTION)
        elif self._all is not None:
            for index in shown:
                if index not in self._all:
                    self._all[index] = self._doc.all_text_rects(index)
                for rect in self._all[index]:
                    p.fillRect(self._match_rect(index, rect).translated(-sx, -sy), SELECTION)
        p.end()
        if self._editor is not None:           # scrolled or zoomed: not while painting
            QTimer.singleShot(0, self._place_editor)
        # pre-render a margin before and after
        if self._mode == MODE_SINGLE:
            around = [self._page + 1, self._page - 1]
        else:
            around = lay.pages_in(lay.visible_rows(sy, sy + vh, PREFETCH_ROWS))
        pre = [i for i in self._prefetch(around, shown) if self._cache.get((i, zkey)) is None]
        self._wanted = sorted(missing) + pre
        # right after zooming wait a moment, otherwise request immediately
        zooming = time.monotonic() - self._zoom_time < 0.15
        self._request_timer.start(150 if zooming else 0)

    def _paint_hits(self, p: QPainter, shown, sx: float, sy: float) -> None:
        st = self.search_state
        if not st.pages:
            return
        cur = st.current()
        p.setPen(Qt.PenStyle.NoPen)
        for index in shown:
            for rect in st.pages.get(index, ()):
                is_cur = cur is not None and cur.page == index and cur.rect == rect
                p.fillRect(self._match_rect(index, rect).translated(-sx, -sy),
                           HIT_CUR if is_cur else HIT)

    def _paint_strokes(self, p: QPainter, index: int, rect: QRectF) -> None:
        """The pen stroke being drawn and those the page's image doesn't show yet (before night mode inverts)."""
        strokes = list(self._fresh.get(index, ()))
        if self._stroke and self._drag and self._drag[0] == index:
            strokes.append((self._stroke, self._tool_color, self._tool_width))
        if not strokes:
            return
        s = rect.width() / self._sizes[index][0]
        p.save()
        p.setClipRect(rect)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for points, color, width in strokes:
            p.setPen(QPen(color, width * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            line = [QPointF(rect.x() + x * s, rect.y() + y * s) for x, y in points]
            p.drawPolyline(line) if len(line) > 1 else p.drawPoint(line[0])
        p.restore()

    def _extend_stroke(self, page: int, pt) -> None:
        """Follow the mouse: the last point moves along until it is PEN_STEP away from the one before."""
        s = self._lay().rects[page][2] / self._sizes[page][0]
        line = self._stroke
        if len(line) > 1 and math.hypot(pt[0] - line[-2][0], pt[1] - line[-2][1]) * s < PEN_STEP:
            line[-1] = pt
        elif pt != line[-1]:
            line.append(pt)

    def _finish_stroke(self, page: int) -> None:
        stroke = (self._stroke, QColor(self._tool_color), self._tool_width)
        waiting = self._fresh.get(page, [])
        self._cancel_drag()
        self.inkRequested.emit(page, stroke[0])        # the window adds it -> invalidate_pages()
        self._fresh[page] = waiting + [stroke]
        self.viewport().update()

    def mousePressEvent(self, event) -> None:
        self.pressed.emit()
        left = event.button() == Qt.MouseButton.LeftButton
        if left:
            self.finish_form()
            self._form_focus = None
        field = self.form_at(event.position()) if left else None
        self._form_press = (event.position(), field[0], field[1].idx) if field else None
        link = self.link_at(event.position()) if left and not field else None
        self._link_press = (event.position(), link) if link else None
        if self._tool == TOOL_STAMP and left and self._doc:
            event.accept()
            self._stamp_press(event.position())
            return
        if self._tool == TOOL_HAND and left and self._doc:
            self._pan = (event.position(), self.horizontalScrollBar().value(), self._voffset())
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if self._tool == TOOL_SELECT and left and (self._selection is not None or self._all is not None):
            self._selection = self._all = None
            self.viewport().update()
        if self._tool in (TOOL_SELECT, TOOL_HIGHLIGHT, TOOL_TEXT, TOOL_CAPTURE, TOOL_PEN) and left and self._doc:
            hit = self.page_at(event.position())
            if hit is not None:
                self._drag, self._preview, self._note_box = hit, [], None
                if self._tool == TOOL_PEN:
                    self._stroke = [hit[1]]
                    self.viewport().update()
                if self._tool == TOOL_TEXT:
                    k = self._doc.annot_at(*hit)
                    if k >= 0 and self._doc.is_note(hit[0], k):
                        self._note_start = self._doc.note_rect(hit[0], k)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._tool == TOOL_STAMP and self._doc:
            event.accept()
            if self._stamp_drag is not None:
                self._stamp_move(event.position())
            elif not event.buttons():
                self._stamp_cursor(event.position())
            return
        press = self._link_press or self._form_press
        if press is not None:
            if (event.position() - press[0]).manhattanLength() <= CLICK_MOVE:
                event.accept()
                return
            self._link_press = self._form_press = None
        if self._pan is not None:
            start, h, v = self._pan
            d = event.position() - start
            self.horizontalScrollBar().setValue(round(h - d.x()))
            self._set_voffset(round(v - d.y()))
            event.accept()
            return
        if self._drag is not None:
            page, a = self._drag
            hit = self.page_at(event.position(), page)
            if hit is None:        # e.g. single-page view turned the page during the drag
                self._cancel_drag()
                self.viewport().update()
                event.accept()
                return
            b = hit[1]
            if self._tool == TOOL_PEN:
                self._extend_stroke(page, b)
            elif self._tool == TOOL_CAPTURE:
                self._note_box = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
            elif self._tool == TOOL_TEXT:
                r = self._note_start
                if r is not None:
                    dx, dy = b[0] - a[0], b[1] - a[1]
                    self._note_box = (r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy)
            else:
                self._preview = self._doc.display_rects(page, self._doc.text_rects(page, a, b))
            self.viewport().update()
            event.accept()
            return
        if not event.buttons():
            if self._hover_cursor(event.position()):
                self._hover = True
            elif self.link_at(event.position()):
                self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
                self._hover = True
            elif self._hover or self.viewport().cursor().shape() == Qt.CursorShape.PointingHandCursor:
                self._set_tool_cursor()
                self._hover = False
        super().mouseMoveEvent(event)

    def viewportEvent(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            hit = self.link_at(QPointF(event.pos()))
            if hit:              # the address comes from the file: never as HTML
                QToolTip.showText(event.globalPos(), f"<qt>{html.escape(self._link_tip(*hit))}</qt>", self.viewport())
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._stamp_drag is not None and event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self._stamp_release(event.position())
            return
        if self._form_press is not None and event.button() == Qt.MouseButton.LeftButton:
            press, self._pan = self._form_press, None
            self._cancel_drag()
            self._set_tool_cursor()
            self._form_press = press
            event.accept()
            self._form_release(event.position())
            return
        if self._link_press is not None and event.button() == Qt.MouseButton.LeftButton:
            hit = self._link_press[1]
            self._pan = None
            self._cancel_drag()
            event.accept()
            if self.link_at(event.position()) == hit:
                self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
                self.linkClicked.emit(*hit)        # last: a dialog may open
            else:
                self._set_tool_cursor()
            return
        if self._pan is not None and event.button() == Qt.MouseButton.LeftButton:
            self._pan = None
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        if self._drag is not None and event.button() == Qt.MouseButton.LeftButton:
            page, a = self._drag
            hit = self.page_at(event.position(), page)
            if self._stroke:
                if hit is not None:
                    self._extend_stroke(page, hit[1])
                    self._finish_stroke(page)
                else:
                    self._cancel_drag()
                event.accept()
                return
            preview = self._preview
            self._cancel_drag()
            self.viewport().update()
            if hit is None:
                event.accept()
                return
            b = hit[1]
            if self._tool == TOOL_SELECT:
                self._selection = (page, a, b, preview) if preview else None
                event.accept()
                return
            event.accept()
            if self._tool == TOOL_CAPTURE:         # the frame stays while the menu asks where the picture goes
                self._captured = (page, (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])))
                try:
                    self.captureRequested.emit(page, a, b)
                finally:
                    self._captured = None
                    self.viewport().update()
                return
            (self.textRequested if self._tool == TOOL_TEXT else self.highlightRequested).emit(page, a, b)
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:
        hit = self.page_at(QPointF(event.pos()))
        if hit is not None:
            self.contextRequested.emit(hit[0], hit[1], event.globalPos())
            event.accept()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        self._drop_ghost()
        if dy or self._mode != MODE_SINGLE:    # zooming moves the horizontal bar before the vertical one is set
            self._track_page()
        self.viewport().update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._keep_top(self._apply_fit)

    def eventFilter(self, obj, event) -> bool:
        """Single-page view: the wheel over the scroll bar works like the wheel over the page. Form fields: the
        keys of the open editor."""
        if obj is self._editor and obj is not None:
            return self._editor_event(event)
        if (event.type() == QEvent.Type.Wheel and not self._wheeling and self._mode == MODE_SINGLE
                and not event.modifiers() and obj is self.verticalScrollBar()):
            self.wheelEvent(event)
            return True
        return super().eventFilter(obj, event)

    def wheelEvent(self, event) -> None:
        dy = event.angleDelta().y()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if dy:
                self.set_zoom(self._zoom * (1.15 ** (dy / 120)), event.position())
            event.accept()
            return
        if (not self._doc or self._mode != MODE_SINGLE
                or event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            super().wheelEvent(event)
            return
        at_end = (dy < 0 and self._offset >= self._voffset_max()) or (dy > 0 and self._offset <= 0)
        if at_end and dy:
            # after reaching the edge, scrolling one more notch (120) or more turns the page (avoids touchpad mishaps)
            self._edge_acc += dy
            if self._edge_acc <= -120:
                self.next_page()
                self._edge_acc = 0
            elif self._edge_acc >= 120:
                if self._page > 0:
                    self.go_to(self._page - 1, at_bottom=True)
                self._edge_acc = 0
            event.accept()
            return
        self._edge_acc = 0
        start = self._scroll().starts[self._page]
        self._tracking, self._wheeling = False, True     # stop at the page's edge
        super().wheelEvent(event)
        self._tracking, self._wheeling = True, False
        self._set_voffset(self.verticalScrollBar().value() - start)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        v = self.verticalScrollBar()
        if not self._doc:
            return super().keyPressEvent(event)
        if self._stamp_key(key) or self._form_key(key):
            event.accept()
            return
        if key in (Qt.Key.Key_PageDown, Qt.Key.Key_Space):
            v.triggerAction(v.SliderAction.SliderPageStepAdd)
        elif key == Qt.Key.Key_PageUp:
            v.triggerAction(v.SliderAction.SliderPageStepSub)
        elif key == Qt.Key.Key_Right and self.horizontalScrollBar().maximum() == 0:
            self.next_page()
        elif key == Qt.Key.Key_Left and self.horizontalScrollBar().maximum() == 0:
            self.prev_page()
        elif key == Qt.Key.Key_Home:
            self.go_to(0, force=True)
        elif key == Qt.Key.Key_End:
            self.go_to(self.page_count() - 1, force=True)
        else:
            super().keyPressEvent(event)
