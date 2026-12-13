"""Certificate for opening a file with certificate security: a .pfx/.p12 file and its password."""
from __future__ import annotations

import os

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)

from core.i18n import tr


class CertDialog(QDialog):
    def __init__(self, parent: QWidget | None, filename: str, pfx: str = "", error: str = ""):
        super().__init__(parent)
        self.setWindowTitle(tr("cert.title"))
        box = QVBoxLayout(self)
        prompt = QLabel(tr("cert.prompt", name=filename), self)
        prompt.setWordWrap(True)
        box.addWidget(prompt)
        form = QFormLayout()
        row = QHBoxLayout()
        self.path = QLineEdit(pfx, self)
        browse = QPushButton(tr("cert.browse"), self)
        browse.clicked.connect(self._browse)
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        form.addRow(tr("cert.file"), row)
        self.pw = QLineEdit(self)
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow(tr("cert.password"), self.pw)
        box.addLayout(form)
        self.error = QLabel(error, self)
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: #c42b1c;")
        self.error.setVisible(bool(error))
        box.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.setMinimumWidth(440)
        (self.pw if pfx else self.path).setFocus()

    def _browse(self) -> None:
        start = self.path.text() or ""
        path, _ = QFileDialog.getOpenFileName(self, tr("cert.choose"), os.path.dirname(start), tr("cert.filter"))
        if path:
            self.path.setText(os.path.normpath(path))
            self.pw.setFocus()

    def accept(self) -> None:
        if not self.path.text().strip():
            self.error.setText(tr("cert.no_file"))
            self.error.show()
            return
        super().accept()


def ask_certificate(parent: QWidget | None, filename: str, pfx: str = "", error: str = ""):
    """(pfx path, password), or None if cancelled."""
    dlg = CertDialog(parent, filename, pfx, error)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    return dlg.path.text().strip(), dlg.pw.text()
