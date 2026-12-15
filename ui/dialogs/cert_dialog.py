"""Certificate for opening a file with certificate security: a .pfx/.p12 file, its password and whether to add it
to the Windows certificate store (then later files open without asking)."""
from __future__ import annotations

import os

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QVBoxLayout, QWidget)

from core.i18n import tr


class CertDialog(QDialog):
    def __init__(self, parent: QWidget | None, filename: str, pfx: str = "", error: str = "",
                 prompt: str = "cert.prompt", remember: bool = True):
        super().__init__(parent)
        self.setWindowTitle(tr("cert.title"))
        box = QVBoxLayout(self)
        label = QLabel(tr(prompt, name=filename), self)
        label.setWordWrap(True)
        box.addWidget(label)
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
        self.remember = QCheckBox(tr("cert.remember"), self)
        self.remember.setToolTip(tr("cert.remember_tip"))
        self.remember.setChecked(remember)
        box.addWidget(self.remember)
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


def ask_certificate(parent: QWidget | None, filename: str, pfx: str = "", error: str = "",
                    prompt: str = "cert.prompt", remember: bool = True):
    """(pfx path, password, remember in Windows), or None if cancelled. prompt: key of the explanation text
    ({name} = filename)."""
    dlg = CertDialog(parent, filename, pfx, error, prompt, remember)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    return dlg.path.text().strip(), dlg.pw.text(), dlg.remember.isChecked()
