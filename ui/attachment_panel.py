"""Attachments panel (session 15): the current document's embedded files; double-click or the context menu saves one."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QMenu, QVBoxLayout, QWidget

from core.i18n import tr

NAME_ROLE = Qt.ItemDataRole.UserRole


def size_text(size: int) -> str:
    if size < 0:
        return ""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


class AttachmentPanel(QWidget):
    saveRequested = Signal(str)     # attachment name

    def __init__(self, parent=None):
        super().__init__(parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.note = QLabel(tr("attach.locked"), self)      # attachments encrypted for certificates
        self.note.setWordWrap(True)
        self.note.setContentsMargins(6, 6, 6, 6)
        self.note.hide()
        box.addWidget(self.note)
        self.list = QListWidget(self)
        self.list.itemActivated.connect(self._save)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        box.addWidget(self.list)

    def set_document(self, doc) -> None:
        self.list.clear()
        items = doc.attachments() if doc else []
        self.note.setVisible(bool(doc) and doc.attachments_locked and bool(items))
        for name, size in items:
            it = QListWidgetItem(f"{name}  {size_text(size)}".rstrip(), self.list)
            it.setData(NAME_ROLE, name)
            it.setToolTip(tr("attach.save_tip", name=name))
        if doc and not items:
            it = QListWidgetItem(tr("attach.none"), self.list)
            it.setFlags(Qt.ItemFlag.NoItemFlags)

    def names(self) -> list[str]:
        return [self.list.item(i).data(NAME_ROLE) for i in range(self.list.count())
                if self.list.item(i).data(NAME_ROLE)]

    def _save(self, item) -> None:
        name = item.data(NAME_ROLE)
        if name:
            self.saveRequested.emit(name)

    def _menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        if item is None or not item.data(NAME_ROLE):
            return
        menu = QMenu(self)
        menu.addAction(tr("attach.save"), lambda: self._save(item))
        menu.exec(self.list.viewport().mapToGlobal(pos))
