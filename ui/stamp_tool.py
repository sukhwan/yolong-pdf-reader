"""StampToolMixin for PageView (session 19): the mouse side of the stamp tool (TOOL_STAMP).

One unsaved stamp can be picked (_picked = (page, index in PageRef.annots)); it shows a frame with corner handles.
Dragging it moves it, dragging a handle resizes it (keeping its proportions), Delete removes it, Esc lets go. A click
beside a picked stamp only lets go, so "clicking somewhere to finish" adds nothing; the next click on a free place
asks for a new stamp. The window changes the document (stampRequested / stampChanged / stampDeleteRequested).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen

FRAME = QColor(0, 120, 215)
HANDLE = 8           # pixels: size of a corner handle
GRAB = 8             # pixels: how close to a corner a press takes the handle
MIN_SIDE = 8.0       # points: smallest shorter side
MOVE_MIN = 3         # pixels: less is a click, not a drag


class StampToolMixin:
    _picked: tuple[int, int] | None = None
    _stamp_drag = None       # (press position, rect at the press, corner index or None = move)
    _stamp_box = None        # display rect while dragging

    def picked_stamp(self) -> tuple[int, int] | None:
        """(page, annotation index) of the picked stamp, None if there is none (any more)."""
        if self._picked and not (self._doc and self._doc.is_stamp(*self._picked)):
            self._picked = None
        return self._picked

    def pick_stamp(self, page: int | None, k: int = -1) -> None:
        self._picked = None if page is None else (page, k)
        self._stamp_drag = self._stamp_box = None
        self.viewport().update()

    def _stamp_frame(self) -> QRectF | None:
        """The picked stamp on the widget (while dragging: where it would go)."""
        picked = self.picked_stamp()
        if not picked or picked[0] not in self._lay().rects:
            return None
        ox, oy = self._origin()
        box = self._stamp_box or self._doc.note_rect(*picked)
        return self._match_rect(picked[0], box).translated(ox - self.horizontalScrollBar().value(),
                                                           oy - self._voffset())

    def _corner_at(self, pos: QPointF) -> int | None:
        """Handle under pos: 0 top left, 1 top right, 2 bottom right, 3 bottom left."""
        frame = self._stamp_frame()
        if frame is None:
            return None
        for i, c in enumerate((frame.topLeft(), frame.topRight(), frame.bottomRight(), frame.bottomLeft())):
            if abs(pos.x() - c.x()) <= GRAB and abs(pos.y() - c.y()) <= GRAB:
                return i
        return None

    def _paint_stamp_frame(self, p) -> None:
        frame = self._stamp_frame()
        if frame is None:
            return
        p.setPen(QPen(FRAME, 1, Qt.PenStyle.DashLine if self._stamp_box else Qt.PenStyle.SolidLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(frame)
        p.setPen(QPen(FRAME, 1))
        p.setBrush(QColor("white"))
        for c in (frame.topLeft(), frame.topRight(), frame.bottomRight(), frame.bottomLeft()):
            p.drawRect(QRectF(c.x() - HANDLE / 2, c.y() - HANDLE / 2, HANDLE, HANDLE))

    def _stamp_cursor(self, pos: QPointF) -> None:
        corner = self._corner_at(pos)
        hit = self.page_at(pos)
        if corner is not None:
            shape = Qt.CursorShape.SizeBDiagCursor if corner % 2 else Qt.CursorShape.SizeFDiagCursor
        elif hit and self._doc.stamp_at(*hit) >= 0:
            shape = Qt.CursorShape.SizeAllCursor
        else:                                  # a cross where a click adds a stamp
            shape = Qt.CursorShape.ArrowCursor if self.picked_stamp() else Qt.CursorShape.CrossCursor
        self.viewport().setCursor(shape)

    def _stamp_press(self, pos: QPointF) -> None:
        self.setFocus()                        # Delete and Esc come here
        corner = self._corner_at(pos)
        if corner is None:
            hit = self.page_at(pos)
            if hit is None:
                self.pick_stamp(None)
                return
            k = self._doc.stamp_at(*hit)
            if k < 0:
                if self.picked_stamp():
                    self.pick_stamp(None)
                else:
                    self.stampRequested.emit(*hit)      # the window picks the new one
                self._stamp_cursor(pos)
                return
            self.pick_stamp(hit[0], k)
        self._stamp_drag = (pos, self._doc.note_rect(*self._picked), corner)

    def _stamp_move(self, pos: QPointF) -> None:
        start, rect, corner = self._stamp_drag
        page = self._picked[0]
        a, b = self.page_at(start, page), self.page_at(pos, page)
        if a is None or b is None:             # the page left the layout during the drag
            self.pick_stamp(None)
            return
        if self._stamp_box is None and (pos - start).manhattanLength() < MOVE_MIN:
            return
        if corner is None:
            dx, dy = b[1][0] - a[1][0], b[1][1] - a[1][1]
            self._stamp_box = (rect[0] + dx, rect[1] + dy, rect[2] + dx, rect[3] + dy)
        else:
            self._stamp_box = self._resized(page, rect, corner, b[1])
        self.viewport().update()

    def _resized(self, page: int, rect, corner: int, pt):
        """rect with the corner dragged to pt: the opposite corner stays, the proportions too."""
        x0, y0, x1, y1 = rect
        w, h = x1 - x0, y1 - y0
        left, top = corner in (0, 3), corner in (0, 1)
        fx, fy = (x1 if left else x0), (y1 if top else y0)            # the fixed corner
        pw, ph = self._sizes[page]
        room = min((fx if left else pw - fx) / w, (fy if top else ph - fy) / h)
        scale = max(((fx - pt[0]) if left else (pt[0] - fx)) / w, ((fy - pt[1]) if top else (pt[1] - fy)) / h)
        scale = max(min(scale, max(room, 1.0)), MIN_SIDE / min(w, h))
        w, h = w * scale, h * scale
        x0, y0 = (fx - w if left else fx), (fy - h if top else fy)
        return (x0, y0, x0 + w, y0 + h)

    def _stamp_release(self, pos: QPointF) -> None:
        corner, box = self._stamp_drag[2], self._stamp_box
        self._stamp_drag = self._stamp_box = None
        if box:
            self.stampChanged.emit(*self._picked, box, corner is not None)
        self.viewport().update()

    def event(self, event) -> bool:
        """Delete removes the picked stamp: taken before the window's shortcut for deleting pages sees it."""
        if event.type() == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Delete and self.picked_stamp():
            event.accept()
            return True
        return super().event(event)

    def _stamp_key(self, key) -> bool:
        if not self.picked_stamp():
            return False
        if key == Qt.Key.Key_Delete:
            self.stampDeleteRequested.emit(*self._picked)
        elif key != Qt.Key.Key_Escape:
            return False
        self.pick_stamp(None)
        return True
