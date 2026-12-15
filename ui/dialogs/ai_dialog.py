"""Ask AI (session 17): what to ask, which part of the document, which AI site; and the list of AI sites."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QRadioButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from core import ai
from core.i18n import LANGUAGES, language, tr

SELECTION, ALL, CURRENT, SELECTED, RANGE, FILE = "selection", "all", "current", "selected", "range", "file"
ERROR_STYLE = "color: #c42b1c;"


class AiDialog(QDialog):
    """page_text(i) gives a page's text (cached by the caller), parse("2-5") the pages of a range (ValueError if
    bad), manage() edits the site list and returns it. The characters are counted in small steps, so a long
    document doesn't block the window."""

    def __init__(self, parent: QWidget | None, task: str, services, saved: dict, page_count: int, current: int,
                 selected, selection: str, page_text, parse, manage, modified: bool = False):
        super().__init__(parent)
        self.setWindowTitle(tr("ai.title"))
        self._count, self._current, self._selected = page_count, current, list(selected)
        self._selection, self._page_text, self._parse, self._manage = selection, page_text, parse, manage
        self._modified = modified
        self._langs = {t: saved.get(k) if saved.get(k) in LANGUAGES else language()
                       for t, k in ((True, "translate_lang"), (False, "lang"))}
        self._todo: list[int] = []
        self._chars = 0
        box = QVBoxLayout(self)
        form = QFormLayout()
        self.task = QComboBox(self)
        for t in ai.TASKS:
            self.task.addItem(tr(f"act.ai_{t}").rstrip("."), t)
        form.addRow(tr("ai.task"), self.task)
        self.question = QPlainTextEdit(self)
        self.question.setPlaceholderText(tr("ai.question_hint"))
        self.question.setTabChangesFocus(True)
        self.question.setFixedHeight(70)
        self.question_label = QLabel(tr("ai.question"), self)
        form.addRow(self.question_label, self.question)
        self.lang = QComboBox(self)
        for code, name in LANGUAGES.items():
            self.lang.addItem(name, code)
        form.addRow(tr("ai.language"), self.lang)
        row = QHBoxLayout()
        self.service = QComboBox(self)
        self._fill_services(services, saved.get("service", ""))
        row.addWidget(self.service, 1)
        self.manage = QPushButton(tr("ai.manage"), self)
        self.manage.setAutoDefault(False)
        self.manage.clicked.connect(self._on_manage)
        row.addWidget(self.manage)
        form.addRow(tr("ai.service"), row)
        box.addLayout(form)

        group = QGroupBox(tr("ai.scope"), self)
        gb = QVBoxLayout(group)
        self.scopes: dict[str, QRadioButton] = {}
        self._scope_group = QButtonGroup(self)
        for key, text, show in ((SELECTION, tr("ai.selection"), bool(selection)), (ALL, tr("wm.all"), True),
                                (CURRENT, tr("wm.current", n=current + 1), True),
                                (SELECTED, tr("wm.selected", n=len(self._selected)), len(self._selected) > 1),
                                (RANGE, tr("wm.range"), True), (FILE, tr("ai.file"), True)):
            b = self.scopes[key] = QRadioButton(text, group)
            self._scope_group.addButton(b)
            b.setVisible(show)
            b.toggled.connect(lambda on: on and self._changed())
            if key == RANGE:
                line = QHBoxLayout()
                line.addWidget(b)
                self.range = QLineEdit(group)
                self.range.setPlaceholderText(tr("wm.range_hint"))
                self.range.textEdited.connect(self._on_range)
                line.addWidget(self.range, 1)
                gb.addLayout(line)
            else:
                gb.addWidget(b)
        self._scope_group.buttonClicked.connect(lambda _b: setattr(self, "_touched", True))
        self._touched = False          # the user chose a scope: a task change keeps it
        self.info = QLabel(group)
        self.info.setWordWrap(True)
        gb.addWidget(self.info)
        box.addWidget(group)
        hint = QLabel(tr("ai.hint"), self)
        hint.setWordWrap(True)
        box.addWidget(hint)
        self.error = QLabel(self)
        self.error.setWordWrap(True)
        self.error.setStyleSheet(ERROR_STYLE)
        self.error.hide()
        box.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("ai.go"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.setMinimumWidth(440)
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._count_some)
        self.question.textChanged.connect(self.error.hide)
        self.task.setCurrentIndex(max(self.task.findData(task), 0))
        self.task.currentIndexChanged.connect(self._on_task)
        self.lang.activated.connect(lambda _i: self._langs.update({self._translating(): self.lang.currentData()}))
        self._on_task()

    # --- choices ---
    def _translating(self) -> bool:
        return self.task.currentData() == ai.TRANSLATE

    def _on_task(self, _i: int = 0) -> None:
        task = self.task.currentData()
        self.question.setVisible(task == ai.ASK)
        self.question_label.setVisible(task == ai.ASK)
        self.lang.setCurrentIndex(self.lang.findData(self._langs[self._translating()]))
        if not self._touched:
            key = (SELECTION if self._selection else SELECTED if len(self._selected) > 1
                   else CURRENT if task in (ai.TRANSLATE, ai.EXPLAIN) else ALL)
            self.scopes[key].setChecked(True)
        if task == ai.ASK:
            self.question.setFocus()
        self.error.hide()

    def _fill_services(self, services, name: str) -> None:
        self.service.clear()
        for n, url in services:
            self.service.addItem(n, url)
        self.service.setCurrentIndex(max(self.service.findText(name), 0))

    def _on_manage(self) -> None:
        name = self.service.currentText()
        self._fill_services(self._manage(), name)

    def _on_range(self) -> None:
        self._touched = True
        if self.scopes[RANGE].isChecked():
            self._changed()
        else:
            self.scopes[RANGE].setChecked(True)

    def scope(self) -> str:
        return next((k for k, b in self.scopes.items() if b.isChecked()), ALL)

    def pages(self) -> list[int]:
        """Chosen pages ([] for the selection and the file itself); ValueError for a bad range."""
        s = self.scope()
        if s == ALL:
            return list(range(self._count))
        if s == CURRENT:
            return [self._current]
        if s == SELECTED:
            return self._selected
        return self._parse(self.range.text()) if s == RANGE else []

    def spec(self) -> dict:
        return {"task": self.task.currentData(), "service": self.service.currentText(),
                "url": self.service.currentData(), "lang": self.lang.currentData(),
                "question": self.question.toPlainText().strip(), "scope": self.scope(), "pages": self.pages()}

    # --- counting the characters ---
    def _changed(self) -> None:
        self.error.hide()
        self._timer.stop()
        self._todo, self._chars = [], 0
        s = self.scope()
        if s == FILE:
            self._show_info(tr("ai.file_hint") + (" " + tr("ai.file_unsaved") if self._modified else ""),
                            self._modified)
            return
        if s == SELECTION:
            self._chars = len(self._selection)
        else:
            try:
                self._todo = self.pages()[::-1]
            except ValueError:
                self._show_info("")
                return
            self._timer.start()
        self._show_count()

    def _count_some(self, budget: float = 0.02) -> None:
        end = time.perf_counter() + budget
        while self._todo and time.perf_counter() < end:
            self._chars += len(self._page_text(self._todo.pop()).strip())
        if not self._todo:
            self._timer.stop()
        self._show_count()

    def _show_count(self) -> None:
        text = tr("ai.count", n=f"{self._chars:,}") + (" …" if self._todo else "")
        if not self._todo and not self._chars:
            text = tr("ai.no_text")
        elif self._chars > ai.LONG:
            text += "\n" + tr("ai.long")
        self._show_info(text, self._chars > ai.LONG or not (self._todo or self._chars))

    def _show_info(self, text: str, warn: bool = False) -> None:
        self.info.setText(text)
        self.info.setStyleSheet(ERROR_STYLE if warn else "")

    # --- OK ---
    def problem(self) -> str:
        """Why OK can't be accepted yet ("" if it can)."""
        if self.task.currentData() == ai.ASK and not self.question.toPlainText().strip():
            return tr("ai.no_question")
        try:
            self.pages()
        except ValueError as e:
            return str(e)
        if self._todo:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self._count_some(float("inf"))
            finally:
                QApplication.restoreOverrideCursor()
        return "" if self._chars or self.scope() == FILE else tr("ai.no_text")

    def accept(self) -> None:
        msg = self.problem()
        if msg:
            self.error.setText(msg)
            self.error.show()
            return
        super().accept()

    def done(self, result: int) -> None:
        self._timer.stop()
        super().done(result)


