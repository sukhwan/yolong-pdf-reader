"""FormToolMixin for PageView (session 19.6): filling in form fields with the mouse and the keyboard.

Works with the select and hand tools (LINK_TOOLS), there is no tool of its own. Fields are tinted light blue while
painting (screen only). A click on a check box or radio button switches it; on a text field or choice it opens an
editor widget (_editor, child of the viewport) right over the field. Tab / Shift+Tab, Enter and a click elsewhere
keep the value, Esc drops it. _form_focus = (page, idx) is the field the keyboard is on; Tab goes on from there, and
Space switches a button. The window changes the document (formFilled) and calls finish_form() before it runs any
command, so a value still in the editor is never left out of a save or a print.

After the value is kept, the editor stays where it is (_ghost) until the page is rendered again: no flash of the old
value.
"""
from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtCore import QEvent, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QPainter, QPen, QTextCursor
from PySide6.QtWidgets import QAbstractItemView, QApplication, QComboBox, QLineEdit, QListWidget, QPlainTextEdit

from core.forms import BUTTONS, CHECK, COMBO, LIST, OFF, RADIO, TEXT

TINT = QColor(206, 228, 255)            # multiplied with the page: white paper gets this color, text stays dark
TINT_NIGHT = QColor(90, 160, 255, 70)
FOCUS = QColor(0, 120, 215)
STYLE = "border: 1px solid #0078d7; background: white; color: black; selection-background-color: #0078d7;"
ROWS = "QListWidget::item { padding: 0; border: 0; } QListWidget::item:selected { background: #0078d7; color: white; }"
GHOST_MS = 1500


