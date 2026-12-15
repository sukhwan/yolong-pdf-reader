"""Search tab of the side panel (Ctrl+F), like the navigation pane of a word processor: a search box, the
result count and a list of every hit with its page and the text around it (click to go there).

Each tab keeps its search state in PageView.search_state. The panel shows the state of the current tab (set_view),
and searching runs in the background with core.search.SearchJob (one at a time).
The main window shows the panel through reveal() and hides it again through conceal() (callbacks it sets).
Switching tabs cancels a running search; an unfinished search restarts when you come back.
Worker-thread callbacks reach the UI thread via signals, and stale results are dropped by generation number (_job_id).
"""
from __future__ import annotations

import html

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QStyle,
                               QStyledItemDelegate, QStyleOptionViewItem, QToolButton, QVBoxLayout, QWidget)

from core.i18n import tr
from core.search import SearchJob

DEBOUNCE_MS = 300
MAX_LIST = 1000          # hits listed; F3 and the page highlights still use every hit
HTML_ROLE = Qt.ItemDataRole.UserRole + 1
MAX_LINES = 2            # every result row is this many lines high (the snippet is clipped to it)
BEFORE_CHARS = 18        # context shown before the hit (the rest of the line follows the hit)


def snippet(m) -> str:
    """Rich text of one result: page label, then the hit in bold inside its line."""
    before = m.before if len(m.before) <= BEFORE_CHARS else "…" + m.before[-BEFORE_CHARS:]
    after = m.after + ("…" if m.after else "")
    return (f'<span style="color:#7a7a7a">{html.escape(tr("search.page_label", page=m.page + 1))}</span>'
            f"&nbsp; {html.escape(before)}<b>{html.escape(m.hit)}</b>{html.escape(after)}")


class _Snippets(QStyledItemDelegate):
    """Draws a result's rich text, wrapped to the list width and clipped to MAX_LINES lines. Every row has the
    same height (uniform item sizes): Qt then asks Python for a size once, not for every row on every update;
    each such call waits for the search thread to hand over the interpreter lock, which froze the UI."""

    def _doc(self, option, index, width: int) -> QTextDocument:
        d = QTextDocument()
        d.setDefaultFont(option.font)
        d.setDocumentMargin(3)
        d.setHtml(index.data(HTML_ROLE) or "")
        d.setTextWidth(max(40, width))
        return d

    def _max_height(self, option) -> int:
        return option.fontMetrics.lineSpacing() * MAX_LINES + 6

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget else None
        if style is not None:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        d = self._doc(opt, index, opt.rect.width())
        painter.save()
        painter.translate(opt.rect.topLeft())
        painter.setClipRect(QRect(0, 0, opt.rect.width(), opt.rect.height()))
        d.drawContents(painter)
        painter.restore()

    def sizeHint(self, option, index):
        view = self.parent()
        width = view.viewport().width() if view is not None else 200
        return QSize(width, self._max_height(option))


class _Edit(QLineEdit):
    stepRequested = Signal(int)   # +1 next, -1 previous
    escaped = Signal()

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            shift = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            self.stepRequested.emit(-1 if shift else 1)
        elif key == Qt.Key.Key_Escape:
            self.escaped.emit()
        else:
            super().keyPressEvent(event)