class ServicesDialog(QDialog):
    """The AI sites: a table of names and addresses, edited in place."""

    def __init__(self, parent: QWidget | None, services):
        super().__init__(parent)
        self.setWindowTitle(tr("ai.services_title"))
        box = QVBoxLayout(self)
        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels([tr("ai.name"), tr("ai.url")])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        box.addWidget(self.table)
        row = QHBoxLayout()
        for key, slot in (("ai.add", self.add), ("ai.remove", self.remove), ("ai.defaults", self.restore)):
            b = QPushButton(tr(key), self)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, s=slot: s())
            row.addWidget(b)
        row.addStretch(1)
        box.addLayout(row)
        self.error = QLabel(self)
        self.error.setWordWrap(True)
        self.error.setStyleSheet(ERROR_STYLE)
        self.error.hide()
        box.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        for name, url in services:
            self._append(name, url)
        self.table.itemChanged.connect(lambda _i: self.error.hide())
        self.resize(520, 320)

    def _append(self, name: str, url: str) -> int:
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(name))
        self.table.setItem(r, 1, QTableWidgetItem(url))
        return r

    def rows(self) -> list[tuple[str, str]]:
        """Non-empty rows as typed."""
        cells = [tuple(self.table.item(r, c).text().strip() for c in (0, 1)) for r in range(self.table.rowCount())]
        return [c for c in cells if any(c)]

    def add(self) -> None:
        r = self._append("", "https://")
        self.table.setCurrentCell(r, 0)
        self.table.editItem(self.table.item(r, 0))

    def remove(self) -> None:
        if self.table.currentRow() >= 0:
            self.table.removeRow(self.table.currentRow())

    def restore(self) -> None:
        """Add the default sites that are missing; the user's own stay."""
        names = [n for n, _ in self.rows()]
        for name, url in ai.SERVICES:
            if name not in names:
                self._append(name, url)

    def services(self) -> list[tuple[str, str]]:
        return ai.clean_services(self.rows())

    def accept(self) -> None:
        self.table.setCurrentItem(None)      # commits a cell that is still being edited
        rows = self.rows()
        if not rows or len(self.services()) != len(rows) or not all(n and ai.clean_url(u) for n, u in rows):
            self.error.setText(tr("ai.bad_service"))
            self.error.show()
            return
        super().accept()
