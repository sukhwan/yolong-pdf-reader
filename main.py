"""Yolong PDF Reader entry point.

For a fast start the window is shown first; PyMuPDF is imported when a file is opened (or right after the window appears).
"""
import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication


def main() -> int:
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

    files = [a for a in sys.argv[1:] if not a.startswith("-")]
    if files:
        QTimer.singleShot(0, lambda: win.open_paths(files))
    else:
        # Once the window is up and idle, preload the PDF engine so the first open is fast
        QTimer.singleShot(300, lambda: __import__("core.document"))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
