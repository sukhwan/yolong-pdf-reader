"""Drawn toolbar icons: view modes (continuous / single page / two pages), zoom in/out (magnifier with +/-)
fit width / fit page (a page with a horizontal / vertical two-headed arrow), the ☰ menu button, slideshow
(a screen with a play triangle), full screen (four corner brackets), recent files (a page with a clock) and Home (a house)."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

from core.layout import MODE_CONTINUOUS, MODE_SINGLE, MODE_TWO

SIZE = 32
LINE = QColor("#222222")
TEXT = QColor("#9a9a9a")


def _page(p: QPainter, rect: QRectF, lines: bool = True) -> None:
    """A page: white sheet with a dark outline and a few grey text lines."""
    p.setPen(QPen(LINE, 1.6))
    p.setBrush(QColor("white"))
    p.drawRect(rect)
    if not lines:
        return
    p.setPen(QPen(TEXT, 1.4))
    y = rect.top() + 4
    while y < rect.bottom() - 3:
        p.drawLine(round(rect.left() + 3), round(y), round(rect.right() - 3), round(y))
        y += 3.5


def mode_icon(mode: str) -> QIcon:
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if mode == MODE_CONTINUOUS:
        # end of the page above, one whole page, start of the page below
        p.setClipRect(QRectF(0, 1, SIZE, SIZE - 2))
        _page(p, QRectF(8.5, -8, 15, 11), lines=False)
        _page(p, QRectF(8.5, 6.5, 15, 19))
        _page(p, QRectF(8.5, 28.5, 15, 11), lines=False)
    elif mode == MODE_TWO:
        _page(p, QRectF(2.5, 6.5, 12.5, 19))
        _page(p, QRectF(17, 6.5, 12.5, 19))
    else:  # MODE_SINGLE
        _page(p, QRectF(8.5, 4.5, 15, 23))
    p.end()
    return QIcon(pm)



def zoom_icon(plus: bool) -> QIcon:
    """A magnifying glass with + (zoom in) or - (zoom out) in the lens."""
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(LINE, 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(20, 20, 28, 28)                                   # handle
    p.setPen(QPen(LINE, 2.2))
    p.setBrush(QColor("white"))
    p.drawEllipse(QRectF(3, 3, 19, 19))                          # lens
    p.setPen(QPen(LINE, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(8, 12.5), QPointF(17, 12.5))
    if plus:
        p.drawLine(QPointF(12.5, 8), QPointF(12.5, 17))
    p.end()
    return QIcon(pm)


def _arrow(p: QPainter, x1: float, y1: float, x2: float, y2: float) -> None:
    """A line from (x1, y1) to (x2, y2) with an arrow head at the end."""
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    dx, dy = (x2 > x1) - (x2 < x1), (y2 > y1) - (y2 < y1)
    a, b = 3.5, 3.5
    if dx:   # horizontal
        p.drawLine(QPointF(x2, y2), QPointF(x2 - dx * a, y2 - b))
        p.drawLine(QPointF(x2, y2), QPointF(x2 - dx * a, y2 + b))
    else:    # vertical
        p.drawLine(QPointF(x2, y2), QPointF(x2 - b, y2 - dy * a))
        p.drawLine(QPointF(x2, y2), QPointF(x2 + b, y2 - dy * a))


def fit_icon(page: bool) -> QIcon:
    """Fit width: a page with a two-headed arrow across it. Fit page: a page with a two-headed arrow from top to bottom (the whole page fits)."""
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if page:
        _page(p, QRectF(6.5, 3.5, 19, 25), lines=False)
        p.setPen(QPen(LINE, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        _arrow(p, 16, 15, 16, 7)
        _arrow(p, 16, 17, 16, 25)
    else:
        _page(p, QRectF(5.5, 3.5, 21, 25), lines=False)
        p.setPen(QPen(LINE, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        _arrow(p, 15, 16, 8.5, 16)
        _arrow(p, 17, 16, 23.5, 16)
    p.end()
    return QIcon(pm)


def menu_icon() -> QIcon:
    """The ☰ menu button: three horizontal bars."""
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(LINE, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for y in (9, 16, 23):
        p.drawLine(QPointF(7, y), QPointF(25, y))
    p.end()
    return QIcon(pm)


def home_icon() -> QIcon:
    """The Home button next to the document tabs: a house."""
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(LINE, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPolyline([QPointF(4, 16), QPointF(16, 5), QPointF(28, 16)])                             # roof
    p.drawPolyline([QPointF(7.5, 14), QPointF(7.5, 27), QPointF(24.5, 27), QPointF(24.5, 14)])    # walls
    p.drawPolyline([QPointF(13, 27), QPointF(13, 19), QPointF(19, 19), QPointF(19, 27)])          # door
    p.end()
    return QIcon(pm)


def slideshow_icon() -> QIcon:
    """Slideshow: a presentation screen on a stand with a play triangle."""
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(LINE, 1.8))
    p.setBrush(QColor("white"))
    p.drawRect(QRectF(3.5, 5.5, 25, 17))                          # screen
    p.setPen(QPen(LINE, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(16, 22.5), QPointF(16, 27))                # stand
    p.drawLine(QPointF(11, 28), QPointF(21, 28))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(LINE)
    p.drawPolygon([QPointF(13, 9.5), QPointF(13, 18.5), QPointF(20.5, 14)])
    p.end()
    return QIcon(pm)


def fullscreen_icon() -> QIcon:
    """Full screen: four corner brackets pointing outwards."""
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(LINE, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    a, b, n = 5, 27, 8                                            # outer edges and bracket length
    for (x, y, dx, dy) in ((a, a, 1, 1), (b, a, -1, 1), (a, b, 1, -1), (b, b, -1, -1)):
        p.drawPolyline([QPointF(x, y + dy * n), QPointF(x, y), QPointF(x + dx * n, y)])
    p.end()
    return QIcon(pm)


def recent_icon() -> QIcon:
    """Recent files: a page with a clock in front of its lower right corner."""
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    _page(p, QRectF(4.5, 2.5, 17, 22))
    p.setPen(QPen(LINE, 1.8))
    p.setBrush(QColor("white"))
    p.drawEllipse(QRectF(14, 14, 15, 15))                         # clock face
    p.setPen(QPen(LINE, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(21.5, 21.5), QPointF(21.5, 17))            # hands
    p.drawLine(QPointF(21.5, 21.5), QPointF(25, 21.5))
    p.end()
    return QIcon(pm)


def ai_icon() -> QIcon:
    """Ask AI: a speech bubble with the letters AI."""
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    bubble = QPainterPath()
    bubble.addRoundedRect(QRectF(2.5, 4, 27, 19), 5, 5)
    tail = QPainterPath()
    tail.addPolygon(QPolygonF([QPointF(8, 21), QPointF(8, 29), QPointF(16, 21)]))
    p.setPen(QPen(LINE, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(QColor("white"))
    p.drawPath(bubble.united(tail))
    p.setPen(QPen(LINE, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPolyline([QPointF(8.5, 18.5), QPointF(12.5, 8.5), QPointF(16.5, 18.5)])     # A
    p.drawLine(QPointF(10, 15.2), QPointF(15, 15.2))
    p.drawLine(QPointF(22, 8.5), QPointF(22, 18.5))                                   # I
    p.end()
    return QIcon(pm)


def capture_icon() -> QIcon:
    """A dashed selection rectangle with a small camera at its lower right corner."""
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(LINE, 2, Qt.PenStyle.DashLine))
    p.drawRect(QRectF(3, 4, 22, 18))
    p.setPen(QPen(LINE, 1.6))
    p.setBrush(QColor("white"))
    p.drawRect(QRectF(16, 13, 5, 4))                             # viewfinder bump
    p.drawRoundedRect(QRectF(11, 16, 19, 13), 2, 2)              # body
    p.setBrush(QColor("#0078d7"))
    p.drawEllipse(QPointF(20.5, 22.5), 3.8, 3.8)                 # lens
    p.end()
    return QIcon(pm)
