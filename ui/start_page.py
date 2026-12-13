"""Start page: what the window shows when no document is open.

The recent files (at most 10, newest first) as clickable rows (file name, its folder below; missing files grayed
out), and under them the hint to open a file or drop one onto the window. The list is re-read every time the page is shown (refresh()).
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from core.i18n import tr

ROW_WIDTH = 520

STYLE = """
StartPage { background: #525659; }
QLabel { color: #dcdcdc; }
QLabel#title { font-size: 11pt; font-weight: bold; color: #f0f0f0; padding: 0 0 4px 10px; }
QPushButton#recent { text-align: left; color: #f0f0f0; background: transparent; border: none;
                     border-radius: 4px; padding: 6px 10px; }
QPushButton#recent:hover { background: #63676a; }
QPushButton#recent:pressed { background: #6e7275; }
"""


class StartPage(QWidget):
    openRequested = Signal(str)

    def __init__(self, recent_files, parent=None):
        """recent_files: a callable returning the paths (Settings.recent_files)."""
        super().__init__(parent)
        self.setObjectName("StartPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(STYLE)
        self._recent_files = recent_files
        outer = QVBoxLayout(self)
        outer.addStretch(1)
        self.column = QWidget(self)
        self.column.setFixedWidth(ROW_WIDTH)
        self._rows = QVBoxLayout(self.column)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(0)
        outer.addWidget(self.column, 0, Qt.AlignmentFlag.AlignHCenter)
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
        files = list(self._recent_files())[:10]
        self.column.setVisible(bool(files))
        if not files:
            return
        title = QLabel(tr("start.recent"), self.column)
        title.setObjectName("title")
        self._rows.addWidget(title)
        width = self.fontMetrics()
        for path in files:
            folder, name = os.path.split(path)
            folder = width.elidedText(folder, Qt.TextElideMode.ElideMiddle, ROW_WIDTH - 30)
            b = QPushButton(f"{name}\n{folder}", self.column)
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

    def showEvent(self, event):
        self.refresh()
        super().showEvent(event)
