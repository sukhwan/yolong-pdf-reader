"""File > Create Certificate (session 15, step 4): name, e-mail, password (twice) and validity of a new
self-signed certificate; the files are chosen afterwards (MainWindow.create_certificate)."""
from __future__ import annotations

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QSpinBox, QVBoxLayout,
                               QWidget)

from core.i18n import tr

MIN_PASSWORD = 6


class IdentityDialog(QDialog):
    def __init__(self, parent: QWidget | None, name: str = ""):
        super().__init__(parent)
        self.setWindowTitle(tr("ident.title"))
        box = QVBoxLayout(self)
        intro = QLabel(tr("ident.intro"), self)
        intro.setWordWrap(True)
        box.addWidget(intro)
        form = QFormLayout()
        self.name = QLineEdit(name, self)
        self.email = QLineEdit(self)
        self.pw = QLineEdit(self)
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw2 = QLineEdit(self)
        self.pw2.setEchoMode(QLineEdit.EchoMode.Password)
        self.years = QSpinBox(self)
        self.years.setRange(1, 20)
        self.years.setValue(5)
        self.years.setSuffix(tr("ident.years_suffix"))
        form.addRow(tr("ident.name"), self.name)
        form.addRow(tr("ident.email"), self.email)
        form.addRow(tr("prot.new"), self.pw)
        form.addRow(tr("prot.confirm"), self.pw2)
        form.addRow(tr("ident.years"), self.years)
        box.addLayout(form)
        note = QLabel(tr("ident.note"), self)
        note.setWordWrap(True)
        box.addWidget(note)
        self.error = QLabel(self)
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: #c42b1c;")
        self.error.hide()
        box.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        for w in (self.name, self.pw, self.pw2):
            w.textChanged.connect(self.error.hide)
        self.setMinimumWidth(400)

    def _fail(self, key: str, **kw) -> None:
        self.error.setText(tr(key, **kw))
        self.error.show()

    def accept(self) -> None:
        if not self.name.text().strip():
            return self._fail("ident.err_name")
        if len(self.pw.text()) < MIN_PASSWORD:
            return self._fail("ident.err_short", n=MIN_PASSWORD)
        if self.pw.text() != self.pw2.text():
            return self._fail("prot.mismatch")
        super().accept()

    def spec(self) -> dict:
        return {"name": self.name.text().strip(), "email": self.email.text().strip(), "password": self.pw.text(),
                "years": self.years.value()}


def ask_identity(parent: QWidget | None, name: str = "") -> dict | None:
    """{name, email, password, years}, or None if cancelled."""
    dlg = IdentityDialog(parent, name)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    return dlg.spec()
