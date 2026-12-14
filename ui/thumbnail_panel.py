"""Thumbnail panel: only visible items (+a margin before and after) are rendered in the background; a count cap limits memory.

Editing (session 5): multi-page selection (Ctrl/Shift), context menu (actions passed in by the window), drag to reorder.
Dropping never moves list items directly; it only emits movePages(pages, insert position) ->
the window edits the document and refills the panel with set_document (same path as Undo).
Session 6: PDF files dropped from outside emit insertFiles(paths, insert position) (merging).
"""
from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import QEvent, QItemSelectionModel, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QListView, QListWidget, QListWidgetItem,
                               QMenu, QStyle, QStyledItemDelegate, QStyleOptionViewItem)

from core.formats import OPEN_EXTS
from core.i18n import tr

THUMB_W, THUMB_H = 110, 150   # default size (each start of the program)
THUMB_SIZES = (90, 120, 150, 200, 260, 330)   # heights for Ctrl+wheel / the context menu; width = 110/150 of it
MAX_LOADED = 300          # beyond this, older thumbnails revert to blank images
FRAME = QColor(150, 150, 150)       # border of every thumbnail
FRAME_HOVER = QColor(0, 120, 215)   # border under the mouse (Windows accent blue, like the drop line)
SELECTED_BG = QColor(204, 228, 247)  # cell background of a selected thumbnail (light accent blue)
SELECTED_PEN = 4                     # border width of a selected thumbnail (hover: 2, others: 1)


