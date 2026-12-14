"""File > Encrypt with Certificates (session 15, step 3): recipients' certificates, the author's own certificate
(so the author can open the file too) and what the other recipients may do."""
from __future__ import annotations

import datetime
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from core import pubsec
from core.i18n import tr

PATH_ROLE = Qt.ItemDataRole.UserRole
KEY_EXTS = (".pfx", ".p12")


def cert_label(cert) -> tuple[str, bool]:
    """("name (valid until date)", expired)."""
    end = pubsec.cert_expiry(cert)
    expired = end < datetime.datetime.now(datetime.timezone.utc)
    key = "rcpt.expired" if expired else "rcpt.valid_until"
    return tr(key, name=pubsec.cert_name(cert), date=end.date().isoformat()), expired


class RecipientsDialog(QDialog):
    def __init__(self, parent: QWidget | None, spec: dict, error: str = "", known=(), create=None):
        """spec: recipients (paths), own (bool), own_path, print, copy, edit. known: .pfx paths whose key is
        already loaded in this window (no password needed). create() makes a new certificate and returns its
        .pfx path (loaded, so no password) or None."""
        super().__init__(parent)
        self.setWindowTitle(tr("rcpt.title"))
        self.known = {os.path.normcase(os.path.abspath(p)) for p in known}
        self.create = create
        box = QVBoxLayout(self)
        intro = QLabel(tr("rcpt.intro"), self)
        intro.setWordWrap(True)
        box.addWidget(intro)

        box.addWidget(QLabel(tr("rcpt.list"), self))
        self.list = QListWidget(self)
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        box.addWidget(self.list)
        row = QHBoxLayout()
        add = QPushButton(tr("rcpt.add"), self)
        add.clicked.connect(self._add)
        self.remove = QPushButton(tr("rcpt.remove"), self)
        self.remove.clicked.connect(self._remove)
        row.addWidget(add)
        row.addWidget(self.remove)
        row.addStretch(1)
        box.addLayout(row)

        self.own = QCheckBox(tr("rcpt.own"), self)
        box.addWidget(self.own)
        own_row = QHBoxLayout()
        self.own_path = QLineEdit(spec.get("own_path", ""), self)
        self.own_browse = QPushButton(tr("cert.browse"), self)
        self.own_browse.clicked.connect(self._browse_own)
        own_row.addWidget(self.own_path, 1)
        own_row.addWidget(self.own_browse)
        self.own_new = QPushButton(tr("rcpt.create"), self)
        self.own_new.clicked.connect(self._create_own)
        self.own_new.setVisible(create is not None)
        own_row.addWidget(self.own_new)
        box.addLayout(own_row)
        pw_row = QHBoxLayout()
        self.pw_label = QLabel(tr("cert.password"), self)
        self.own_pw = QLineEdit(self)
        self.own_pw.setEchoMode(QLineEdit.EchoMode.Password)
        pw_row.addWidget(self.pw_label)
        pw_row.addWidget(self.own_pw, 1)
        box.addLayout(pw_row)

        group = QGroupBox(tr("rcpt.perms"), self)
        g = QVBoxLayout(group)
        self.allow_print = QCheckBox(tr("rcpt.print"), group)
        self.allow_copy = QCheckBox(tr("rcpt.copy"), group)
        self.allow_edit = QCheckBox(tr("rcpt.edit"), group)
        for w, k in ((self.allow_print, "print"), (self.allow_copy, "copy"), (self.allow_edit, "edit")):
            w.setChecked(bool(spec.get(k, True)))
            g.addWidget(w)
        note = QLabel(tr("rcpt.perms_note"), group)
        note.setWordWrap(True)
        g.addWidget(note)
        box.addWidget(group)

        self.error = QLabel(error, self)
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: #c42b1c;")
        self.error.setVisible(bool(error))
        box.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

        self.own.toggled.connect(self._update)
        self.own_path.textChanged.connect(self._update)
        self.list.itemSelectionChanged.connect(self._update)
        self.own.setChecked(bool(spec.get("own", True)))
        problems = [e for e in (self._add_path(p) for p in spec.get("recipients", [])) if e]
        if problems and not error:
            self._show_error("\n".join(problems))
        self._update()
        self.setMinimumWidth(460)

    def _show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def _update(self) -> None:
        on = self.own.isChecked()
        self.own_path.setEnabled(on)
        self.own_browse.setEnabled(on)
        self.own_new.setEnabled(on)
        path = self.own_path.text().strip()
        need_pw = (on and path.lower().endswith(KEY_EXTS)
                   and os.path.normcase(os.path.abspath(path)) not in self.known)
        self.pw_label.setVisible(need_pw)
        self.own_pw.setVisible(need_pw)
        self.remove.setEnabled(bool(self.list.selectedItems()))

    def _add_path(self, path: str) -> str:
        """Add a recipient's certificate file; the error text, or "" if added (or already listed)."""
        key = os.path.normcase(os.path.abspath(path))
        if key in {os.path.normcase(os.path.abspath(p)) for p in self.paths()}:
            return ""
        try:
            cert = pubsec.load_cert(path)
        except pubsec.CertError as e:
            return str(e)
        text, expired = cert_label(cert)
        it = QListWidgetItem(text, self.list)
        it.setData(PATH_ROLE, path)
        it.setToolTip(path)
        if expired:
            it.setForeground(QColor("#c42b1c"))
        return ""

    def _add(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("rcpt.choose"), "", tr("rcpt.filter"))
        errors = [e for e in (self._add_path(p) for p in paths) if e]
        self._show_error("\n".join(errors))
        self._update()

    def _remove(self) -> None:
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))
        self._update()

    def _browse_own(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("rcpt.choose_own"), self.own_path.text(), tr("rcpt.filter_own"))
        if path:
            self.own_path.setText(path)

    def _create_own(self) -> None:
        path = self.create() if self.create else None
        if path:
            self.known.add(os.path.normcase(os.path.abspath(path)))
            self.own_path.setText(path)
            self._update()

    def paths(self) -> list[str]:
        return [self.list.item(i).data(PATH_ROLE) for i in range(self.list.count())]

    def spec(self) -> dict:
        return {"recipients": self.paths(), "own": self.own.isChecked(), "own_path": self.own_path.text().strip(),
                "own_pw": self.own_pw.text(), "print": self.allow_print.isChecked(),
                "copy": self.allow_copy.isChecked(), "edit": self.allow_edit.isChecked()}

    def accept(self) -> None:
        s = self.spec()
        if s["own"] and not s["own_path"]:
            self._show_error(tr("rcpt.no_own"))
            return
        if not s["recipients"] and not s["own"]:
            self._show_error(tr("cert.err_no_recipients"))
            return
        super().accept()


def ask_recipients(parent: QWidget | None, spec: dict, error: str = "", known=(), create=None) -> dict | None:
    """The chosen spec (see RecipientsDialog, plus own_pw), or None if cancelled."""
    dlg = RecipientsDialog(parent, spec, error, known, create)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    return dlg.spec()
