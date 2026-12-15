"""Highlighter (session 7) and text tool (session 8) UI for MainWindow, kept apart so main_window.py stays readable.

The tool and color are window-wide (every tab's PageView gets set_tool). A finished drag adds a highlight to the
document (core.annotations.AnnotCmd, undoable); right-click on a highlight offers to delete it.
Annotation edits use a light refresh (_after_annot): bump the worker generation and re-render only that page,
keeping the scroll position (the full _after_edit would jump to the page top and rebuild every panel).
Underline and strikeout (session 19) are the same tool with another kind (mark_kind): the toolbar button shows
the last kind used, its drop-down menu offers the three kinds and the colors that fit the kind.
Pen (session 19): every drag is one stroke (core.annotations.Ink), with its own color and width.
Text tool: a click on empty space asks for a new note (ask_note_text, replaced in tests), a click on a note edits
it, a drag that starts on a note moves it. The two tools are exclusive.
Annotations already in the file (session 8.5): right-click offers delete and, for markup/shapes, a new color.
Select and hand tools (session 12.5): the four tools are exclusive; select is the default (also when a tool button
is unchecked). Edit > Copy (Ctrl+C) copies the current tab's text selection.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QApplication, QMenu, QToolButton

from core import annotations
from core.annotations import (COLORS, DEFAULT_COLOR, DEFAULT_PEN_WIDTH, DEFAULT_TEXT_COLOR, DEFAULT_TEXT_SIZE,
                              HIGHLIGHT, LINE_TYPES, MARK_KINDS, PEN_WIDTHS, STRIKEOUT, TEXT_COLORS, UNDERLINE,
                              AnnotCmd)
from core.i18n import tr
from ui.page_view import TOOL_CAPTURE, TOOL_HAND, TOOL_HIGHLIGHT, TOOL_PEN, TOOL_SELECT, TOOL_STAMP, TOOL_TEXT

LINE_COLORS = {k: TEXT_COLORS[k] for k in ("red", "blue", "green", "black")}    # underline, strikeout and pen
MOVE_MIN = 2.0     # a text-tool drag shorter than this (points) is a click


def qcolor(rgb) -> QColor:
    return QColor.fromRgbF(*rgb)


def swatch(rgb, size: int = 16) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(qcolor(rgb))
    return QIcon(pm)


def _canvas(size: int = 32):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pm, p


def marker_icon(rgb) -> QIcon:
    """Toolbar icon of the highlighter: a slanted marker over a stroke of the current color."""
    pm, p = _canvas()
    p.fillRect(QRectF(2, 24, 28, 6), qcolor(rgb))               # the ink stroke
    p.translate(17, 14)
    p.rotate(45)
    body = QPainterPath()
    body.addRoundedRect(QRectF(-4.5, -13, 9, 18), 2, 2)
    p.fillPath(body, QColor("#555555"))
    tip = QPainterPath()
    tip.moveTo(-4.5, 5)
    tip.lineTo(4.5, 5)
    tip.lineTo(2, 10)
    tip.lineTo(-2, 10)
    tip.closeSubpath()
    p.fillPath(tip, qcolor(rgb).darker(115))
    p.setPen(QPen(QColor("#333333"), 1.2))
    p.drawPath(body)
    p.drawPath(tip)
    p.end()
    return QIcon(pm)


def _outlined(p, path: QPainterPath) -> None:
    p.fillPath(path, QColor("white"))
    p.setPen(QPen(QColor("#222222"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)


def select_icon() -> QIcon:
    """Toolbar icon of the select tool: a mouse pointer arrow."""
    pm, p = _canvas()
    arrow = QPainterPath()
    for i, (x, y) in enumerate(((8, 3), (8, 26), (13.5, 20.5), (17.5, 29), (21.5, 27), (17.5, 19), (25, 19))):
        arrow.moveTo(x, y) if i == 0 else arrow.lineTo(x, y)
    arrow.closeSubpath()
    _outlined(p, arrow)
    p.end()
    return QIcon(pm)


def hand_icon() -> QIcon:
    """Toolbar icon of the hand tool: an open hand (palm, four fingers, thumb)."""
    pm, p = _canvas()
    hand = QPainterPath()
    hand.addRoundedRect(QRectF(8, 14, 17, 15), 5, 5)                    # palm
    for x, top in ((8, 7), (12.5, 4), (17, 5), (21.5, 8)):               # fingers
        f = QPainterPath()
        f.addRoundedRect(QRectF(x, top, 4, 16), 2, 2)
        hand = hand.united(f)
    thumb = QPainterPath()
    thumb.addRoundedRect(QRectF(-2, -2, 4, 12), 2, 2)
    hand = hand.united(QTransform().translate(7, 18).rotate(-40).map(thumb))
    _outlined(p, hand.simplified())
    p.end()
    return QIcon(pm)


def text_icon(rgb) -> QIcon:
    """Toolbar icon of the text tool: a bold "T" in the current text color."""
    pm, p = _canvas()
    font = QFont("Arial")
    font.setPixelSize(26)
    font.setBold(True)
    p.setFont(font)
    p.setPen(qcolor(rgb))
    p.drawText(QRectF(0, 0, 32, 32), Qt.AlignmentFlag.AlignCenter, "T")
    p.end()
    return QIcon(pm)


def _draw_pencil(p, x: float, y: float, rgb, halo: bool = False) -> None:
    """A slanted pencil of the given color with its tip at (x, y); halo = white rim, to be seen on dark pages."""
    p.save()
    p.translate(x, y)
    p.rotate(40)
    body = QPainterPath()
    body.addRect(QRectF(-3.5, -25, 7, 18))
    tip = QPainterPath()
    for i, (tx, ty) in enumerate(((-3.5, -7), (3.5, -7), (0, 0))):
        tip.moveTo(tx, ty) if i == 0 else tip.lineTo(tx, ty)
    tip.closeSubpath()
    if halo:
        p.setPen(QPen(QColor("white"), 3.5))
        p.drawPath(body)
        p.drawPath(tip)
    p.fillPath(body, qcolor(rgb))
    p.fillPath(tip, QColor("#f0d9b5"))
    p.setPen(QPen(QColor("#333333"), 1.2))
    p.drawPath(body)
    p.drawPath(tip)
    p.restore()


def pen_cursor(rgb, ratio: float = 1.0) -> QCursor:
    """Mouse cursor of the pen: the pencil in the current color, drawing at its tip. ratio = the screen's scaling."""
    pm = QPixmap(round(32 * ratio), round(32 * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    _draw_pencil(p, 4, 28, rgb, halo=True)
    p.end()
    return QCursor(pm, 4, 28)


def pen_icon(rgb) -> QIcon:
    """Toolbar icon of the pen: a slanted pencil that has drawn a curve in the current color."""
    pm, p = _canvas()
    curve = QPainterPath()
    curve.moveTo(3, 24)
    curve.cubicTo(8, 16, 11, 33, 17, 25)
    p.setPen(QPen(qcolor(rgb), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawPath(curve)
    _draw_pencil(p, 17, 25, rgb)
    p.end()
    return QIcon(pm)


def width_icon(width: float) -> QIcon:
    """Menu icon of a pen width: a line that thick."""
    pm, p = _canvas()
    p.setPen(QPen(QColor("#555555"), 1.5 * width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(6, 16, 26, 16)
    p.end()
    return QIcon(pm)


def line_icon(kind: str, rgb) -> QIcon:
    """Toolbar icon of underline ("U") and strikeout ("S"): a gray letter with a line of the current color."""
    pm, p = _canvas()
    font = QFont("Arial")
    font.setPixelSize(23)
    font.setBold(True)
    p.setFont(font)
    p.setPen(QColor("#555555"))
    under = kind == UNDERLINE
    p.drawText(QRectF(0, -2 if under else 0, 32, 28 if under else 32), Qt.AlignmentFlag.AlignCenter,
               "U" if under else "S")
    p.fillRect(QRectF(4, 26, 24, 4) if under else QRectF(2, 14.5, 28, 3.5), qcolor(rgb))
    p.end()
    return QIcon(pm)


def mark_icon(kind: str, rgb) -> QIcon:
    return marker_icon(rgb) if kind == HIGHLIGHT else line_icon(kind, rgb)


class AnnotateMixin:
    def _build_annot_actions(self):
        self.a_select = self._act(tr("act.select"), self.set_select_tool, checkable=True)
        self.a_select.setIcon(select_icon())
        self.a_select.setChecked(True)
        self.a_hand = self._act(tr("act.hand"), self.set_hand_tool, checkable=True)
        self.a_hand.setIcon(hand_icon())
        self.a_copy = self._act(tr("act.copy"), self.copy_selection, "Ctrl+C")
        self.a_select_all = self._act(tr("act.select_all"), self.select_all, "Ctrl+A")
        self.doc_actions += [self.a_select, self.a_hand, self.a_copy, self.a_select_all]
        name = self.settings.highlight_color()
        self.highlight_color = name if name in COLORS else DEFAULT_COLOR
        name = self.settings.line_color()
        self.line_color = name if name in LINE_COLORS else "red"
        kind = self.settings.mark_kind()
        self.mark_kind = kind if kind in MARK_KINDS else HIGHLIGHT
        self.a_highlight = self._act("", self.set_highlighter, checkable=True)     # toolbar: the last kind used
        self.mark_actions = {
            k: self._act(tr(f"act.{k}"), lambda on, k=k: self.set_mark(k, on), key, checkable=True)
            for k, key in ((HIGHLIGHT, "Ctrl+H"), (UNDERLINE, "Ctrl+U"), (STRIKEOUT, None))}
        self.mark_menu = QMenu(self)                 # drop-down of the toolbar button: kinds and colors
        self.mark_menu.addActions(list(self.mark_actions.values()))
        self.mark_menu.addSeparator()
        self.color_menu = QMenu(tr("menu.highlight_color"), self)
        self.color_actions = {}
        for key, rgb in COLORS.items():
            a = self.color_menu.addAction(swatch(rgb), tr(f"color.{key}"))
            a.setCheckable(True)
            a.triggered.connect(lambda _=False, k=key: self.set_highlight_color(k))
            self.color_actions[key] = a
        self.line_color_actions = {}
        for key, rgb in LINE_COLORS.items():
            a = self.color_menu.addAction(swatch(rgb), tr(f"color.{key}"))
            a.setCheckable(True)
            a.triggered.connect(lambda _=False, k=key: self.set_line_color(k))
            self.line_color_actions[key] = a
        self.mark_menu.addActions(self.color_menu.actions())
        self._show_color()
        self.doc_actions += [self.a_highlight, *self.mark_actions.values()]
        self._build_pen_actions()
        name = self.settings.text_color()
        self.text_color = name if name in TEXT_COLORS else DEFAULT_TEXT_COLOR
        self.a_text = self._act(tr("act.text"), self.set_text_tool, "Ctrl+T", checkable=True)
        self.text_color_menu = QMenu(tr("menu.text_color"), self)
        self.text_color_actions = {}
        for key, rgb in TEXT_COLORS.items():
            a = self.text_color_menu.addAction(swatch(rgb), tr(f"color.{key}"))
            a.setCheckable(True)
            a.triggered.connect(lambda _=False, k=key: self.set_text_color(k))
            self.text_color_actions[key] = a
        self._show_text_color()
        self.doc_actions.append(self.a_text)
        self._build_stamp_actions()

    def _build_pen_actions(self):
        color, width = self.settings.pen()
        self.pen_color = color if color in LINE_COLORS else "blue"
        self.pen_width = width if width in PEN_WIDTHS else DEFAULT_PEN_WIDTH
        self.a_pen = self._act(tr("act.pen"), self.set_pen_tool, checkable=True)
        self.pen_menu = QMenu(tr("menu.pen"), self)          # drop-down of the button, submenu elsewhere
        self.pen_color_actions, self.pen_width_actions = {}, {}
        for key, rgb in LINE_COLORS.items():
            a = self.pen_color_actions[key] = self.pen_menu.addAction(swatch(rgb), tr(f"color.{key}"))
            a.triggered.connect(lambda _=False, k=key: self.set_pen(color=k))
        self.pen_menu.addSeparator()
        for key, width in PEN_WIDTHS.items():
            a = self.pen_width_actions[key] = self.pen_menu.addAction(width_icon(width), tr(f"width.{key}"))
            a.triggered.connect(lambda _=False, k=key: self.set_pen(width=k))
        for a in (*self.pen_color_actions.values(), *self.pen_width_actions.values()):
            a.setCheckable(True)
        self._show_pen()
        self.doc_actions.append(self.a_pen)

    def _build_annot_menu(self, mb):
        m = mb.addMenu(tr("menu.annotate"))
        m.addAction(self.a_select)
        m.addAction(self.a_hand)
        m.addSeparator()
        m.addActions(list(self.mark_actions.values()))
        m.addMenu(self.color_menu)
        m.addSeparator()
        m.addAction(self.a_pen)
        m.addMenu(self.pen_menu)
        m.addSeparator()
        m.addAction(self.a_text)
        m.addMenu(self.text_color_menu)

    def _add_annot_toolbar(self, tb):
        tb.addSeparator()
        tb.addAction(self.a_select)
        tb.addAction(self.a_hand)
        for act, menu in ((self.a_highlight, self.mark_menu), (self.a_pen, self.pen_menu),
                          (self.a_text, self.text_color_menu)):
            tb.addAction(act)
            btn = tb.widgetForAction(act)
            if isinstance(btn, QToolButton):
                btn.setMenu(menu)
                btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        tb.addAction(self.a_capture)

    def _connect_annot(self, view):
        view.highlightRequested.connect(
            lambda page, a, b, v=view: v is self.view and self.add_highlight(page, a, b))
        view.inkRequested.connect(lambda page, points, v=view: v is self.view and self.add_ink(page, points))
        view.textRequested.connect(
            lambda page, a, b, v=view: v is self.view and self._text_click(page, a, b))
        view.captureRequested.connect(
            lambda page, a, b, v=view: v is self.view and self.capture(page, a, b))
        view.contextRequested.connect(
            lambda page, pt, gpos, v=view: v is self.view and self._page_context(page, pt, gpos))
        self._connect_links(view)
        self._connect_stamp(view)
        self._connect_forms(view)
        view.pressed.connect(lambda: setattr(self, "_thumbs_last", False))
        self._apply_tool(view)

    # --- Tool and color ---
    def _rgb(self):
        return self._kind_rgb(self.mark_kind)

    def _kind_rgb(self, kind: str):
        return COLORS[self.highlight_color] if kind == HIGHLIGHT else LINE_COLORS[self.line_color]

    def _show_color(self):
        """Icons, name and the colors offered after a change of the kind of mark or its color."""
        from app.main_window import plain_text      # (that module imports this one)
        for kind, a in self.mark_actions.items():
            a.setIcon(mark_icon(kind, self._kind_rgb(kind)))
        current = self.mark_actions[self.mark_kind]
        self.a_highlight.setIcon(current.icon())
        name, key = plain_text(current.text()), current.shortcut().toString()
        self.a_highlight.setText(name)
        self.a_highlight.setIconText(name)
        self.a_highlight.setToolTip(name + (f" ({key})" if key else ""))
        for actions, chosen, fits in (
                (self.color_actions, self.highlight_color, self.mark_kind == HIGHLIGHT),
                (self.line_color_actions, self.line_color, self.mark_kind != HIGHLIGHT)):
            for key, a in actions.items():
                a.setChecked(key == chosen)
                a.setVisible(fits)

    def _show_pen(self):
        self.a_pen.setIcon(pen_icon(LINE_COLORS[self.pen_color]))
        for key, a in self.pen_color_actions.items():
            a.setChecked(key == self.pen_color)
        for key, a in self.pen_width_actions.items():
            a.setChecked(key == self.pen_width)

    def _show_text_color(self):
        self.a_text.setIcon(text_icon(TEXT_COLORS[self.text_color]))
        for key, a in self.text_color_actions.items():
            a.setChecked(key == self.text_color)

    def _tool_actions(self):
        return ((TOOL_SELECT, self.a_select), (TOOL_HAND, self.a_hand),
                (TOOL_HIGHLIGHT, self.a_highlight), (TOOL_PEN, self.a_pen), (TOOL_TEXT, self.a_text),
                (TOOL_STAMP, self.a_stamp), (TOOL_CAPTURE, self.a_capture))

    def _apply_tool(self, view):
        tool = next((t for t, a in self._tool_actions() if a.isChecked()), TOOL_SELECT)
        color = {TOOL_TEXT: TEXT_COLORS[self.text_color], TOOL_PEN: LINE_COLORS[self.pen_color]}.get(
            tool, self._rgb())
        cursor = pen_cursor(color, self.devicePixelRatioF()) if tool == TOOL_PEN else None
        view.set_tool(tool, qcolor(color), PEN_WIDTHS[self.pen_width], cursor)

    def _set_tool(self, tool: str) -> None:
        for t, a in self._tool_actions():
            a.setChecked(t == tool)
        for kind, a in self.mark_actions.items():
            a.setChecked(tool == TOOL_HIGHLIGHT and kind == self.mark_kind)
        for v in self.views():
            self._apply_tool(v)

    def set_select_tool(self, _on: bool = True) -> None:
        self._set_tool(TOOL_SELECT)       # unchecking the select button keeps it selected

    def set_hand_tool(self, on: bool = True) -> None:
        self._set_tool(TOOL_HAND if on else TOOL_SELECT)

    def set_mark(self, kind: str, on: bool = True) -> None:
        """Turn the highlighter, underline or strikeout tool on (or off); the toolbar button becomes that kind."""
        if on and kind != self.mark_kind:
            self.mark_kind = kind
            self.settings.set_mark_kind(kind)
            self._show_color()
        self.set_highlighter(on)

    def set_highlighter(self, on: bool) -> None:
        """The toolbar button: the marking tool with the current kind."""
        self._set_tool(TOOL_HIGHLIGHT if on else TOOL_SELECT)

    def set_pen_tool(self, on: bool = True) -> None:
        self._set_tool(TOOL_PEN if on else TOOL_SELECT)

    def set_pen(self, color: str | None = None, width: str | None = None) -> None:
        """Choosing a color or width also turns the pen on."""
        self.pen_color, self.pen_width = color or self.pen_color, width or self.pen_width
        self.settings.set_pen(self.pen_color, self.pen_width)
        self._show_pen()
        self.set_pen_tool(True)

    def set_text_tool(self, on: bool) -> None:
        self._set_tool(TOOL_TEXT if on else TOOL_SELECT)

    def select_all(self) -> None:
        """Ctrl+A: every page in the thumbnail panel when it was clicked last (a thumbnail click hands the focus
        to the page view, so the arrow keys keep scrolling: _thumbs_last remembers it) or has the focus; else all
        the text of the document (switching to the select tool). A focused line edit keeps its own Ctrl+A."""
        view = self.view
        if view is None:
            return
        focus = QApplication.focusWidget()
        on_thumbs = not self.dock.isHidden() and self.side_tabs.currentWidget() is self.thumbs
        if on_thumbs and (self._thumbs_last or (focus is not None and self.thumbs.isAncestorOf(focus))
                          or focus is self.thumbs):
            self.thumbs.selectAll()
            return
        if view.tool() != TOOL_SELECT:
            self._set_tool(TOOL_SELECT)
        view.select_all()

    def copy_selection(self) -> bool:
        view = self.view
        return view is not None and view.copy_selection()

    def set_text_color(self, key: str) -> None:
        """Choosing a color also turns the text tool on."""
        self.text_color = key
        self.settings.set_text_color(key)
        self._show_text_color()
        self.set_text_tool(True)

    def set_highlight_color(self, key: str) -> None:
        """Choosing a color also turns the highlighter on."""
        self.highlight_color = key
        self.settings.set_highlight_color(key)
        self._show_color()
        self.set_mark(HIGHLIGHT)

    def set_line_color(self, key: str) -> None:
        """Color of underlines and strikeouts; turns the one used last on."""
        self.line_color = key
        self.settings.set_line_color(key)
        self._show_color()
        self.set_mark(UNDERLINE if self.mark_kind == HIGHLIGHT else self.mark_kind)

    # --- Editing ---
    def add_highlight(self, page: int, a, b) -> bool:
        view = self.view
        if view is None:
            return False
        if view.document().add_highlight(page, a, b, self._rgb(), self.mark_kind) is None:
            self.statusBar().showMessage(tr("status.no_text"), 3000)
            return False
        self._after_annot(view, page)
        return True

    def add_ink(self, page: int, points) -> bool:
        view = self.view
        if view is None:
            return False
        view.document().add_ink(page, points, LINE_COLORS[self.pen_color], PEN_WIDTHS[self.pen_width])
        self._after_annot(view, page)
        return True

    def delete_highlight(self, page: int, k: int) -> bool:
        view = self.view
        if view is None:
            return False
        try:
            view.document().delete_annot(page, k)
        except ValueError:
            return False
        self._after_annot(view, page)
        return True

    # --- Text notes ---
    def ask_note_text(self, text: str = "", size: int = DEFAULT_TEXT_SIZE):
        """(text, size) or None if cancelled. Replaced in tests."""
        from ui.dialogs.note_dialog import ask_note
        return ask_note(self, text, size)

    def _font_ok(self) -> bool:
        if annotations.FONT_FILE.exists():
            return True
        self.notify(tr("err.no_font", path=str(annotations.FONT_FILE)))
        return False

    def _text_click(self, page: int, a, b) -> bool:
        view = self.view
        if view is None or not self._font_ok():
            return False
        doc = view.document()
        k = doc.annot_at(page, a)
        if k >= 0 and doc.is_note(page, k):
            dx, dy = b[0] - a[0], b[1] - a[1]
            if abs(dx) + abs(dy) >= MOVE_MIN:
                doc.move_note(page, k, dx, dy)
                self._after_annot(view, page)
                return True
            return self.edit_note(page, k)
        size = self.settings.text_size() or DEFAULT_TEXT_SIZE
        reply = self.ask_note_text("", size)
        if not reply or doc.add_note(page, a, reply[0], reply[1], TEXT_COLORS[self.text_color]) is None:
            return False
        self.settings.set_text_size(reply[1])
        self._after_annot(view, page)
        self._warn_missing(reply[0])
        return True

    def edit_note(self, page: int, k: int) -> bool:
        view = self.view
        if view is None or not self._font_ok():
            return False
        note = view.document().pages[page].annots[k]
        reply = self.ask_note_text(note.text, round(note.size))
        if not reply or (reply[0].rstrip(), float(reply[1])) == (note.text, note.size):
            return False
        view.document().edit_note(page, k, reply[0], reply[1])
        self._after_annot(view, page)
        self._warn_missing(reply[0])
        return True

    def _warn_missing(self, text: str) -> None:
        """The note is kept either way; characters no note font has (e.g. CJK ideographs) are left blank."""
        chars = annotations.missing_chars(text)
        if chars:
            self.notify(tr("msg.note_missing_glyphs", chars=" ".join(chars[:20])))

    def delete_note(self, page: int, k: int) -> bool:
        return self.delete_highlight(page, k)      # same command, its own undo text

    # --- Annotations already in the file ---
    def edit_file_annot(self, page: int, idx: int, color=None) -> bool:
        """Delete (color None) or recolor annotation idx that is already in the file."""
        view = self.view
        if view is None:
            return False
        try:
            view.document().edit_file_annot(page, idx, color)
        except ValueError:
            return False
        self._after_annot(view, page)
        return True

    # --- Watermark (session 14) ---
    def ask_watermark(self, view):
        """Watermark dialog for view: (spec, pages) or None if cancelled. Replaced in tests."""
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QDialog
        from core.page_ops import parse_range
        from ui.dialogs.watermark_dialog import PREVIEW, WatermarkDialog
        doc, cur = view.document(), view.page()

        def preview(spec):
            try:
                wm = doc.make_any_watermark(cur, self._watermark_data(spec))
            except (OSError, ValueError):
                return None
            w, h = doc.page_size(cur)
            r = doc.preview_watermark(cur, wm, PREVIEW * self.devicePixelRatioF() / max(w, h))
            return QImage(r.samples, r.width, r.height, r.stride, QImage.Format.Format_RGB888).copy()

        dlg = WatermarkDialog(self, annotations.WM_COLORS, self.settings.watermark(), cur,
                              self._thumb_selection(), preview, lambda t: parse_range(t, doc.page_count))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        return dlg.spec(), dlg.pages()

    _wm_image = ("", b"")      # (path, bytes) of the last image read: the preview re-reads nothing

    def _watermark_data(self, spec: dict) -> dict:
        """spec for PdfDocument.add_watermark: an image watermark gets the file's bytes instead of its path
        (OSError if unreadable). The same bytes object is reused, so every page shares one image."""
        if spec.get("kind") != "image":
            return spec
        path = spec.get("image") or ""
        if self._wm_image[0] != path:
            with open(path, "rb") as f:
                self._wm_image = (path, f.read())
        return dict(spec, image=self._wm_image[1])

    def add_watermark(self, spec: dict | None = None, pages=None) -> bool:
        view = self.view
        if view is None:
            return False
        if spec is None:
            got = self.ask_watermark(view)
            if not got:
                return False
            spec, pages = got
        try:
            done = view.document().add_watermark(pages, **self._watermark_data(spec))
        except OSError as e:
            self.notify(f"{tr('wm.bad_image')} ({e.strerror or e})")
            return False
        except ValueError as e:
            self.notify(str(e))
            return False
        self.settings.set_watermark(spec)
        self._after_annot(view, done)
        chars = annotations.missing_chars(spec["text"]) if spec.get("kind") != "image" else ""
        if chars:
            self.notify(tr("msg.note_missing_glyphs", chars=" ".join(chars[:20])))
        return True

    def remove_watermark(self) -> bool:
        """Remove every unsaved watermark of the current tab (one undo step)."""
        view = self.view
        if view is None:
            return False
        try:
            done = view.document().remove_watermarks()
        except ValueError:
            return False
        self._after_annot(view, done)
        return True

    def _after_annot(self, view, page) -> None:
        """Light refresh after annotation edits; page = one index or a list (watermarks)."""
        pages = list(page) if isinstance(page, (list, tuple)) else [page]
        view.set_active(self.worker.set_document(view.document()))
        view.invalidate_pages(pages)
        self.thumbs.refresh_pages(pages)
        self._update_tab_title(view)
        self._update_ui()

    def _history_step(self, undo: bool) -> bool:
        """Undo/Redo: annotation commands get the light refresh, page edits the full one."""
        doc = self.doc
        if doc is None:
            return False
        cmd = doc.history.peek_undo() if undo else doc.history.peek_redo()
        if isinstance(cmd, AnnotCmd):
            doc.undo() if undo else doc.redo()
            self._after_annot(self.view, cmd.pages)
            return True
        return self._edit(lambda d: d.undo() if undo else d.redo())

    def _page_context(self, page: int, pt, gpos) -> None:
        m = QMenu(self)
        if self.view.has_selection():
            m.addAction(self.a_copy)
            m.addSeparator()
        k = self.doc.annot_at(page, pt)
        if k >= 0 and self.doc.is_note(page, k):
            m.addAction(tr("act.edit_note"), lambda: self.edit_note(page, k))
            m.addAction(tr("act.delete_note"), lambda: self.delete_note(page, k))
            m.addSeparator()
        elif k >= 0:
            if self.doc.is_stamp(page, k):
                m.addAction(tr("act.edit_stamp"), lambda: self.edit_stamp(page, k))
            kind = getattr(self.doc.pages[page].annots[k], "kind", HIGHLIGHT)
            m.addAction(tr(f"act.delete_{kind}"), lambda: self.delete_highlight(page, k))
            m.addSeparator()
        elif (fa := self.doc.file_annot_at(page, pt)) is not None:
            m.addAction(tr("act.delete_annot"), lambda: self.edit_file_annot(page, fa.idx))
            if fa.recolorable:
                sub = m.addMenu(tr("menu.recolor_annot"))
                for key, rgb in (LINE_COLORS if fa.kind in LINE_TYPES else COLORS).items():
                    sub.addAction(swatch(rgb), tr(f"color.{key}"),
                                  lambda r=rgb: self.edit_file_annot(page, fa.idx, r))
            m.addSeparator()
        m.addActions(list(self.mark_actions.values()))
        m.addMenu(self.color_menu)
        m.addAction(self.a_pen)
        m.addMenu(self.pen_menu)
        m.addAction(self.a_text)
        m.addMenu(self.text_color_menu)
        self._add_ai_context(m)
        m.exec(gpos)
