"""Text note input dialog (session 8): multi-line text (Korean IME works in QPlainTextEdit) and font size."""
from __future__ import annotations

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPlainTextEdit, QSpinBox,
                               QVBoxLayout, QWidget)

from core.i18n import tr


def ask_note(parent: QWidget, text: str = "", size: int = 14) -> tuple[str, int] | None:
    """Ask for the note text and size. Returns None if cancelled or empty (for a new note)."""
    dlg = QDialog(parent)
    dlg.setWindowTitle(tr("dlg.note_title"))
    edit = QPlainTextEdit(text)
    edit.setMinimumSize(320, 120)
    spin = QSpinBox()
    spin.setRange(6, 72)
    spin.setValue(int(size))
    row = QHBoxLayout()
    row.addWidget(QLabel(tr("dlg.note_size")))
    row.addWidget(spin)
    row.addStretch(1)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    lay = QVBoxLayout(dlg)
    lay.addWidget(edit)
    lay.addLayout(row)
    lay.addWidget(buttons)
    edit.setFocus()
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    return edit.toPlainText(), spin.value()
