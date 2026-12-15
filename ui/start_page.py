"""Start page: what the window shows when no document is open.

The pinned files (in the user's order), then the recent files (at most 20, newest first) as clickable rows (file name, its folder below; missing files grayed
out) in a list that scrolls when the window is too low for all of them, a "Clear List" button next to the title,
and under them the hint to open a file or drop one onto the window. The pin at the right of a row pins or unpins the
file; pinned rows are moved by dragging them (or their grip) or with the context menu. The list is re-read every time the page is
shown (refresh()).
"""

from __future__ import annotations

import os

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)

from core.i18n import tr

ROW_WIDTH = 520
MAX_ROWS = 20         # = settings.MAX_RECENT
SCROLL_W = 10         # width of the list's scroll bar

STYLE = """
StartPage { background: #525659; }
QLabel { color: #dcdcdc; }
QLabel#title { font-size: 11pt; font-weight: bold; color: #f0f0f0; padding: 0 0 4px 10px; }
QPushButton#recent { background: transparent; border: none; border-radius: 4px; }
QPushButton#recent:hover { background: #63676a; }
QPushButton#recent:pressed { background: #6e7275; }
QPushButton#tool { background: transparent; border: none; border-radius: 4px; }
QPushButton#tool:hover, QPushButton#tool:focus { background: #63676a; }
QFrame#line { background: #6e7275; border: none; margin: 4px 10px; }

QPushButton#clear { color: #c8c8c8; background: transparent; border: none; border-radius: 4px;
                    padding: 2px 8px; margin-bottom: 4px; }
QPushButton#clear:hover { color: #ffffff; background: #63676a; }
QScrollArea, QWidget#rows { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: %dpx; margin: 0; }
QScrollBar::handle:vertical { background: #7d8184; border-radius: 4px; min-height: 30px; margin: 0 2px; }
QScrollBar::handle:vertical:hover { background: #9a9ea1; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
""" % SCROLL_W

NAME_COLOR, FOLDER_COLOR, MISSING_COLOR = QColor("#ffffff"), QColor("#b4b8bb"), QColor("#8c8f92")
PAD_X, PAD_Y, LINE_GAP = 10, 6, 1
TOOL_W, LINE_H = 30, 9        # pin and grip buttons; the line between pinned and recent files


