"""StampMixin for MainWindow (session 19): put stamp and signature pictures on a page.

Page > Stamp or Signature Image lists the recent pictures (only their paths and last sizes are kept in the settings)
and "Choose Image File"; choosing one turns the stamp tool on. Not in the toolbar: too rarely used (the user's
choice), so Esc or choosing another tool turns it off. core.stamps makes the finished PNG once, when
the picture is chosen; ui/stamp_tool.py does the mouse work. Not an electronic signature: just a picture.
"""
from __future__ import annotations

import os
from functools import lru_cache

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu

from core.i18n import tr
from ui.page_view import TOOL_STAMP

DEFAULT_SIDE = 71.0      # points, 2.5 cm: a bit more than a Korean corporate seal


@lru_cache(maxsize=16)
def _small_icon(path: str) -> QIcon:
    """Menu icon of a picture file, read at a small size (a phone photo has 12 megapixels)."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid():
        reader.setScaledSize(size.scaled(QSize(48, 48), Qt.AspectRatioMode.KeepAspectRatio))
    return QIcon(QPixmap.fromImage(reader.read()))


class StampMixin:
    _stamp: tuple[str, bytes] | None = None        # (path, finished PNG) of the picture in use

    def _build_stamp_actions(self) -> None:
        self.a_stamp = QAction(self)                # not shown anywhere: only says that the tool is on (_set_tool)
        self.a_stamp.setCheckable(True)
        self.stamp_menu = QMenu(tr("act.stamp"), self)
        self.stamp_menu.aboutToShow.connect(self._fill_stamp_menu)
        self.a_stamp_choose = self._act(tr("act.stamp_choose"), lambda: self.choose_stamp())
        self.a_stamp_clear = self._act(tr("act.stamp_clear"), self.set_stamp_clear, checkable=True)
        self.a_stamp_clear.setChecked(self.settings.stamp_clear())
        self.doc_actions.append(self.stamp_menu.menuAction())
        self._fill_stamp_menu()

    def _connect_stamp(self, view) -> None:
        view.stampRequested.connect(lambda page, pt, v=view: v is self.view and self.add_stamp(page, pt))
        view.stampChanged.connect(
            lambda page, k, rect, resized, v=view: v is self.view and self.change_stamp(page, k, rect, resized))
        view.stampDeleteRequested.connect(lambda page, k, v=view: v is self.view and self.delete_highlight(page, k))

    def _fill_stamp_menu(self) -> None:
        self.stamp_menu.clear()
        for path, _side in self.settings.stamps():
            if os.path.isfile(path):
                a = self.stamp_menu.addAction(_small_icon(path), os.path.basename(path).replace("&", "&&"))
                a.setCheckable(True)
                a.setChecked(self._stamp is not None and self._stamp[0] == path)
                a.triggered.connect(lambda _=False, p=path: self.use_stamp(p))
        self.stamp_menu.addAction(self.a_stamp_choose)
        self.stamp_menu.addSeparator()
        self.stamp_menu.addAction(self.a_stamp_clear)

    # --- Which picture ---
    def ask_stamp_path(self) -> str:
        """Image file to use ("" if cancelled). Replaced in tests."""
        recent = self.settings.stamps()
        path, _ = QFileDialog.getOpenFileName(self, tr("menu.stamp"), recent[0][0] if recent else "",
                                              tr("filter.wm_image"))
        return path

    def choose_stamp(self) -> bool:
        path = self.ask_stamp_path()
        return bool(path) and self.use_stamp(os.path.abspath(path))

    def use_stamp(self, path: str) -> bool:
        """Load the picture and turn the tool on; a click on a page then puts it there."""
        if not self._load_stamp(path):
            return False
        self._start_stamp_tool()
        return True

    def _load_stamp(self, path: str) -> bool:
        from core import stamps
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            with open(path, "rb") as f:
                image = stamps.prepare(f.read(), self.settings.stamp_clear())
            error = ""
        except (OSError, ValueError) as e:
            error = str(e)
        finally:
            QApplication.restoreOverrideCursor()
        if error:
            self.notify(f"{path}\n\n{error}")
            return False
        self._stamp = (path, image)
        self.settings.add_stamp(path, dict(self.settings.stamps()).get(path, DEFAULT_SIDE))
        return True

    def set_stamp_clear(self, on: bool) -> None:
        """Applies to the stamps added from now on."""
        self.settings.set_stamp_clear(on)
        path, self._stamp = (self._stamp or ("",))[0], None
        if path and self.a_stamp.isChecked():
            self._load_stamp(path)

    # --- The tool ---
    def _start_stamp_tool(self) -> None:
        self._set_tool(TOOL_STAMP)
        self.statusBar().showMessage(tr("status.stamp_hint"), 6000)

    def add_stamp(self, page: int, pt) -> bool:
        view = self.view
        if view is None or (self._stamp is None and not self.choose_stamp()):
            return False
        path, image = self._stamp
        view.document().add_stamp(page, pt, image, dict(self.settings.stamps()).get(path, DEFAULT_SIDE))
        self._after_annot(view, page)
        view.pick_stamp(page, len(view.document().pages[page].annots) - 1)
        return True

    def change_stamp(self, page: int, k: int, rect, resized: bool) -> bool:
        view = self.view
        doc = view.document()
        doc.set_stamp_rect(page, k, rect, "cmd.resize_stamp" if resized else "cmd.move_stamp")
        stamp = doc.pages[page].annots[k]
        if resized and self._stamp and stamp.image == self._stamp[1]:
            self.settings.add_stamp(self._stamp[0], max(stamp.size))     # the next one gets this size
        self._after_annot(view, page)
        return True

    def edit_stamp(self, page: int, k: int) -> None:
        """Context menu with any tool: switch to the stamp tool with this stamp picked."""
        self._set_tool(TOOL_STAMP)
        self.view.pick_stamp(page, k)
