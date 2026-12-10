"""Find bar (Ctrl+F).

Each tab keeps its search state in PageView.search_state. The bar shows the state of the current tab (set_view),
and searching runs in the background with core.search.SearchJob (one at a time).
Switching tabs cancels a running search; an unfinished search restarts when you come back.
Worker-thread callbacks reach the UI thread via signals, and stale results are dropped by generation number (_job_id).
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QToolButton, QWidget

from core.i18n import tr
from core.search import SearchJob

DEBOUNCE_MS = 300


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


class SearchBar(QWidget):
    _batchFound = Signal(int, object)   # worker thread -> UI thread
    _finished = Signal(int, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._view = None
        self._job: SearchJob | None = None
        self._cancelled: list[SearchJob] = []   # cancelled jobs whose thread may still hold the file open
        self._job_id = 0
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.addWidget(QLabel(tr("search.label"), self))
        self.edit = _Edit(self)
        self.edit.setPlaceholderText(tr("search.placeholder"))
        self.edit.setFixedWidth(260)
        self.edit.setClearButtonEnabled(True)
        lay.addWidget(self.edit)
        self.prev_btn = self._button("▲", tr("search.prev_tip"), lambda: self.step(-1))
        self.next_btn = self._button("▼", tr("search.next_tip"), lambda: self.step(1))
        lay.addWidget(self.prev_btn)
        lay.addWidget(self.next_btn)
        self.status = QLabel(self)
        lay.addWidget(self.status)
        lay.addStretch(1)
        lay.addWidget(self._button("✕", tr("search.close_tip"), self.close_bar))
        self._debounce = QTimer(self, singleShot=True, interval=DEBOUNCE_MS,
                                timeout=self.start_search)
        self.edit.textEdited.connect(lambda _: self._debounce.start())
        self.edit.stepRequested.connect(self.step)
        self.edit.escaped.connect(self.close_bar)
        self._batchFound.connect(self._on_batch)
        self._finished.connect(self._on_finished)
        self.hide()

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
        self._view = view
        st = self.state()
        self.edit.setText(st.query if st else "")
        if st is not None and not st.done and self.isVisible():
            self.start_search()      # restart the cancelled search
        self._refresh()

    def open(self) -> None:
        if self._view is None:
            return
        self.show()
        self.edit.setFocus()
        self.edit.selectAll()
        st = self.state()
        if st.query and not st.done:
            self.start_search()

    def close_bar(self) -> None:
        """Close the bar: clear the current tab's search and focus the document."""
        self._cancel_job()
        self._debounce.stop()
        st = self.state()
        if st is not None:
            st.reset()
            self._view.update_search()
            self._view.setFocus()
        self.edit.clear()
        self.hide()
        self._refresh()

    def start_search(self) -> None:
        self._debounce.stop()
        st = self.state()
        if st is None:
            return
        self._cancel_job()
        text = self.edit.text()
        st.reset(text, self._view.page())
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
        m = st.step(d)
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
        if st.add(batch):
            self._view.show_match(st.current())
        self._view.update_search()
        self._refresh()

    def _on_finished(self, jid: int, ok: bool) -> None:
        if jid != self._job_id or self._view is None:
            return
        self._job = None
        st = self.state()
        if ok:
            if st.finish():
                self._view.show_match(st.current())
                self._view.update_search()
        else:
            st.done = True
        self._refresh()

    def _refresh(self) -> None:
        st = self.state()
        self.status.setText(st.label() if st else "")
        has = bool(st and st.matches)
        self.prev_btn.setEnabled(has)
        self.next_btn.setEnabled(has)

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
            self.start_search()
        else:
            self._cancel_job()
            st.reset()
            self._view.update_search()
            self._refresh()

    def shutdown(self) -> None:
        self._cancel_job()
