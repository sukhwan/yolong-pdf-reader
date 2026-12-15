"""Slideshow (session 12.6): the current tab full screen, one page at a time on black, fitted to the screen.

Keys: Right/Down/PageDown/Space/Enter or click/wheel down -> next; Left/Up/PageUp/Backspace or right-click/wheel up
-> previous; Home/End; Esc ends (as does going past the last page). The cursor hides after a moment without moving.
Pages go through PdfDocument.render() -- the screen path, so edits and unsaved annotations show -- on the UI
thread (a page takes tens of ms); the next page is rendered ahead once the current one is shown.
The screen stays on and the computer awake during the show (keep_screen_on).
finished(page) reports the last page shown, so the window can return to it.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QWidget

HIDE_CURSOR_MS = 2000
NEXT_KEYS = {Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_PageDown, Qt.Key.Key_Space,
             Qt.Key.Key_Return, Qt.Key.Key_Enter}
PREV_KEYS = {Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_PageUp, Qt.Key.Key_Backspace}

ES_CONTINUOUS, ES_DISPLAY_REQUIRED, ES_SYSTEM_REQUIRED = 0x80000000, 0x2, 0x1


def keep_screen_on(on: bool) -> int:
    """Ask Windows not to turn off the screen or sleep when idle; returns the state before (0: failed).

    The request belongs to the calling thread (always the UI thread) and ends with the process at the latest; the
    user's power settings are not changed."""
    if sys.platform != "win32":
        return 0
    import ctypes
    call = ctypes.WinDLL("kernel32").SetThreadExecutionState
    call.argtypes, call.restype = [ctypes.c_uint32], ctypes.c_uint32
    return call(ES_CONTINUOUS | (ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED if on else 0))


class Slideshow(QWidget):
    finished = Signal(int)

    def __init__(self, doc, page: int = 0):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMouseTracking(True)
        self._doc = doc
        self._page = max(0, min(page, doc.page_count - 1))
        self._images: dict[int, QImage] = {}      # page -> image at the current screen size (a few kept)
        self._size = None
        self._ahead = QTimer(self, singleShot=True, timeout=self._render_ahead)
        self._hide = QTimer(self, singleShot=True, interval=HIDE_CURSOR_MS,
                            timeout=lambda: self.setCursor(Qt.CursorShape.BlankCursor))

    def page(self) -> int:
        return self._page

    def start(self, screen=None) -> None:
        if screen is not None:
            self.setScreen(screen)
            self.setGeometry(screen.geometry())
        self.showFullScreen()
        self.activateWindow()
        self.setFocus()
        self._hide.start()
        keep_screen_on(True)

    # --- Rendering ---
    def image(self, index: int) -> QImage | None:
        """The page fitted to the widget (device pixels); cached for the current size."""
        dpr = self.devicePixelRatioF()
        size = (round(self.width() * dpr), round(self.height() * dpr))
        if size != self._size:
            self._images.clear()
            self._size = size
        img = self._images.get(index)
        if img is None and size[0] > 0 and size[1] > 0:
            w, h = self._doc.page_size(index)
            scale = min(size[0] / w, size[1] / h)
            try:
                r = self._doc.render(index, scale)
                img = QImage(r.samples, r.width, r.height, r.stride, QImage.Format.Format_RGB888).copy()
                img.setDevicePixelRatio(dpr)
            except Exception:       # a broken page shows as black instead of ending the show
                img = QImage()
            for old in [k for k in self._images if abs(k - index) > 1]:
                del self._images[old]
            self._images[index] = img
        return img

    def _render_ahead(self) -> None:
        nxt = self._page + 1
        if nxt < self._doc.page_count:
            self.image(nxt)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("black"))
        img = self.image(self._page)
        if img is not None and not img.isNull():
            w, h = img.width() / img.devicePixelRatio(), img.height() / img.devicePixelRatio()
            p.drawImage(QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), img)
        p.end()
        self._ahead.start(0)

    # --- Navigation ---
    def go(self, index: int) -> None:
        if index >= self._doc.page_count:
            self.close()                # past the last page ends the show
            return
        index = max(0, index)
        if index != self._page:
            self._page = index
            self.update()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.close()
        elif key in NEXT_KEYS:
            self.go(self._page + 1)
        elif key in PREV_KEYS:
            self.go(self._page - 1)
        elif key == Qt.Key.Key_Home:
            self.go(0)
        elif key == Qt.Key.Key_End:
            self.go(self._doc.page_count - 1)
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.go(self._page + 1)
        elif event.button() == Qt.MouseButton.RightButton:
            self.go(self._page - 1)

    def wheelEvent(self, event) -> None:
        dy = event.angleDelta().y()
        if dy:
            self.go(self._page + (1 if dy < 0 else -1))

    def mouseMoveEvent(self, event) -> None:
        self.unsetCursor()
        self._hide.start()

    def closeEvent(self, event) -> None:
        self._ahead.stop()
        self._hide.stop()
        keep_screen_on(False)
        self.finished.emit(self._page)
        super().closeEvent(event)
