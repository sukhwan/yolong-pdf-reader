"""Document password for File > Save with Password: a new password (typed twice) or, for a protected file, none."""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout,
                               QWidget)

from core.i18n import tr


class ProtectDialog(QDialog):
    def __init__(self, parent: QWidget | None, has_password: bool):
        super().__init__(parent)
        self.setWindowTitle(tr("prot.title"))
        box = QVBoxLayout(self)
        form = QFormLayout()
        self.pw = QLineEdit(self)
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw2 = QLineEdit(self)
        self.pw2.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow(tr("prot.new"), self.pw)
        form.addRow(tr("prot.confirm"), self.pw2)
        box.addLayout(form)
        self.remove = QCheckBox(tr("prot.remove"), self)
        self.remove.setVisible(has_password)
        self.remove.toggled.connect(self._on_remove)
        box.addWidget(self.remove)
        note = QLabel(tr("prot.note"), self)
        note.setWordWrap(True)
        box.addWidget(note)
        self.error = QLabel(self)
        self.error.setStyleSheet("color: #c42b1c;")
        self.error.hide()
        box.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.pw.textChanged.connect(self.error.hide)
        self.pw2.textChanged.connect(self.error.hide)
        self.setMinimumWidth(360)

    def _on_remove(self, on: bool) -> None:
        self.pw.setEnabled(not on)
        self.pw2.setEnabled(not on)
        self.error.hide()

    def problem(self) -> str:
        """Why OK can't be accepted yet ("" if it can)."""
        if self.remove.isChecked():
            return ""
        if not self.pw.text():
            return tr("prot.empty")
        if self.pw.text() != self.pw2.text():
            return tr("prot.mismatch")
        return ""

    def accept(self) -> None:
        msg = self.problem()
        if msg:
            self.error.setText(msg)
            self.error.show()
            return
        super().accept()

    def password(self) -> str:
        """The new password, or "" to save without one."""
        return "" if self.remove.isChecked() else self.pw.text()


def ask_new_password(parent: QWidget | None, has_password: bool) -> str | None:
    """New password, "" for none (only offered when the file has one), or None if cancelled."""
    dlg = ProtectDialog(parent, has_password)
    return dlg.password() if dlg.exec() == QDialog.DialogCode.Accepted else None