class _Framed(QStyledItemDelegate):
    """Draws each thumbnail with a gray border, a thicker blue one under the mouse (instead of the style's
    hover background) and, when selected, a thick blue border on a light blue cell (the style's own selection
    color is a faint gray once the list loses focus, so several selected pages were hard to see). The border
    hugs the page image, whose size depends on the page's shape. The page itself is never covered."""

    def sizeHint(self, option, index):
        """As wide as the panel, so IconMode centers each thumbnail (and its number) instead of keeping it
        at the left edge."""
        size = super().sizeHint(option, index)
        view = self.parent()
        width = view.viewport().width() - 2 * view.spacing() if view is not None else 0
        return QSize(max(size.width(), width), size.height())

    def paint(self, painter, option, index):
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            painter.fillRect(option.rect.adjusted(2, 1, -2, -1), SELECTED_BG)
        opt = QStyleOptionViewItem(option)
        opt.state &= ~(QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Selected
                       | QStyle.StateFlag.State_HasFocus)
        super().paint(painter, opt, index)
        self.initStyleOption(opt, index)
        widget = opt.widget
        area = widget.style().subElementRect(QStyle.SubElement.SE_ItemViewItemDecoration, opt, widget)
        size = opt.icon.actualSize(opt.decorationSize) if not opt.icon.isNull() else area.size()
        r = QRect(0, 0, size.width(), size.height())
        r.moveCenter(area.center())
        painter.save()
        if selected:
            w = SELECTED_PEN
            pen = QPen(FRAME_HOVER, w)
            pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            painter.setPen(pen)
            painter.drawRect(r.adjusted(-w // 2, -w // 2, w // 2, w // 2))   # outside the page image
        else:
            painter.setPen(QPen(FRAME_HOVER, 2) if hover else QPen(FRAME, 1))
            painter.drawRect(r.adjusted(-1, -1, 0, 0))
        painter.restore()




class ThumbnailPanel(QListWidget):
    pageRequested = Signal(int)
    movePages = Signal(list, int)   # selected pages, insert position (before that page, or the count for the end)
    insertFiles = Signal(list, int)  # dropped PDF paths, insert position
    widthWanted = Signal(int)        # thumbnail size changed: panel width that shows them whole

    def __init__(self, worker, parent=None):
        super().__init__(parent)
        self._worker = worker
        worker.rendered.connect(self._on_rendered)
        self._doc = None
        self._sizes: list[tuple[float, float]] = []
        self._loaded: OrderedDict[int, None] = OrderedDict()
        self._menu_actions: list = []
        self._drop_row = -1
        self._th = THUMB_H
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.TopToBottom)
        self.setWrapping(False)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setIconSize(QSize(THUMB_W, THUMB_H))
        self.setSpacing(6)
        self.setItemDelegate(_Framed(self))
        self.setMouseTracking(True)         # hover state for the border
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._placeholder = QIcon(self._blank())
        self._timer = QTimer(self, singleShot=True, interval=50, timeout=self._request_visible)
        self._wheel = 0                 # Ctrl+wheel units not yet turned into a size step
        # the panel width follows the size once the wheel stops: resizing the dock re-lays out the whole window
        self._width_timer = QTimer(self, singleShot=True, interval=150,
                                   timeout=lambda: self.widthWanted.emit(self._tw() + 60))
        self.verticalScrollBar().valueChanged.connect(lambda _: self._timer.start())
        # a Ctrl+click that deselects a page doesn't go there: set_current() would select it alone again
        self.itemClicked.connect(lambda it: it.isSelected() and self.pageRequested.emit(self.row(it)))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)   # drawn by us
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setMovement(QListView.Movement.Static)

    # ---------------- Selection and menu ----------------
    def set_context_actions(self, actions) -> None:
        """QActions for the context menu (None = separator)."""
        self._menu_actions = list(actions)

    def selected_pages(self) -> list[int]:
        return sorted(i.row() for i in self.selectedIndexes())

    def select_pages(self, pages) -> None:
        pages = [p for p in pages if 0 <= p < self.count()]
        if not pages:
            return
        self.blockSignals(True)
        sm = self.selectionModel()
        sm.clearSelection()
        for p in pages:
            sm.select(self.model().index(p, 0), QItemSelectionModel.SelectionFlag.Select)
        sm.setCurrentIndex(self.model().index(pages[0], 0),
                           QItemSelectionModel.SelectionFlag.NoUpdate)
        self.scrollToItem(self.item(pages[0]))
        self.blockSignals(False)

    def contextMenuEvent(self, event) -> None:
        if not self._menu_actions or not self._doc:
            return
        it = self.itemAt(event.pos())
        if it is not None and not it.isSelected():
            self.select_pages([self.row(it)])
            self.pageRequested.emit(self.row(it))
        menu = QMenu(self)
        for a in self._menu_actions:
            menu.addSeparator() if a is None else menu.addAction(a)
        menu.addSeparator()
        sm = menu.addMenu(tr("thumb.size"))
        sm.addAction(tr("thumb.bigger"), lambda: self.step_size(1)).setEnabled(self._th < THUMB_SIZES[-1])
        sm.addAction(tr("thumb.smaller"), lambda: self.step_size(-1)).setEnabled(self._th > THUMB_SIZES[0])
        sm.addAction(tr("thumb.default"), lambda: self.set_thumb_size(THUMB_H)).setEnabled(self._th != THUMB_H)
        menu.exec(event.globalPos())

    # ---------------- Thumbnail size (not saved: every start uses the default) ----------------
    def thumb_size(self) -> int:
        return self._th

    def _tw(self) -> int:
        return round(self._th * THUMB_W / THUMB_H)

    def step_size(self, step: int) -> None:
        """One size bigger (+1) or smaller (-1) in THUMB_SIZES."""
        bigger = [h for h in THUMB_SIZES if h > self._th]
        smaller = [h for h in THUMB_SIZES if h < self._th]
        if step > 0 and bigger:
            self.set_thumb_size(bigger[0])
        elif step < 0 and smaller:
            self.set_thumb_size(smaller[-1])

    def set_thumb_size(self, height: int) -> None:
        """Change the thumbnail height. Rendered thumbnails stay until the new ones arrive (only visible ones are
        rendered again); the window widens the panel to fit (widthWanted)."""
        if height == self._th:
            return
        cur = self.currentRow()
        factor = height / self._th
        self._th = height
        self.setIconSize(QSize(self._tw(), self._th))
        old_blank = self._placeholder.cacheKey()
        self._placeholder = QIcon(self._blank(self._th))
        # Show the images near the view scaled to the new size at once (like the page view's zoom), so a
        # thumbnail doesn't shrink or jump until its new render arrives (a QIcon never scales a pixmap up).
        # Also images that were only scaled by an earlier quick step; the rest become placeholders (memory).
        vis = self.visible_range()
        near = range(max(0, vis.start - 10), vis.stop + 10) if vis else range(0)
        for p in range(self.count()):
            it = self.item(p)
            ic = it.icon()
            if ic.cacheKey() == old_blank:
                it.setIcon(self._placeholder)
                continue
            sizes = ic.availableSizes()
            if p in near and sizes:
                pm = ic.pixmap(sizes[0])
                scaled = pm.scaled(max(1, round(pm.width() * factor)), max(1, round(pm.height() * factor)),
                                   Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
                scaled.setDevicePixelRatio(pm.devicePixelRatio())
                it.setIcon(QIcon(scaled))
            else:
                it.setIcon(self._placeholder)
        self._loaded.clear()            # every thumbnail is re-rendered at the new size when it is shown
        if cur >= 0:
            self.scrollToItem(self.item(cur))
        self._width_timer.start()
        self._timer.start()

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            # one size step per wheel notch (120): high-resolution wheels and touchpads send many small
            # deltas, and each one was a whole step, so one notch jumped several sizes
            dy = event.angleDelta().y()
            if dy and (dy > 0) != (self._wheel > 0):
                self._wheel = 0             # direction changed: start counting again
            self._wheel += dy
            while abs(self._wheel) >= 120:
                step = 1 if self._wheel > 0 else -1
                self._wheel -= 120 * step
                self.step_size(step)
            event.accept()
            return
        super().wheelEvent(event)

    # ---------------- Drag to reorder ----------------
    def startDrag(self, actions) -> None:
        # use plain dragging instead of IconMode's own move handling (items are not moved in dropEvent)
        QAbstractItemView.startDrag(self, actions)

    def drop_position(self, pos) -> int:
        """Insert position (0 to count) for a drop at viewport point pos."""
        it = self.itemAt(pos)
        if it is None:
            n = self.count()
            if n and pos.y() < self.visualItemRect(self.item(0)).top():
                return 0
            return n
        r = self.visualItemRect(it)
        return self.row(it) + (1 if pos.y() > r.center().y() else 0)

    def _own_drag(self, event) -> bool:
        return event.source() is self and self._doc is not None

    @staticmethod
    def pdf_paths(mime) -> list[str]:
        """Local files in drag data that can be inserted (PDF, .hwpx, images)."""
        if not mime.hasUrls():
            return []
        return [u.toLocalFile() for u in mime.urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(OPEN_EXTS)]

    def _accepts(self, event) -> bool:
        if self._own_drag(event):
            event.setDropAction(Qt.DropAction.MoveAction)
            return True
        if self._doc is not None and self.pdf_paths(event.mimeData()):
            event.setDropAction(Qt.DropAction.CopyAction)
            return True
        return False

    def dragEnterEvent(self, event) -> None:
        if self._accepts(event):
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if not self._accepts(event):
            event.ignore()
            return
        self._drop_row = self.drop_position(event.position().toPoint())
        event.accept()
        self.viewport().update()

    def dragLeaveEvent(self, event) -> None:
        self._drop_row = -1
        self.viewport().update()

    def dropEvent(self, event) -> None:
        self._drop_row = -1
        self.viewport().update()
        files = [] if self._own_drag(event) else self.pdf_paths(event.mimeData())
        if files and self._doc is not None:
            to = self.drop_position(event.position().toPoint())
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            QTimer.singleShot(0, lambda: self.insertFiles.emit(files, to))
            return
        if not self._own_drag(event):
            event.ignore()
            return
        to = self.drop_position(event.position().toPoint())
        pages = self.selected_pages()
        # IgnoreAction: so Qt does not delete the source items. Editing happens after the drag ends.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        if pages:
            QTimer.singleShot(0, lambda: self.movePages.emit(pages, to))

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._drop_row < 0 or not self.count():
            return
        n = self.count()
        if self._drop_row < n:
            y = self.visualItemRect(self.item(self._drop_row)).top() - 3
        else:
            y = self.visualItemRect(self.item(n - 1)).bottom() + 3
        p = QPainter(self.viewport())
        p.setPen(QPen(QColor(0, 120, 215), 3))
        p.drawLine(4, y, self.viewport().width() - 4, y)
        p.end()

    @staticmethod
    def _blank(height: int = THUMB_H) -> QPixmap:
        pm = QPixmap(round(height * 0.707), height)
        pm.fill(Qt.GlobalColor.white)
        p = QPainter(pm)
        p.setPen(QColor(200, 200, 200))
        p.drawRect(pm.rect().adjusted(0, 0, -1, -1))
        p.end()
        return pm

    def set_document(self, doc) -> None:
        self.clear()
        self._loaded.clear()
        self._doc = doc
        self._sizes = doc.page_sizes() if doc else []
        self.setUpdatesEnabled(False)
        for i in range(len(self._sizes)):
            it = QListWidgetItem(self._placeholder, str(i + 1))
            it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.addItem(it)
        self.setUpdatesEnabled(True)
        self._timer.start()

    def refresh_pages(self, pages) -> None:
        """Re-render these thumbnails (content changed, e.g. annotations); the old icon stays until then."""
        for p in pages:
            self._loaded.pop(p, None)
        self._request_visible()

    def set_current(self, page: int) -> None:
        """Mark the current page. If it is already in the selection, a multi-page selection is kept."""
        if 0 <= page < self.count():
            self.blockSignals(True)
            it = self.item(page)
            if it.isSelected():
                self.selectionModel().setCurrentIndex(
                    self.model().index(page, 0), QItemSelectionModel.SelectionFlag.NoUpdate)
            else:
                self.setCurrentRow(page)
            self.scrollToItem(it)
            self.blockSignals(False)

    def visible_range(self) -> range:
        n = self.count()
        if n == 0:
            return range(0)
        r0 = self.visualItemRect(self.item(0))
        pitch = (self.visualItemRect(self.item(1)).top() - r0.top()) if n > 1 else r0.height()
        pitch = max(1, pitch)
        first = max(0, int(-r0.top() // pitch))
        last = min(n - 1, int((self.viewport().height() - r0.top()) // pitch))
        return range(first, last + 1)

    def _request_visible(self) -> None:
        if not self._doc or not self.isVisible():
            return
        vis = self.visible_range()
        if not vis:
            return
        dpr = self.devicePixelRatioF()
        items = []
        for p in range(max(0, vis.start - 3), min(self.count(), vis.stop + 3)):
            if p in self._loaded:
                self._loaded.move_to_end(p)
                continue
            w, h = self._sizes[p]
            # key = thumbnail height: a render of an earlier size is neither mistaken for this request by the
            # worker nor accepted by _on_rendered
            items.append((p, min(self._tw() / w, self._th / h) * dpr, self._th))
        self._worker.request("thumb", items)

    def _on_rendered(self, gen, kind, page, key, img) -> None:
        if kind != "thumb" or gen != self._worker.gen() or page >= self.count() or key != self._th:
            return
        img.setDevicePixelRatio(self.devicePixelRatioF())
        self.item(page).setIcon(QIcon(QPixmap.fromImage(img)))
        self._loaded[page] = None
        limit = max(40, round(MAX_LOADED * (THUMB_H / self._th) ** 2))   # about the same memory at any size
        while len(self._loaded) > limit:
            old, _ = self._loaded.popitem(last=False)
            self.item(old).setIcon(self._placeholder)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._timer.start()

    def viewportEvent(self, event) -> bool:
        # the item width follows the viewport (_Framed.sizeHint), which also changes without the panel
        # resizing (scroll bar shown/hidden, screen scale): lay the items out again to stay centered
        if event.type() == QEvent.Type.Resize and event.size().width() != event.oldSize().width():
            QTimer.singleShot(0, self.doItemsLayout)
        return super().viewportEvent(event)