class SearchPanel(QWidget):
    _batchFound = Signal(int, object)   # worker thread -> UI thread
    _finished = Signal(int, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._view = None
        self._job: SearchJob | None = None
        self._cancelled: list[SearchJob] = []   # cancelled jobs whose thread may still hold the file open
        self._job_id = 0
        self._syncing = False
        self._jump = True        # go to the first hit of the running search
        self._unseen = False     # the current hit was chosen without going there
        self.reveal = lambda: None        # set by the main window: show the side panel on this tab
        self.conceal = lambda: None       # set by the main window: put the side panel back as it was
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.setSpacing(4)
        lay = QHBoxLayout()
        lay.setSpacing(2)
        self.edit = _Edit(self)
        self.edit.setPlaceholderText(tr("search.placeholder"))
        self.edit.setToolTip(tr("search.placeholder"))
        self.edit.setClearButtonEnabled(True)
        lay.addWidget(self.edit, 1)
        self.prev_btn = self._button("▲", tr("search.prev_tip"), lambda: self.step(-1))
        self.next_btn = self._button("▼", tr("search.next_tip"), lambda: self.step(1))
        lay.addWidget(self.prev_btn)
        lay.addWidget(self.next_btn)
        lay.addWidget(self._button("✕", tr("search.close_tip"), self.close_bar))
        outer.addLayout(lay)
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        self.results = QListWidget(self)
        self.results.setItemDelegate(_Snippets(self.results))
        self.results.setUniformItemSizes(True)
        self.results.setResizeMode(QListView.ResizeMode.Adjust)     # rewrap rows when the panel is resized
        self.results.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setStyleSheet("QListWidget::item { border-bottom: 1px solid #e6e6e6; }"
                                   "QListWidget::item:selected { background: #dcdcdc; color: black; }")
        self.results.currentRowChanged.connect(self._on_row)
        self.results.itemClicked.connect(lambda it: self._on_row(self.results.row(it)))
        outer.addWidget(self.results, 1)
        self._debounce = QTimer(self, singleShot=True, interval=DEBOUNCE_MS,
                                timeout=self.start_search)
        self.edit.textEdited.connect(lambda _: self._debounce.start())
        self.edit.stepRequested.connect(self.step)
        self.edit.escaped.connect(self.close_bar)
        self._batchFound.connect(self._on_batch)
        self._finished.connect(self._on_finished)

    def _button(self, text, tip, slot) -> QToolButton:
        b = QToolButton(self)
        b.setText(text)
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.clicked.connect(slot)
        return b

    # ---------------- Public API ----------------
    def state(self):
        return self._view.search_state if self._view is not None else None

    def is_busy(self) -> bool:
        return self._job is not None

    def set_view(self, view) -> None:
        """The current tab changed. Cancel a running search and show the new tab's state."""
        self._cancel_job()
        self._debounce.stop()
        self._unseen = False
        self._view = view
        st = self.state()
        self.edit.setText(st.query if st else "")
        self._fill()
        if st is not None and not st.done and self.isVisible():
            self.start_search()      # restart the cancelled search
        self._refresh()

    def open(self) -> None:
        if self._view is None:
            return
        self.reveal()
        self.edit.setFocus()
        self.edit.selectAll()
        st = self.state()
        if st.query and not st.done:
            self.start_search()

    def close_bar(self) -> None:
        """Close the search: clear the current tab's search, put the side panel back and focus the document."""
        self._cancel_job()
        self._debounce.stop()
        st = self.state()
        if st is not None:
            st.reset()
            self._view.update_search()
            self._view.setFocus()
        self.edit.clear()
        self.results.clear()
        self.conceal()
        self._refresh()

    def start_search(self, jump: bool = True) -> None:
        """Search for the text of the edit field; jump False keeps the view where it is (document edited)."""
        self._debounce.stop()
        self._jump, self._unseen = jump, False
        st = self.state()
        if st is None:
            return
        self._cancel_job()
        text = self.edit.text()
        st.reset(text, self._view.page())
        self.results.clear()
        self._view.update_search()
        if not st.done:
            self._job_id += 1
            jid = self._job_id
            self._job = SearchJob(self._view.document(), text,
                                  lambda b: self._batchFound.emit(jid, b),
                                  lambda ok: self._finished.emit(jid, ok)).start()
        self._refresh()

    def step(self, d: int) -> None:
        """Go to the next (+1) / previous (-1) match. Starts a new search if the query changed."""
        st = self.state()
        if st is None:
            return
        if not self.isVisible():
            self.open()
            if not st.query:
                return
        if self.edit.text() != st.query or (not st.done and self._job is None):
            self.start_search()
            return
        m = st.current() if self._unseen and d > 0 else st.step(d)
        self._unseen = False
        if m is not None:
            self._view.show_match(m)
            self._view.update_search()
        self._refresh()

    # ---------------- Internal ----------------
    def _cancel_job(self) -> None:
        if self._job is not None:
            self._job.cancel()
            self._cancelled = [j for j in self._cancelled if j.alive()] + [self._job]
            self._job = None
        self._job_id += 1          # also ignore results already queued

    def _on_batch(self, jid: int, batch) -> None:
        if jid != self._job_id or self._view is None:
            return
        st = self.state()
        self._append(batch)
        if st.add(batch):
            self._first_hit(st)
        self._view.update_search()
        self._refresh()

    def _first_hit(self, st) -> None:
        if self._jump:
            self._view.show_match(st.current())
        else:
            self._unseen = True         # F3 goes there first

    def _on_finished(self, jid: int, ok: bool) -> None:
        if jid != self._job_id or self._view is None:
            return
        self._job = None
        st = self.state()
        if ok:
            if st.finish():
                self._first_hit(st)
                self._view.update_search()
        else:
            st.done = True
        self._refresh()

    def _append(self, batch) -> None:
        room = MAX_LIST - self.results.count()
        for m in batch[:max(0, room)]:
            item = QListWidgetItem()
            item.setData(HTML_ROLE, snippet(m))
            self.results.addItem(item)

    def _fill(self) -> None:
        """List the current tab's results (after a tab switch)."""
        self.results.clear()
        st = self.state()
        if st is not None:
            self._append(st.matches)

    def _on_row(self, row: int) -> None:
        """A result was clicked or chosen with the arrow keys: go there."""
        st = self.state()
        if self._syncing or st is None or not 0 <= row < len(st.matches):
            return
        st.index = row
        self._unseen = False
        self._view.show_match(st.current())
        self._view.update_search()
        self._refresh()

    def _refresh(self) -> None:
        st = self.state()
        text = st.label() if st else ""
        if st and len(st.matches) > MAX_LIST:
            text += "\n" + tr("search.list_limit", n=MAX_LIST)
        self.status.setText(text)
        has = bool(st and st.matches)
        self.prev_btn.setEnabled(has)
        self.next_btn.setEnabled(has)
        row = st.index if st and st.index < self.results.count() else -1
        if self.results.currentRow() != row:
            self._syncing = True
            self.results.setCurrentRow(row)
            self._syncing = False
        if row >= 0:
            self.results.scrollToItem(self.results.item(row))

    def release(self, timeout: float = 10.0) -> None:
        """Stop every search thread and wait until they have closed the file (before saving). Earlier cancelled
        searches count too: one may still be in reopen() or on its last page, and Windows refuses to replace an
        open file."""
        self._cancel_job()
        self.wait_cancelled(timeout)

    def wait_cancelled(self, timeout: float = 10.0) -> None:
        """Wait for the threads of cancelled searches (any tab) to close their file copies."""
        import time
        deadline = time.monotonic() + timeout
        for job in self._cancelled:
            job.join(max(0.0, deadline - time.monotonic()))
        self._cancelled = [j for j in self._cancelled if j.alive()]

    def document_changed(self) -> None:
        """The current tab's document was edited or saved: results (page numbers, coordinates) are stale, so search again."""
        st = self.state()
        if st is None or not st.query:
            return
        if self.isVisible():
            self.start_search(jump=False)
        else:
            self._cancel_job()
            st.reset()
            self._view.update_search()
            self._refresh()

    def shutdown(self) -> None:
        self._cancel_job()