class FormToolMixin:
    _form_press = None       # (press position, page, idx) until released or dragged away
    _form_focus: tuple[int, int] | None = None
    _editor = None           # the open editor widget, for the field _form_focus
    _ghost = None            # (editor widget that shows the new value until the page is rendered, page)
    _hover = False           # the cursor has the shape for a field or link
    _field_rects: dict | None = None         # page -> [(idx, display rect)]

    # ---------------- Fields ----------------
    def form_at(self, pos):
        """(page, core.forms.FormField) under a widget position, None without one or with another tool."""
        hit = self.page_at(pos) if self._fills_forms() else None
        field = self._doc.form_field_at(*hit) if hit else None
        return (hit[0], field) if field else None

    def form_focus(self) -> tuple[int, int] | None:
        return self._form_focus

    def form_editor(self):
        """The editor widget of the field being edited, or None."""
        return self._editor

    def _reset_form(self) -> None:
        """The document or its page list changed: forget the editor and everything kept by page number."""
        self._close_editor()
        self._drop_ghost()
        self._form_focus = self._form_press = self._field_rects = None

    def _rects_of(self, page: int) -> list:
        if self._field_rects is None:
            self._field_rects = {}
        if page not in self._field_rects:
            self._field_rects[page] = [(f.idx, self._doc.form_rect(page, f)) for f in self._doc.form_fields(page)]
        return self._field_rects[page]

    def _field_box(self, page: int, idx: int) -> QRectF | None:
        """A field on the widget, None if its page is not in the layout."""
        if page not in self._lay().rects:
            return None
        rect = next((r for i, r in self._rects_of(page) if i == idx), None)
        return self._on_widget(page, rect) if rect else None

    def _on_widget(self, page: int, rect) -> QRectF:
        ox, oy = self._origin()
        return self._match_rect(page, rect).translated(ox - self.horizontalScrollBar().value(), oy - self._voffset())

    def _paint_fields(self, p: QPainter, page: int) -> None:
        for idx, rect in self._rects_of(page):
            box = self._on_widget(page, rect)
            if self._night:
                p.fillRect(box, TINT_NIGHT)
            else:
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
                p.fillRect(box, TINT)
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            if self._form_focus == (page, idx) and self._editor is None:
                p.save()
                p.setPen(QPen(FOCUS, 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(box.adjusted(-2, -2, 2, 2))
                p.restore()

    # ---------------- Going to a field ----------------
    def open_field(self, page: int, idx: int, click: bool = True) -> None:
        """Put the keyboard on a field: text and choices get their editor; a click also switches a button."""
        self.finish_form()
        field = self._doc.form_field(page, idx) if self._doc else None
        if field is None:
            return
        self._form_focus = (page, idx)
        if not click:
            self.show_match(SimpleNamespace(page=page, rect=self._doc.form_rect(page, field)))
        if field.kind in BUTTONS:
            self.setFocus()
            if click:
                self.formFilled.emit(page, idx, OFF if field.kind == CHECK and field.checked else field.on)
        else:
            self._open_editor(field, click)
        self.viewport().update()

    def move_field(self, step: int) -> None:
        """Tab: to the next (step 1) or previous (-1) field, on another page if need be. Behind the last one the
        keyboard goes back to the page. A group of radio buttons counts as one field."""
        if self._form_focus is None or not self._doc:
            return
        page, idx = self._form_focus
        here = self._doc.form_field(page, idx)
        fields = self._doc.form_fields(page)
        k = next((i for i, f in enumerate(fields) if f.idx == idx), 0) + step
        while True:
            while 0 <= k < len(fields):
                f = fields[k]
                if not (f.kind == RADIO and here and f.field == here.field):
                    if f.kind == RADIO:              # the one chosen, else the first of the group
                        group = [g for g in fields if g.field == f.field]
                        f = next((g for g in group if g.checked), group[0])
                    self.open_field(page, f.idx, click=False)
                    return
                k += step
            page += step
            if not 0 <= page < self.page_count():
                self._leave_form()
                return
            fields = self._doc.form_fields(page)
            k = 0 if step > 0 else len(fields) - 1

    def _leave_form(self) -> None:
        self._form_focus = None
        self.setFocus()
        self.viewport().update()

    def focusNextPrevChild(self, forward: bool) -> bool:
        if self._form_focus is not None and self._fills_forms():
            self.move_field(1 if forward else -1)
            return True
        return super().focusNextPrevChild(forward)

    def _form_key(self, key) -> bool:
        """Keys of the page view while the keyboard is on a field without an open editor."""
        if self._form_focus is None or not self._fills_forms():
            return False
        page, idx = self._form_focus
        field = self._doc.form_field(page, idx)
        if field is None:
            self._form_focus = None
            return False
        arrows = {Qt.Key.Key_Right: 1, Qt.Key.Key_Down: 1, Qt.Key.Key_Left: -1, Qt.Key.Key_Up: -1}
        if key == Qt.Key.Key_Escape:
            self._leave_form()
        elif key == Qt.Key.Key_Space or (key in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                                         and field.kind not in BUTTONS):
            self.open_field(page, idx)
        elif key in arrows and field.kind == RADIO:
            group = [f.idx for f in self._doc.form_fields(page) if f.field == field.field]
            self.open_field(page, group[(group.index(idx) + arrows[key]) % len(group)])
        else:
            return False
        return True

    # ---------------- Mouse ----------------
    def _form_release(self, pos) -> None:
        _, page, idx = self._form_press
        self._form_press = None
        hit = self.form_at(pos)
        if hit and (hit[0], hit[1].idx) == (page, idx):
            self.open_field(page, idx)

    def _hover_cursor(self, pos) -> bool:
        """Cursor over a field. False if there is none under pos."""
        hit = self.form_at(pos)
        if hit:
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor if hit[1].kind == TEXT
                                      else Qt.CursorShape.PointingHandCursor)
        return bool(hit)

    # ---------------- Editor ----------------
    def _open_editor(self, field, click: bool) -> None:
        self._drop_ghost()
        box = self.viewport()
        if field.kind == COMBO:
            w = QComboBox(box)
            w.setEditable(field.editable)
            if not any(export == "" or label == "" for export, label in field.options):
                w.addItem("", "")                    # to clear the field
            for export, label in field.options:
                w.addItem(label, export)
            k = w.findData(field.value)
            if k < 0:
                k = w.findText(field.value)
            w.setCurrentIndex(k)
            if field.editable:
                w.setEditText(field.shown)
            w.activated.connect(lambda _i, e=w: QTimer.singleShot(0, lambda: self._finish_if(e)))
        elif field.kind == LIST:
            w = QListWidget(box)
            for export, label in field.options:
                w.addItem(label)
                w.item(w.count() - 1).setData(Qt.ItemDataRole.UserRole, export)
            if field.multi:                          # a click adds or removes one
                w.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
            else:
                w.itemClicked.connect(lambda _i, e=w: QTimer.singleShot(0, lambda: self._finish_if(e)))
            for i in range(w.count()):
                w.item(i).setSelected(w.item(i).data(Qt.ItemDataRole.UserRole) in field.value)
        elif field.multiline:
            w = QPlainTextEdit(field.value, box)
            w.moveCursor(QTextCursor.MoveOperation.End)
        else:
            w = QLineEdit(field.value, box)
            if field.maxlen:
                w.setMaxLength(field.maxlen)
            if field.password:
                w.setEchoMode(QLineEdit.EchoMode.Password)
            w.setAlignment({1: Qt.AlignmentFlag.AlignHCenter, 2: Qt.AlignmentFlag.AlignRight}.get(
                field.align, Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter)
            if not click:
                w.selectAll()
        if field.kind != COMBO:
            w.setStyleSheet(f"{type(w).__name__} {{ {STYLE} }} {ROWS}")
        self._editor, self._editor_field = w, field
        changed = w.currentTextChanged if field.kind == COMBO else (
            w.itemSelectionChanged if field.kind == LIST else w.textChanged)
        changed.connect(self.formTyped)
        w.installEventFilter(self)
        self._place_editor()
        w.show()
        w.setFocus()
        if field.kind == COMBO and click:
            w.showPopup()

    def _place_editor(self) -> None:
        """Keep the editor over its field (called again after scrolling and zooming)."""
        w = self._editor
        if w is None:
            return
        box = self._field_box(*self._form_focus)
        if box is None:                              # another page is shown now
            self.finish_form()
            return
        field, (page, _) = self._editor_field, self._form_focus
        scale = self._lay().rects[page][2] / self._sizes[page][0]
        line = field.size or (12.0 if field.multiline or field.kind == LIST else box.height() / scale / 1.3)
        font = QApplication.font()
        font.setPixelSize(max(9, min(round(line * scale), 200)))
        if font != w.font():
            w.setFont(font)
        low = w.fontMetrics().height() + (8 if field.kind == COMBO else 4)
        width, height = max(box.width(), 40.0), max(box.height(), low)
        if field.kind != LIST and not field.multiline and box.height() > 3 * box.width():
            width, height = 200.0, low               # text running up or down the page: type it upright
        if field.kind == LIST:
            height = max(height, min(len(field.options), 4) * low)
        geometry = QRect(round(box.x()), round(box.y()), round(width), round(height))
        if geometry != w.geometry():
            w.setGeometry(geometry)

    def _editor_value(self):
        w, field = self._editor, self._editor_field
        if field.kind == COMBO:
            if not field.editable:
                return w.currentData() if w.currentIndex() >= 0 else field.value
            text = w.currentText()
            k = w.findText(text, Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchCaseSensitive)
            return w.itemData(k) if k >= 0 else text
        if field.kind == LIST:
            return tuple(w.item(i).data(Qt.ItemDataRole.UserRole) for i in range(w.count()) if w.item(i).isSelected())
        text = w.toPlainText() if field.multiline else w.text()
        return text[:field.maxlen] if field.maxlen else text

    def form_changed(self) -> bool:
        """True if the open editor holds a value the document doesn't have yet."""
        return self._editor is not None and self._editor_value() != self._editor_field.value

    def finish_form(self) -> None:
        """Keep the value of the open editor (if any) and close it."""
        if self._editor is None:
            return
        if self._editor.hasFocus():
            QGuiApplication.inputMethod().commit()   # a Korean syllable still being composed
        value, (page, idx) = self._editor_value(), self._form_focus
        changed = value != self._editor_field.value
        self._close_editor(page if changed else None)
        if changed:
            self.formFilled.emit(page, idx, value)

    def _finish_if(self, editor) -> None:
        if editor is self._editor:
            self.finish_form()

    def _close_editor(self, ghost_page: int | None = None) -> None:
        w, self._editor = self._editor, None         # first: hiding it sends a focus event
        if w is None:
            return
        w.removeEventFilter(self)
        if w.hasFocus():
            self.setFocus()
        if ghost_page is None:
            w.hide()
            w.deleteLater()
        else:
            self._drop_ghost()
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._ghost = (w, ghost_page)
            QTimer.singleShot(GHOST_MS, lambda: self._ghost and self._ghost[0] is w and self._drop_ghost())
        self.formTyped.emit()
        self.viewport().update()

    def _drop_ghost(self, page: int | None = None) -> None:
        if self._ghost and page in (None, self._ghost[1]):
            (w, _), self._ghost = self._ghost, None
            w.hide()
            w.deleteLater()

    def _editor_event(self, event) -> bool:
        """Event filter of the editor. True = handled."""
        kind = event.type()
        if kind == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) and not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.finish_form()
                self.move_field(-1 if key == Qt.Key.Key_Backtab else 1)
                return True
            if key == Qt.Key.Key_Escape:
                self._close_editor()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
                    not self._editor_field.multiline or event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                self.finish_form()
                return True
        elif kind == QEvent.Type.ShortcutOverride:
            w = self._editor
            if event.matches(QKeySequence.StandardKey.Undo):
                if (isinstance(w, QLineEdit) and not w.isUndoAvailable()) or (
                        isinstance(w, QPlainTextEdit) and not w.document().isUndoAvailable()):
                    event.ignore()                   # nothing typed here: undo in the document
                    return True
            elif (not event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
                    and not Qt.Key.Key_F1 <= event.key() <= Qt.Key.Key_F35):
                event.accept()                       # e.g. Delete must not delete the page
                return True
        elif kind == QEvent.Type.FocusOut:
            if event.reason() not in (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason):
                # later: the editor still has to take over a syllable being composed
                QTimer.singleShot(0, lambda e=self._editor: self._finish_if(e))
        elif kind == QEvent.Type.Wheel and isinstance(self._editor, QComboBox):
            event.ignore()                           # scroll the page instead of changing the choice
            return True
        return False
