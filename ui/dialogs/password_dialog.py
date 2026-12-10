"""Password input dialog."""
from __future__ import annotations

from PySide6.QtWidgets import QInputDialog, QLineEdit, QWidget

from core.i18n import tr


def ask_password(parent: QWidget, filename: str, retry: bool) -> str | None:
    """Ask for a password. Returns None if cancelled."""
    msg = tr("pw.prompt", name=filename)
    if retry:
        msg = tr("pw.retry") + "\n\n" + msg
    text, ok = QInputDialog.getText(parent, tr("pw.title"), msg, QLineEdit.EchoMode.Password)
    return text if ok else None
