"""CaptureMixin for MainWindow (session 18): copy a rectangle of a page as a picture.

The capture tool is one of the exclusive page tools (app/annotate.py), and stays on for more captures; Esc or
the button again brings back the tool used before. The picture is not a screen shot: the page is rendered again (PdfDocument.render(), so
rotation and unsaved annotations are included) at CAPTURE_DPI or the zoom on screen, whichever is finer, and the
dragged part is cut out. A menu at the mouse then asks where it goes: the clipboard or a PNG file.
"""
from __future__ import annotations

import os

from PySide6.QtGui import QCursor, QImage
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox

from app.icons import capture_icon
from core.i18n import tr
from ui.page_view import TOOL_CAPTURE, TOOL_SELECT

CAPTURE_DPI = 300
CAPTURE_MIN = 3.0      # a drag smaller than this (points) is a slip: nothing is captured


class CaptureMixin:
    _tool_before_capture = TOOL_SELECT

    def _build_capture_actions(self) -> None:
        self.a_capture = self._act(tr("act.capture"), self.set_capture_tool, "Ctrl+Shift+C", checkable=True)
        self.a_capture.setIcon(capture_icon())
        self.doc_actions.append(self.a_capture)

    def set_capture_tool(self, on: bool = True) -> None:
        if not on:
            self.end_capture()
            return
        view = self.view
        if view is None:
            self.a_capture.setChecked(False)
            return
        if view.tool() != TOOL_CAPTURE:
            self._tool_before_capture = view.tool()
        self._set_tool(TOOL_CAPTURE)
        view.setFocus()            # Esc reaches the window
        self.statusBar().showMessage(tr("status.capture_hint"), 5000)

    def end_capture(self) -> None:
        self._set_tool(self._tool_before_capture)
        self.statusBar().clearMessage()

    def capture_image(self, view, page: int, a, b) -> QImage | None:
        """The rectangle between the display points a and b of a page; None if it is too small."""
        x0, x1 = sorted((a[0], b[0]))
        y0, y1 = sorted((a[1], b[1]))
        if x1 - x0 < CAPTURE_MIN or y1 - y0 < CAPTURE_MIN:
            return None
        doc = view.document()
        w, _h = doc.page_size(page)
        r = doc.render(page, max(CAPTURE_DPI / 72, view.zoom() * self.devicePixelRatioF()))
        s = r.width / w            # a huge page is rendered smaller than asked
        left, top = round(x0 * s), round(y0 * s)
        full = QImage(r.samples, r.width, r.height, r.stride, QImage.Format.Format_RGB888)
        img = full.copy(left, top, max(1, min(round(x1 * s), r.width) - left),
                        max(1, min(round(y1 * s), r.height) - top))
        dots = round(s * 72 / 0.0254)      # real size when pasted into a document
        img.setDotsPerMeterX(dots)
        img.setDotsPerMeterY(dots)
        return img

    def capture(self, page: int, a, b) -> bool:
        view = self.view
        if view is None:
            return False
        img = self.capture_image(view, page, a, b)
        if img is None:
            return False
        target = self.ask_capture_target()
        if target == "file":
            return self._save_capture(view, page, img)
        if target != "copy":
            return False               # menu closed: nothing is kept
        QApplication.clipboard().setImage(img)
        self.statusBar().showMessage(tr("status.captured"), 4000)
        return True

    def capture_menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction(tr("capture.copy")).setData("copy")
        m.addAction(tr("capture.file")).setData("file")
        return m

    def ask_capture_target(self) -> str | None:
        """"copy", "file" or None (menu closed). Replaced in tests."""
        m = self.capture_menu()
        a = m.exec(QCursor.pos())
        m.deleteLater()
        return a.data() if a is not None else None

    def capture_name(self, view, page: int) -> str:
        """Suggested file: <document>_p3.png next to the document, _p3_2.png if that exists, ..."""
        base = f"{os.path.splitext(view.document().path)[0]}_p{page + 1}"
        path, n = base + ".png", 2
        while os.path.exists(path):
            path, n = f"{base}_{n}.png", n + 1
        return path

    def ask_capture_path(self, suggested: str) -> str | None:
        """Where to save the PNG. Replaced in tests."""
        dlg = QFileDialog(self, tr("dlg.save_capture"), suggested, tr("filter.png"))
        dlg.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dlg.setDefaultSuffix("png")        # added before the dialog asks about replacing a file
        dlg.selectFile(suggested)
        return dlg.selectedFiles()[0] if dlg.exec() else None

    def _save_capture(self, view, page: int, img: QImage) -> bool:
        path = self.ask_capture_path(self.capture_name(view, page))
        if not path:
            return False
        if not img.save(path, "PNG"):
            QMessageBox.warning(self, self.windowTitle(), tr("err.capture_save", path=path))
            return False
        self.statusBar().showMessage(tr("status.capture_saved", path=path), 5000)
        return True