class _DragButton(QPushButton):
    """A button of a pinned row that also drags the row: past the drag distance the mouse moves the row instead
    of clicking."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.row: FileRow | None = None      # set by FileRow when the row can be dragged
        self._press = None

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        if self.row is not None and event.button() == Qt.MouseButton.LeftButton:
            self._press = event.globalPosition().toPoint()

    def mouseMoveEvent(self, event) -> None:
        if self._press is None:
            super().mouseMoveEvent(event)
            return
        pos = event.globalPosition().toPoint()
        if self.row.dragging or (pos - self._press).manhattanLength() >= QApplication.startDragDistance():
            self.row.dragging = True
            self.row.dragged.emit(self.row, pos)

    def mouseReleaseEvent(self, event) -> None:
        self._press = None
        if self.row is not None and self.row.dragging:
            self.row.dragging = False
            self.setDown(False)              # no click
            self.row.dropped.emit(self.row)
            return
        super().mouseReleaseEvent(event)


class ToolButton(_DragButton):
    """A small drawn button at the right of a row: "pin" (filled when pinned) or "grip" (drag handle)."""

    def __init__(self, kind: str, tip: str, on: bool = False, parent=None):
        super().__init__(parent)
        self.kind, self.on = kind, on
        self.setObjectName("tool")
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setFixedSize(TOOL_W, TOOL_W)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus if kind == "pin" else Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor if kind == "pin" else Qt.CursorShape.SizeVerCursor)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = NAME_COLOR if self.on or self.underMouse() else MISSING_COLOR
        p.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.translate(self.width() / 2, self.height() / 2)
        if self.kind == "grip":
            for y in (-4, 0, 4):
                p.drawLine(QPointF(-6, y), QPointF(6, y))
        else:
            if not self.on:
                p.rotate(45)                 # lying = not pinned, upright and filled = pinned
            else:
                p.setBrush(color)
            p.drawRoundedRect(QRectF(-4, -8, 8, 3), 1, 1)
            p.drawPolygon(QPolygonF([QPointF(-2.5, -5), QPointF(2.5, -5), QPointF(5, 2), QPointF(-5, 2)]))
            p.drawLine(QPointF(0, 2), QPointF(0, 8))
        p.end()


class RecentRow(_DragButton):
    """One recent file: the name in bold above its folder in a smaller gray font (missing file: both grayed).

    Painted here, because a push button's text has one font; the style sheet still draws the hover background.
    """

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self.path = path
        self.folder, self.name = os.path.split(path)
        self.setObjectName("recent")
        self.setToolTip(path)
        self.setAccessibleName(f"{self.name} {self.folder}")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setEnabled(os.path.exists(path))

    def _fonts(self):
        name = self.font()
        name.setBold(True)
        folder = self.font()
        folder.setPointSizeF(max(folder.pointSizeF() - 1, 6))
        return name, folder

    def sizeHint(self) -> QSize:
        name, folder = self._fonts()
        h = QFontMetrics(name).height() + LINE_GAP + QFontMetrics(folder).height()
        return QSize(ROW_WIDTH, h + 2 * PAD_Y)

    def minimumSizeHint(self) -> QSize:
        return QSize(100, self.sizeHint().height())      # the pin and grip buttons take some of the width

    def paintEvent(self, event) -> None:
        super().paintEvent(event)               # hover/pressed background from the style sheet
        p = QPainter(self)
        name_font, folder_font = self._fonts()
        w = self.width() - 2 * PAD_X
        y = PAD_Y
        for text, font, color, mode in (
                (self.name, name_font, NAME_COLOR, Qt.TextElideMode.ElideRight),
                (self.folder, folder_font, FOLDER_COLOR, Qt.TextElideMode.ElideMiddle)):
            p.setFont(font)
            p.setPen(color if self.isEnabled() else MISSING_COLOR)
            fm = p.fontMetrics()
            p.drawText(PAD_X, y + fm.ascent(), fm.elidedText(text, mode, w))
            y += fm.height() + LINE_GAP
        p.end()


class FileRow(QWidget):
    """A file of the list: its RecentRow, the grip (pinned files) and the pin button."""
    dragged = Signal(object, object)     # self, global mouse position
    dropped = Signal(object)

    def __init__(self, path: str, pinned: bool, parent=None):
        super().__init__(parent)
        self.path, self.pinned, self.dragging = path, pinned, False
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.button = RecentRow(path, self)
        box.addWidget(self.button, 1)
        self.grip = None
        if pinned:
            self.grip = ToolButton("grip", tr("start.drag"), parent=self)
            self.grip.row = self.button.row = self
            box.addWidget(self.grip)
        self.pin = ToolButton("pin", tr("start.unpin" if pinned else "start.pin"), pinned, self)
        box.addWidget(self.pin)


class StartPage(QWidget):
    openRequested = Signal(str)
    clearRequested = Signal()

    def __init__(self, settings, parent=None):
        """settings: app.settings.Settings (recent and pinned files)."""
        super().__init__(parent)
        self.setObjectName("StartPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(STYLE)
        self._settings = settings
        outer = QVBoxLayout(self)
        outer.addStretch(1)
        self.column = QWidget(self)           # title row + scrolling list
        self.column.setFixedWidth(ROW_WIDTH + SCROLL_W)
        col = QVBoxLayout(self.column)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self._head = head = QHBoxLayout()
        title = QLabel(tr("start.recent"), self.column)
        title.setObjectName("title")
        head.addWidget(title)
        head.addStretch(1)
        self.clear_button = QPushButton(tr("recent.clear"), self.column)
        self.clear_button.setObjectName("clear")
        self.clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.clear_button.clicked.connect(self.clearRequested)
        head.addWidget(self.clear_button)
        head.addSpacing(SCROLL_W)
        col.addLayout(head)
        self.scroll = QScrollArea(self.column)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # the column is SCROLL_W wider than the rows, so the rows keep room for their text when it shows
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        col.addWidget(self.scroll, 1)
        outer.addWidget(self.column, 100, Qt.AlignmentFlag.AlignHCenter)   # takes the height it needs first
        outer.addSpacing(28)
        self.hint = QLabel(tr("empty.hint"), self)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(self.hint)
        outer.addStretch(1)
        self.buttons: list[RecentRow] = []
        self.rows: list[FileRow] = []         # pinned ones first
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the list from the settings (called whenever the page is shown or the list changes)."""
        # a new rows widget each time (the old one is deleted): refilling the old one in place left the
        # scroll area at the old content height, squeezing the new rows together without a scroll bar
        bar = self.scroll.verticalScrollBar()
        position = bar.value()
        old = self.scroll.takeWidget()
        if old is not None:               # deleted later: refresh() may run inside a click of one of its buttons
            old.hide()
            old.deleteLater()
        rows = QWidget()
        rows.setObjectName("rows")
        self._rows = QVBoxLayout(rows)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(0)
        self.scroll.setWidget(rows)       # first: the rows then get the page's style sheet when measured
        self.buttons = []
        self.rows = []
        pinned = self._settings.pinned_files()
        keys = {os.path.normcase(p) for p in pinned}
        recent = [p for p in self._settings.recent_files() if os.path.normcase(p) not in keys][:MAX_ROWS]
        self.column.setVisible(bool(pinned or recent))
        self.clear_button.setVisible(bool(recent))       # pinned files stay
        if not (pinned or recent):
            return
        for i, path in enumerate(pinned + recent):
            if pinned and i == len(pinned):
                line = QFrame(rows)
                line.setObjectName("line")
                line.setFixedHeight(LINE_H)
                self._rows.addWidget(line)
            row = FileRow(path, i < len(pinned), rows)
            row.button.clicked.connect(lambda _=False, p=path: self.openRequested.emit(p))
            row.pin.clicked.connect(lambda _=False, r=row: self.set_pinned(r.path, not r.pinned))
            row.dragged.connect(self._drag)
            row.dropped.connect(self._drop)
            row.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            row.customContextMenuRequested.connect(lambda pos, r=row: self._context_menu(r, r.mapToGlobal(pos)))
            self._rows.addWidget(row)
            self.rows.append(row)
            self.buttons.append(row.button)
        # the list is as tall as its rows, or less (then it scrolls) when the window is lower
        rows_h = sum(r.sizeHint().height() for r in self.rows) + (LINE_H if pinned and recent else 0)
        # explicit: rebuilt in showEvent, the scroll area otherwise kept the viewport height and squeezed the rows
        self._rows.parentWidget().setMinimumHeight(rows_h)
        self.scroll.setMaximumHeight(rows_h)
        self.column.setMaximumHeight(rows_h + self._head.sizeHint().height())
        self._rows.activate()
        bar.setValue(position)

    # --- pinning ---
    def set_pinned(self, path: str, on: bool) -> None:
        (self._settings.pin if on else self._settings.unpin)(path)
        self.refresh()

    def move_pinned(self, path: str, index: int) -> None:
        self._settings.move_pinned(path, index)
        self.refresh()

    def _drag(self, row: FileRow, pos) -> None:
        """The row follows the mouse among the pinned ones (they are first in the layout)."""
        count = sum(r.pinned for r in self.rows)
        y = self._rows.parentWidget().mapFromGlobal(pos).y()
        index = max(0, min(y // max(1, row.height()), count - 1))
        row.button.setDown(True)
        if self._rows.indexOf(row) != index:
            self._rows.removeWidget(row)
            self._rows.insertWidget(index, row)
            self._rows.activate()
        self.scroll.ensureWidgetVisible(row, 0, 0)

    def _drop(self, row: FileRow) -> None:
        self.move_pinned(row.path, self._rows.indexOf(row))

    def context_menu(self, row: FileRow) -> QMenu:
        menu = QMenu(self.window())
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction(tr("start.unpin" if row.pinned else "start.pin"),
                       lambda: self.set_pinned(row.path, not row.pinned))
        if row.pinned:
            index, count = self._rows.indexOf(row), sum(r.pinned for r in self.rows)
            menu.addSeparator()
            up = menu.addAction(tr("start.move_up"), lambda: self.move_pinned(row.path, index - 1))
            up.setEnabled(index > 0)
            down = menu.addAction(tr("start.move_down"), lambda: self.move_pinned(row.path, index + 1))
            down.setEnabled(index < count - 1)
        return menu

    def _context_menu(self, row: FileRow, pos) -> None:
        self.context_menu(row).popup(pos)

    def showEvent(self, event):
        self.refresh()
        super().showEvent(event)
