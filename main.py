"""Yolong PDF Reader entry point.

For a fast start the window is shown first; PyMuPDF is imported when a file is opened (or right after the window appears).
"""
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from app import single_instance


class _Relay(QObject):
    """Moves file paths from the single-instance thread to the UI thread (queued signal)."""
    paths = Signal(list)


def main() -> int:
    files = [a for a in sys.argv[1:] if not a.startswith("-")]
    # Already running? Hand the files over (that window opens them, or switches to the tab of an open one)
    relay = _Relay()
    if single_instance.claim(files, relay.paths.emit) is None:
        return 0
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
    relay.paths.connect(win.handover)     # a bound method of the window: queued to the UI thread

    if files:
        QTimer.singleShot(0, lambda: win.open_paths(files))
    else:
        # Once the window is up and idle, preload the PDF engine so the first open is fast
        QTimer.singleShot(300, lambda: __import__("core.document"))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
