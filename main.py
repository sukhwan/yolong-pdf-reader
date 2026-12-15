"""Yolong PDF Reader entry point.

For a fast start the window is shown first; PyMuPDF is imported when a file is opened (or right after the window appears).
"""
import sys
from pathlib import Path

import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from app import single_instance


class _Relay(QObject):
    """Runs a message from a later start on the UI thread (queued signal) and hands the reply back."""
    request = Signal(object)

    def __init__(self):
        super().__init__()
        self.handler = None

    def ask(self, msg: dict) -> dict | None:
        """Called on the listening thread: wait for the window's answer. None if it doesn't answer in time
        (the window is busy or hung): the new start then opens the files in a window of its own."""
        box = {"msg": msg, "reply": None, "done": threading.Event(), "expired": False}
        self.request.emit(box)
        if not box["done"].wait(single_instance.REPLY_TIMEOUT):
            box["expired"] = True       # the window must not open the files as well when it gets to the message
            return None
        return box["reply"]

    def answer(self, box) -> None:
        if box["expired"]:
            return
        try:
            box["reply"] = self.handler(box["msg"])
        finally:
            box["done"].set()


def main() -> int:
    files = [a for a in sys.argv[1:] if not a.startswith("-")]
    # Already running? The window that has a file open shows it; other files go to the most recent window
    # (or to a new window of this process, View > Open Files In > New Window)
    from app.settings import Settings
    claimed = single_instance.claim(files, Settings().open_new_window())
    if claimed is None:
        return 0
    server, files = claimed
    app = QApplication(sys.argv)
    app.setApplicationName("Yolong PDF Reader")
    app.setOrganizationName("Yolong PDF Reader")
    icon = Path(__file__).resolve().parent / "resources" / "yolong_pdf.ico"  # made by tools/make_icon.py
    if icon.exists():
        from PySide6.QtGui import QIcon
        app.setWindowIcon(QIcon(str(icon)))

    from app.main_window import MainWindow
    win = MainWindow()
    win.show()
    if server is not None:
        relay = _Relay()
        relay.handler = win.handover
        relay.request.connect(relay.answer)     # relay lives on the UI thread: queued from the listener
        server.ready(relay.ask)

    if files:
        QTimer.singleShot(0, lambda: win.open_paths(files))
    else:
        # Once the window is up and idle, preload the PDF engine so the first open is fast
        QTimer.singleShot(300, lambda: __import__("core.document"))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
