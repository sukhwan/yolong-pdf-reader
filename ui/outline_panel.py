"""Outline (bookmarks) panel."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

from core.i18n import tr

PAGE_ROLE = Qt.ItemDataRole.UserRole


class OutlinePanel(QTreeWidget):
    pageRequested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.itemClicked.connect(self._on_item)
        self.itemActivated.connect(self._on_item)

    def set_document(self, doc) -> None:
        self.clear()
        entries = doc.outline() if doc else []
        stack: list[QTreeWidgetItem] = []
        for level, title, page in entries:
            del stack[max(0, level - 1):]
            parent = stack[-1] if stack else self.invisibleRootItem()
            it = QTreeWidgetItem(parent, [title])
            it.setData(0, PAGE_ROLE, page)
            if page >= 0:
                it.setToolTip(0, tr("outline.page_tip", title=title, page=page + 1))
            stack.append(it)
        if doc and not entries:
            it = QTreeWidgetItem(self, [tr("outline.none")])
            it.setFlags(Qt.ItemFlag.NoItemFlags)
        elif len(entries) <= 200:
            self.expandToDepth(0)

    def _on_item(self, item, _col=0) -> None:
        page = item.data(0, PAGE_ROLE)
        if page is not None and page >= 0:
            self.pageRequested.emit(page)
