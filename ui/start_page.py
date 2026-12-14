"""Start page: what the window shows when no document is open.

The recent files (at most 20, newest first) as clickable rows (file name, its folder below; missing files grayed
out) in a list that scrolls when the window is too low for all of them, a "Clear List" button next to the title,
and under them the hint to open a file or drop one onto the window. The list is re-read every time the page is
shown (refresh()).
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from core.i18n import tr

ROW_WIDTH = 520
MAX_ROWS = 20         # = settings.MAX_RECENT
SCROLL_W = 10         # width of the list's scroll bar

STYLE = """
StartPage { background: #525659; }
QLabel { color: #dcdcdc; }
QLabel#title { font-size: 11pt; font-weight: bold; color: #f0f0f0; padding: 0 0 4px 10px; }
QPushButton#recent { text-align: left; color: #f0f0f0; background: transparent; border: none;
                     border-radius: 4px; padding: 6px 10px; }
QPushButton#recent:hover { background: #63676a; }
QPushButton#recent:pressed { background: #6e7275; }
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


class StartPage(QWidget):
    openRequested = Signal(str)
    clearRequested = Signal()

    def __init__(self, recent_files, parent=None):
        """recent_files: a callable returning the paths (Settings.recent_files)."""
        super().__init__(parent)
        self.setObjectName("StartPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(STYLE)
        self._recent_files = recent_files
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
        rows = QWidget()
        rows.setObjectName("rows")
        self._rows = QVBoxLayout(rows)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(0)
        self.scroll.setWidget(rows)
        col.addWidget(self.scroll, 1)
        outer.addWidget(self.column, 100, Qt.AlignmentFlag.AlignHCenter)   # takes the height it needs first
        outer.addSpacing(28)
        self.hint = QLabel(tr("empty.hint"), self)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(self.hint)
        outer.addStretch(1)
        self.buttons: list[QPushButton] = []
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the list from the settings (called whenever the page is shown or the list changes)."""
        while self._rows.count():
            w = self._rows.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.buttons = []
        files = list(self._recent_files())[:MAX_ROWS]
        self.column.setVisible(bool(files))
        if not files:
            return
        width = self.fontMetrics()
        for path in files:
            folder, name = os.path.split(path)
            folder = width.elidedText(folder, Qt.TextElideMode.ElideMiddle, ROW_WIDTH - 30)
            b = QPushButton(f"{name}\n{folder}", self._rows.parentWidget())
            b.setObjectName("recent")
            b.setToolTip(path)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            if not os.path.exists(path):
                b.setEnabled(False)
                b.setStyleSheet("color: #9a9a9a;")
            b.clicked.connect(lambda _=False, p=path: self.openRequested.emit(p))
            self._rows.addWidget(b)
            self.buttons.append(b)
        # the list is as tall as its rows, or less (then it scrolls) when the window is lower
        rows_h = sum(b.sizeHint().height() for b in self.buttons)
        self.scroll.setMaximumHeight(rows_h)
        self.column.setMaximumHeight(rows_h + self._head.sizeHint().height())

    def showEvent(self, event):
        self.refresh()
        super().showEvent(event)
