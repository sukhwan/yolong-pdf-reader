"""Main window: menus, toolbar, status bar, file opening, tabs (one PageView per document).

One render worker is shared: switching tabs calls worker.set_document(new doc) to bump the generation,
and only the current PageView gets set_active(generation). Inactive tabs stop requesting and shrink their cache.
The toolbar, status bar and panels only react to PageView signals coming from the current tab.

Editing (session 5): edits only change the PdfDocument's page list (core.page_ops). After an edit,
_after_edit bumps the worker generation (the worker reopens and receives the new list) and rebuilds the view, thumbnails, outline and search.
Saving first closes the file handles of the worker and search threads (release), then writes a temp file and replaces.
Target pages: the thumbnail selection if the thumbnail panel is visible, otherwise the current page.
Session 6: Insert PDF (menu or dropping PDFs on the thumbnails) adds the files as sources of the document
(core.document.add_source) and inserts their pages after the thumbnail selection, or at the end.
Insert blank page goes after the target pages; Extract saves the target pages as a new PDF.
Session 9: File > Print renders the pages (edits applied) to a QPrinter, see app.printing.
Session 10: File > Convert writes the whole tab (edits applied) as images, docx, xlsx or pptx, see core.export.
Session 7: highlighter tool, colors and deleting highlights live in app.annotate.AnnotateMixin.
"""
from __future__ import annotations

import os
import re
import time

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QIntValidator, QKeySequence, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDockWidget, QFileDialog, QLabel,
                               QLineEdit, QMainWindow, QMessageBox, QProgressDialog,
                               QStackedWidget, QStyle, QTabWidget, QToolButton, QWidget)

from app.annotate import AnnotateMixin
from app.ask_ai import AiMixin
from app.capture import CaptureMixin
from app.chrome import ChromeMixin
from app.icons import fit_icon, fullscreen_icon, mode_icon, recent_icon, slideshow_icon, zoom_icon
from app.links import LinkMixin
from app.settings import Settings, system_language
from app.forms import FormMixin
from app.stamp import StampMixin
from core import i18n
from core.i18n import tr
from core.layout import MODE_CONTINUOUS, MODE_SINGLE, MODE_TWO
from ui.attachment_panel import AttachmentPanel
from ui.outline_panel import OutlinePanel
from ui.page_view import FIT_NONE, FIT_PAGE, FIT_WIDTH, ZOOM_STEPS, PageView
from ui.render_worker import RenderWorker
from ui.search_panel import SearchPanel
from ui.thumbnail_panel import ThumbnailPanel

CONVERT_EXT = {"image": ".png", "docx": ".docx", "xlsx": ".xlsx", "pptx": ".pptx"}  # File > Convert, default extension

APP_NAME = "Yolong PDF Reader"
APP_VERSION = "1.1.0"
APP_URL = "https://github.com/sukhwan/yolong-pdf-reader"   # source code (AGPL), shown in the About box
MENU_RECENT = 10      # File > Recent Files: access keys &1..&0 (the start page lists all, up to MAX_RECENT)
# the Yolong character shown in the About box (also the source of the icon's head; bundled by build_exe.bat)
BRAND_IMAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "resources", "brand", "yolong_icon_1024.png")

_qt_translator = None


def install_qt_translator(lang: str) -> None:
    """Localize Qt's standard dialogs (Save/Cancel buttons, file dialogs). qtbase_<lang>.qm ships with PySide6 for
    every UI language except Mongolian (no file -> Qt's own texts stay English)."""
    global _qt_translator
    app = QApplication.instance()
    if lang == "en" or _qt_translator is not None or app is None:
        return
    from PySide6.QtCore import QLibraryInfo, QTranslator
    t = QTranslator(app)
    if t.load(f"qtbase_{lang}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(t)
        _qt_translator = t


# Checked toolbar buttons (tool, fit, view mode): light gray with a gray border instead of the style's dark
# accent fill, so the black drawn icons stay readable. Hover gets a paler gray.
# Buttons with a color drop-down (MenuButtonPopup = 1) keep room on the right so the arrow doesn't cover the icon.
TOOLBAR_STYLE = """
QToolButton { border: 1px solid transparent; border-radius: 4px; padding: 2px; color: #222222; }
QToolButton:hover { background: #ececec; border-color: #dcdcdc; }
QToolButton:checked { background: #dcdcdc; border-color: #9a9a9a; }
QToolButton:checked:hover { background: #d0d0d0; border-color: #9a9a9a; }
QToolButton:pressed { background: #c8c8c8; border-color: #9a9a9a; }
QToolButton[popupMode="1"] { padding-right: 16px; }
QToolButton::menu-button { width: 14px; border: none; border-left: 1px solid transparent; }
QToolButton::menu-button:hover { border-left-color: #9a9a9a; }
QToolButton#menu_button::menu-indicator, QToolButton#recent_button::menu-indicator,
QToolButton#ai_button::menu-indicator { image: none; width: 0; }
"""


def page_ranges(pages, limit: int = 8) -> str:
    """0-based pages -> '1-3, 5, 7' (1-based); long lists end with an ellipsis."""
    runs: list[list[int]] = []
    for p in sorted(set(pages)):
        if runs and p == runs[-1][1] + 1:
            runs[-1][1] = p
        else:
            runs.append([p, p])
    parts = [f"{a + 1}" if a == b else f"{a + 1}-{b + 1}" for a, b in runs]
    return ", ".join(parts[:limit]) + (", …" if len(parts) > limit else "")


def plain_text(text: str) -> str:
    """Menu text without its access key and ellipsis: 'Zoom(&I)' (Korean style) / 'Zoom &In' / 'Open...' -> button text."""
    return re.sub(r"\(&\w\)", "", text).replace("&", "").rstrip(".").strip()


class MainWindow(AnnotateMixin, AiMixin, CaptureMixin, ChromeMixin, FormMixin, LinkMixin, StampMixin,
                 QMainWindow):
    def __init__(self, settings: Settings | None = None):
        super().__init__()
        self.settings = settings or Settings()
        # Decide the language once, before building the window (changes apply after a restart)
        install_qt_translator(i18n.set_language(self.settings.language() or system_language()))
        self.worker = RenderWorker(self)
        self._active: PageView | None = None
        self._thumbs_last = False       # the thumbnail panel was clicked last (Select All)
        self._cert_keys: list = []      # pubsec.Key objects loaded in this window (certificate security)
        self._store_keys = None         # pubsec.Key objects of the Windows certificate store, read on first use
        self.tabs = QTabWidget(self)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        # tab bar even for a single document (session 15: auto-hiding it saved little room and the file name was missed)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.empty = self._make_start_page(self)    # no document open: pinned and recent files + hint
        self._build_home()                          # the same page over the open documents (Home button)
        self.search_panel = SearchPanel(self)      # a tab of the side panel (built with the dock below)
        self.stack = QStackedWidget(self)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.tabs)
        self.setCentralWidget(self.stack)
        self.setAcceptDrops(True)
        self._build_side_panel()
        self._build_actions()
        self._build_annot_actions()
        self._build_capture_actions()
        self.thumbs.set_context_actions([self.a_rot_left, self.a_rot_right, None,
                                         self.a_move_up, self.a_move_down, None,
                                         self.a_insert_pdf, self.a_insert_blank, self.a_extract, self.a_watermark,
                                         None, self.a_delete])
        self.thumbs.movePages.connect(self.move_pages)
        self.thumbs.insertFiles.connect(self.insert_files)
        self._build_menus()
        self._build_toolbar()
        # Shortcuts keep working while the menu bar is hidden (it is, see app/chrome.py): the window owns every
        # menu action too
        self.addActions(self._menu_actions(self.menuBar()))
        self._build_statusbar()
        self._build_status_toast()
        self._on_view_mode_changed()
        self._update_ui()
        self.resize(1000, 800)
        geo = self.settings.geometry()
        if geo:
            self.restoreGeometry(geo)

    @property
    def view(self) -> PageView | None:
        """The current tab; None with no document or while Home is shown."""
        return None if self._home else self.tabs.currentWidget()

    @property
    def doc(self):
        v = self.view
        return v.document() if v else None

    def views(self) -> list[PageView]:
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def _on_view(self, fn):
        """Slot that applies fn to the current tab's PageView."""
        return lambda *_: self.view is not None and fn(self.view)

    # ---------------- Construction ----------------
    def _act(self, text, slot, shortcut=None, icon=None, checkable=False):
        a = QAction(text, self)
        if shortcut:
            a.setShortcuts([QKeySequence(s) for s in
                            (shortcut if isinstance(shortcut, (list, tuple)) else [shortcut])])
        if icon is not None:
            a.setIcon(self.style().standardIcon(icon))
        a.setCheckable(checkable)
        a.triggered.connect(self._finish_input)
        a.triggered.connect(slot)
        return a

    def _build_side_panel(self):
        self.thumbs = ThumbnailPanel(self.worker, self)
        self.outline = OutlinePanel(self)
        self.attach_panel = AttachmentPanel(self)
        self.attach_panel.saveRequested.connect(self.save_attachment)
        self.side_tabs = QTabWidget(self)
        self.side_tabs.addTab(self.thumbs, tr("panel.thumbs"))
        self.side_tabs.addTab(self.outline, tr("panel.outline"))
        self.side_tabs.addTab(self.search_panel, tr("panel.search"))
        self.side_tabs.addTab(self.attach_panel, tr("panel.attachments"))
        self.side_tabs.setTabVisible(self.side_tabs.indexOf(self.attach_panel), False)
        # the search tab is opened by Ctrl+F only, so it is never the remembered tab
        self.side_tabs.setCurrentIndex(min(self.settings.side_tab(), 1))
        self.side_tabs.currentChanged.connect(
            lambda i: i != self.side_tabs.indexOf(self.search_panel) and self.settings.set_side_tab(i))
        self.search_panel.reveal = self._show_search_panel
        self.search_panel.conceal = self._hide_search_panel
        self._search_restore = None                # (dock visible, side tab) before Ctrl+F opened the search
        self.dock = QDockWidget(tr("panel.dock"), self)
        self.dock.setObjectName("side_dock")
        self.dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.dock.setWidget(self.side_tabs)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.dock)
        self.resizeDocks([self.dock], [170], Qt.Orientation.Horizontal)
        self.dock.setVisible(self.settings.side_panel())
        self.dock.visibilityChanged.connect(
            lambda _: self.isVisible() and not self.is_full_screen()
            and self.settings.set_side_panel(self.dock.isVisible()))
        self.thumbs.pageRequested.connect(lambda page: self._go_from_panel(page, thumbs=True))
        self.thumbs.widthWanted.connect(
            lambda w: self.resizeDocks([self.dock], [w], Qt.Orientation.Horizontal))
        self.outline.pageRequested.connect(self._go_from_panel)

    def _go_from_panel(self, page: int, thumbs: bool = False):
        self._thumbs_last = thumbs       # Ctrl+A selects every thumbnail after a thumbnail click
        if self.view:
            self.view.go_to(page, force=True)
            self.view.setFocus()

    def _build_actions(self):
        SP = QStyle.StandardPixmap
        on = self._on_view
        self.a_open = self._act(tr("act.open"), self.open_dialog, QKeySequence.StandardKey.Open,
                                SP.SP_DialogOpenButton)
        self.a_close = self._act(tr("act.close_tab"), self.close_document, ["Ctrl+W", "Ctrl+F4"])
        self.a_next_tab = self._act(tr("act.next_tab"), lambda: self._cycle_tab(1), "Ctrl+Tab")
        self.a_prev_tab = self._act(tr("act.prev_tab"), lambda: self._cycle_tab(-1),
                                    ["Ctrl+Shift+Tab", "Ctrl+Shift+Backtab"])
        self.a_save = self._act(tr("act.save"), lambda: self.save(), QKeySequence.StandardKey.Save,
                                SP.SP_DialogSaveButton)
        self.a_save_as = self._act(tr("act.save_as"), lambda: self.save_as(),
                                   "Ctrl+Shift+S")
        self.a_save_password = self._act(tr("act.save_password"), lambda: self.save_with_password())
        self.a_encrypt_cert = self._act(tr("act.encrypt_cert"), lambda: self.encrypt_with_certificates())
        self.a_create_cert = self._act(tr("act.create_cert"), lambda: self.create_certificate())
        self.a_save_text = self._act(tr("act.save_text"), lambda: self.save_text())
        self.a_print = self._act(tr("act.print"), lambda: self.print_document(),
                                 QKeySequence.StandardKey.Print)
        self.convert_actions = [self._act(tr(f"act.conv_{fmt}"), lambda _=False, f=fmt: self.convert_document(f))
                                for fmt in CONVERT_EXT]
        self.a_undo = self._act(tr("act.undo"), self.undo, "Ctrl+Z")
        self.a_redo = self._act(tr("act.redo"), self.redo, ["Ctrl+Y", "Ctrl+Shift+Z"])
        self.a_rot_right = self._act(tr("act.rot_right"), lambda: self.rotate_pages(90),
                                     "Ctrl+R")
        self.a_rot_left = self._act(tr("act.rot_left"), lambda: self.rotate_pages(-90),
                                    "Ctrl+L")
        self.a_delete = self._act(tr("act.delete"), lambda: self.delete_pages(), "Delete")
        self.a_move_up = self._act(tr("act.move_up"), lambda: self.move_selection(-1),
                                   "Ctrl+Shift+Up")
        self.a_move_down = self._act(tr("act.move_down"), lambda: self.move_selection(1),
                                     "Ctrl+Shift+Down")
        self.a_insert_pdf = self._act(tr("act.insert_pdf"), lambda: self.insert_files())
        self.a_insert_blank = self._act(tr("act.insert_blank"), lambda: self.insert_blank_page())
        self.a_extract = self._act(tr("act.extract"), lambda: self.extract_pages())
        self.a_watermark = self._act(tr("act.watermark"), lambda: self.add_watermark())
        self.a_remove_watermark = self._act(tr("act.remove_watermark"), lambda: self.remove_watermark())
        self.a_find = self._act(tr("act.find"), self.search_panel.open, QKeySequence.StandardKey.Find)
        self.a_find_next = self._act(tr("act.find_next"), lambda: self.search_panel.step(1), "F3")
        self.a_find_prev = self._act(tr("act.find_prev"), lambda: self.search_panel.step(-1),
                                     "Shift+F3")
        self.a_exit = self._act(tr("act.exit"), self.close, "Alt+F4")
        self.a_zoom_in = self._act(tr("act.zoom_in"), on(lambda v: v.zoom_in()), ["Ctrl++", "Ctrl+="])
        self.a_zoom_out = self._act(tr("act.zoom_out"), on(lambda v: v.zoom_out()), "Ctrl+-")
        self.a_zoom_in.setIcon(zoom_icon(True))
        self.a_zoom_out.setIcon(zoom_icon(False))
        self.a_actual = self._act(tr("act.actual"), on(lambda v: v.set_zoom(1.0)), "Ctrl+1")
        self.a_fit_width = self._act(tr("act.fit_width"), on(lambda v: v.set_fit_mode(FIT_WIDTH)),
                                     "Ctrl+2", checkable=True)
        self.a_fit_page = self._act(tr("act.fit_page"), on(lambda v: v.set_fit_mode(FIT_PAGE)),
                                    "Ctrl+0", checkable=True)
        self.a_fit_width.setIcon(fit_icon(False))
        self.a_fit_page.setIcon(fit_icon(True))
        self.a_first = self._act(tr("act.first"), on(lambda v: v.go_to(0)), "Ctrl+Home")
        self.a_prev = self._act(tr("act.prev"), on(lambda v: v.prev_page()), "Ctrl+PgUp",
                                SP.SP_ArrowBack)
        self.a_next = self._act(tr("act.next"), on(lambda v: v.next_page()), "Ctrl+PgDown",
                                SP.SP_ArrowForward)
        self.a_last = self._act(tr("act.last"), on(lambda v: v.go_to(v.page_count() - 1)),
                                "Ctrl+End")
        self.a_goto = self._act(tr("act.goto"), self._focus_page_edit, "Ctrl+G")
        self.a_about = self._act(tr("act.about"), self._about)
        self.a_side = self.dock.toggleViewAction()
        self.a_side.setText(tr("act.side"))
        self.a_side.setShortcut("F4")
        self.a_side.setIcon(self.style().standardIcon(SP.SP_FileDialogDetailedView))
        self.mode_group = QActionGroup(self)
        self.mode_actions = {}
        for mode, text, key in ((MODE_CONTINUOUS, tr("act.continuous"), "Ctrl+4"),
                                (MODE_SINGLE, tr("act.single"), "Ctrl+5"),
                                (MODE_TWO, tr("act.two"), "Ctrl+6")):
            a = self._act(text, lambda _=False, m=mode: self._set_view_mode(m), key,
                          checkable=True)
            a.setIcon(mode_icon(mode))
            self.mode_group.addAction(a)
            self.mode_actions[mode] = a
        self.a_cover = self._act(tr("act.cover"), self._toggle_cover, checkable=True)
        self.a_slideshow = self._act(tr("act.slideshow"), self.start_slideshow, "F5")
        self.a_fullscreen = self._act(tr("act.fullscreen"), self.set_full_screen, "F11", checkable=True)
        self._full_state = None   # (maximized, side panel visible) while in full screen
        self.a_slideshow.setIcon(slideshow_icon())
        self.a_fullscreen.setIcon(fullscreen_icon())
        self.a_statusbar = self._act(tr("act.statusbar"), self.set_status_bar, checkable=True)
        self.a_statusbar.setChecked(self.settings.status_bar())
        self.a_menubar = self._act(tr("act.menubar"), self.set_menu_bar, checkable=True)
        self.a_night = self._act(tr("act.night"), self.set_night, checkable=True)
        self.a_night.setChecked(self.settings.night())
        self.a_remember_page = self._act(tr("act.remember_page"), self.settings.set_remember_page,
                                         checkable=True)
        self.a_remember_page.setChecked(self.settings.remember_page())
        self.last_active = time.time()
        self.open_in_group = QActionGroup(self)
        self.a_open_same = self._act(tr("act.open_same_window"), lambda: self.settings.set_open_new_window(False),
                                     checkable=True)
        self.a_open_new = self._act(tr("act.open_new_window"), lambda: self.settings.set_open_new_window(True),
                                    checkable=True)
        for a in (self.a_open_same, self.a_open_new):
            self.open_in_group.addAction(a)
        (self.a_open_new if self.settings.open_new_window() else self.a_open_same).setChecked(True)
        self._slideshow = None
        self.doc_actions = [self.a_close, self.a_save_as, self.a_save_password, self.a_encrypt_cert, self.a_save_text, self.a_print, *self.convert_actions, self.a_rot_left,
                            self.a_rot_right, self.a_move_up, self.a_move_down, self.a_insert_pdf,
                            self.a_insert_blank, self.a_extract, self.a_find, self.a_find_next,
                            self.a_find_prev, self.a_zoom_in, self.a_zoom_out, self.a_actual,
                            self.a_fit_width, self.a_fit_page, self.a_first, self.a_prev,
                            self.a_next, self.a_last, self.a_goto, self.a_slideshow]

    def _build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu(tr("menu.file"))
        m.addAction(self.a_open)
        self.recent_menu = m.addMenu(tr("menu.recent"))
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        m.addSeparator()
        m.addAction(self.a_save)
        m.addAction(self.a_save_as)
        m.addAction(self.a_save_password)
        m.addAction(self.a_encrypt_cert)
        m.addAction(self.a_create_cert)
        m.addAction(self.a_save_text)
        cm = m.addMenu(tr("menu.convert"))
        for a in self.convert_actions:
            cm.addAction(a)
        m.addSeparator()
        m.addAction(self.a_print)
        m.addSeparator()
        m.addAction(self.a_close)
        m.addSeparator()
        m.addAction(self.a_exit)
        m = mb.addMenu(tr("menu.edit"))
        for a in (self.a_undo, self.a_redo, None, self.a_copy, self.a_select_all, None,
                  self.a_capture, self.a_capture_save, None, self.a_find, self.a_find_next,
                  self.a_find_prev):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu(tr("menu.page"))
        for a in (self.a_rot_left, self.a_rot_right, None, self.a_move_up, self.a_move_down,
                  None, self.a_insert_pdf, self.a_insert_blank, None, self.a_extract, None,
                  self.a_watermark, self.a_remove_watermark,
                  self.stamp_menu.menuAction(), None, self.a_delete):
            m.addSeparator() if a is None else m.addAction(a)
        self._build_annot_menu(mb)
        self._build_ai_menu(mb)
        m = mb.addMenu(tr("menu.view"))
        for a in (self.a_zoom_in, self.a_zoom_out, self.a_actual, None,
                  self.a_fit_width, self.a_fit_page, None, *self.mode_actions.values(),
                  self.a_cover, None, self.a_night, None, self.a_slideshow, self.a_fullscreen, None, self.a_menubar, self.a_side, self.a_statusbar, None,
                  self.a_remember_page, None):
            m.addSeparator() if a is None else m.addAction(a)
        om = m.addMenu(tr("menu.open_in"))
        om.addAction(self.a_open_same)
        om.addAction(self.a_open_new)
        lm = m.addMenu(tr("menu.language"))
        self.lang_group = QActionGroup(self)
        self.lang_actions = {}
        for code, name in i18n.LANGUAGES.items():
            a = lm.addAction(name)
            a.setCheckable(True)
            a.setChecked(code == i18n.language())
            a.triggered.connect(lambda _=False, c=code: self.choose_language(c))
            self.lang_group.addAction(a)
            self.lang_actions[code] = a
        m = mb.addMenu(tr("menu.go"))
        for a in (self.a_first, self.a_prev, self.a_next, self.a_last, None, self.a_goto,
                  None, self.a_next_tab, self.a_prev_tab):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu(tr("menu.help"))
        m.addAction(self.a_about)

    def _build_toolbar(self):
        tb = self.addToolBar(tr("toolbar.main"))
        tb.setObjectName("main_toolbar")
        tb.setMovable(False)
        self._build_menu_button(tb)
        tb.addAction(self.a_open)
        self.recent_button = QToolButton(self)          # File > Recent Files as a drop-down button
        self.recent_button.setIcon(recent_icon())
        self.recent_button.setToolTip(plain_text(tr("menu.recent")))
        self.recent_button.setMenu(self.recent_menu)
        self.recent_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.recent_button.setObjectName("recent_button")
        tb.addWidget(self.recent_button)
        tb.addAction(self.a_save)
        tb.addAction(self.a_side)
        tb.addSeparator()
        tb.addAction(self.a_prev)
        self.page_edit = QLineEdit(self)
        self.page_edit.setFixedWidth(50)
        self.page_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_edit.setValidator(QIntValidator(1, 999999, self))
        self.page_edit.returnPressed.connect(self._on_page_edit)
        tb.addWidget(self.page_edit)
        self.page_total = QLabel(" / 0 ", self)
        tb.addWidget(self.page_total)
        tb.addAction(self.a_next)
        tb.addSeparator()
        tb.addAction(self.a_zoom_out)
        self.zoom_combo = QComboBox(self)
        self.zoom_combo.setEditable(True)
        self.zoom_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.zoom_combo.setFixedWidth(80)
        self.zoom_combo.addItems([f"{round(z * 100)}%" for z in ZOOM_STEPS])
        self.zoom_combo.textActivated.connect(self._on_zoom_text)
        tb.addWidget(self.zoom_combo)
        tb.addAction(self.a_zoom_in)
        tb.addSeparator()
        tb.addAction(self.a_fit_width)
        tb.addAction(self.a_fit_page)
        tb.addSeparator()
        for a in self.mode_actions.values():
            tb.addAction(a)
        tb.addSeparator()
        tb.addAction(self.a_slideshow)
        tb.addAction(self.a_fullscreen)
        self._add_annot_toolbar(tb)
        self._add_ai_button(tb)
        self._tidy_toolbar(tb)
        tb.setStyleSheet(TOOLBAR_STYLE)

    @staticmethod
    def _tidy_toolbar(tb) -> None:
        """Toolbar buttons: no menu access key like '(I)' (it does nothing there); the tooltip shows the shortcut."""
        for a in tb.actions():
            if a.isSeparator() or not a.text():
                continue
            text = plain_text(a.text())
            a.setIconText(text)
            keys = a.shortcuts()
            if keys:
                text += f" ({keys[0].toString(QKeySequence.SequenceFormat.NativeText)})"
            a.setToolTip(text)

    def _build_statusbar(self):
        sb = self.statusBar()
        self.status_page = QLabel(self)
        self.status_zoom = QLabel(self)
        sb.addPermanentWidget(self.status_page)
        sb.addPermanentWidget(self.status_zoom)

    # ---------------- File ----------------
    def open_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("dlg.open"), self.settings.last_dir(),
                                                tr("filter.open"))
        self.open_paths(paths)

    def handover(self, msg: dict) -> dict:
        """A later start of the program (app.single_instance). "query": show the given files that are open here
        and say which; "open": open the files here. Both bring the window forward when there is something to see."""
        paths = msg.get("paths", [])
        if msg.get("cmd") == "query":
            found = [p for p in paths if self.find_tab(p) >= 0]
            if found:
                self.show_tab(self.find_tab(found[-1]))
                self.bring_to_front()
            return {"open": found, "active": self.last_active}
        self.bring_to_front()
        # Reply first: opening may ask for a password, and the sender opens the files itself after REPLY_TIMEOUT
        QTimer.singleShot(0, lambda: self.open_paths(paths))
        return {"ok": True}

    def changeEvent(self, event):
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.last_active = time.time()     # the most recent window gets files opened from Explorer
        super().changeEvent(event)

    def bring_to_front(self) -> None:
        """Restore the window if minimized and bring it to the front."""
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def open_paths(self, paths) -> int:
        """Open several files. Returns how many were opened (or were already open)."""
        return sum(1 for p in paths if self.open_path(p))

    def find_tab(self, path: str) -> int:
        key = os.path.normcase(os.path.abspath(path))
        for i, v in enumerate(self.views()):
            if os.path.normcase(v.document().path) == key:
                return i
        return -1

    def open_path(self, path: str) -> bool:
        path = os.path.abspath(path)
        i = self.find_tab(path)
        if i >= 0:  # already open -> switch to that tab
            self.show_tab(i)
            return True
        doc = self._open_document(path)
        if doc is None:
            self._refresh_start_pages()   # a missing file was dropped from the recent list
            return False
        view = self._add_tab(doc)
        self._restore_position(view)
        if doc.attachments_locked:
            self.statusBar().showMessage(tr("status.attach_locked"), 6000)
        else:
            self._form_hint(doc)
        self.settings.add_recent(path)
        self.settings.set_last_dir(os.path.dirname(path))
        return True

    def _open_document(self, path: str):
        """Open a PdfDocument, asking for its password; shows errors and returns None on failure."""
        from core.document import CertificateRequired, DocumentError, PdfDocument  # lazy import
        from ui.dialogs.password_dialog import ask_password
        self.statusBar().showMessage(tr("status.opening"))
        try:
            try:
                doc = PdfDocument(path)
            except CertificateRequired:
                self.statusBar().clearMessage()
                doc = self._open_with_certificate(path)
                if doc is None:
                    return None
        except DocumentError as e:
            self.statusBar().clearMessage()
            QMessageBox.warning(self, APP_NAME, tr("msg.open_failed", path=path, err=e))
            if not os.path.exists(path):
                self.settings.remove_recent(path)
            return None
        self.statusBar().clearMessage()
        retry = False
        while doc.needs_password:
            pw = ask_password(self, doc.name, retry)
            if pw is None:
                doc.close()
                return None
            retry = not doc.authenticate(pw)
        if doc.page_count == 0:
            doc.close()
            QMessageBox.warning(self, APP_NAME, tr("msg.no_pages"))
            return None
        return doc

    def _open_with_certificate(self, path: str):
        """Open a file with certificate security (core.pubsec). Returns None if cancelled; DocumentError for
        other failures goes to the caller."""
        from core.document import PdfDocument
        return self._with_certificate(os.path.basename(path), lambda key: PdfDocument(path, key))

    def _with_certificate(self, filename: str, attempt, **ask):
        """attempt(key) with a certificate key: the keys already loaded in this window first (several files for
        the same certificate ask only once), then ask_certificate() until one works. attempt raises
        CertificateRequired for a key that doesn't fit. Returns its result, or None if cancelled."""
        from core import pubsec
        from core.document import CertificateRequired
        if self._store_keys is None:        # Windows certificate store: read once per window
            self._store_keys = pubsec.store_keys()
        for key in self._cert_keys + self._store_keys:
            try:
                return attempt(key)
            except CertificateRequired:
                pass
        pfx, error = self.settings.cert_path(), ""
        while True:
            ans = self.ask_certificate(filename, pfx, error, **ask)
            if ans is None:
                return None
            pfx, pw, remember = (ans + (False,))[:3]
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                key = pubsec.load_key(pfx, pw)
                result = attempt(key)
            except (pubsec.CertError, CertificateRequired) as e:
                error = str(e)
                continue
            finally:
                QApplication.restoreOverrideCursor()
            self._cert_keys.append(key)
            self.settings.set_cert_path(pfx)
            self.settings.set_cert_remember(remember)
            if remember:
                self.remember_certificate(pfx, pw)
            return result

    def remember_certificate(self, pfx: str, password: str) -> None:
        """Add the .pfx to the Windows certificate store (pubsec.remember_key), so later files open without
        asking. Replaced in tests: they must not touch the user's store."""
        from core import pubsec
        if pubsec.remember_key(pfx, password):
            self._store_keys = None         # read again, with the new certificate
            self.notify(tr("cert.remembered"))
        else:
            self.notify(tr("cert.err_remember"))

    def ask_certificate(self, filename: str, pfx: str, error: str, prompt: str = "cert.prompt"):
        """(.pfx path, password, remember in Windows) or None. prompt: the dialog text's key. Replaced in tests
        (which may return only (path, password))."""
        from ui.dialogs.cert_dialog import ask_certificate
        return ask_certificate(self, filename, pfx, error, prompt, self.settings.cert_remember())

    def save_attachment(self, name: str, path: str | None = None) -> bool:
        """Save attachment name of the current tab to a file. Attachments encrypted for certificates are
        decrypted with a certificate key (_with_certificate)."""
        from core.document import CertificateRequired, DocumentError
        view = self.view
        if view is None:
            return False
        doc = view.document()
        path = path or self.ask_attachment_path(name)
        if not path:
            return False
        try:
            try:
                data = doc.attachment_data(name)
            except CertificateRequired:
                data = self._with_certificate(doc.name, lambda key: doc.attachment_data(name, key),
                                              prompt="cert.prompt_attach")
                if data is None:
                    return False
            with open(path, "wb") as f:
                f.write(data)
        except (DocumentError, OSError) as e:
            QMessageBox.warning(self, APP_NAME, tr("msg.save_failed", path=path, err=e))
            return False
        self.statusBar().showMessage(tr("status.attach_saved", name=os.path.basename(path)), 4000)
        return True

    def ask_attachment_path(self, name: str) -> str | None:
        """Target file for an attachment. Replaced in tests."""
        base = os.path.join(self.settings.last_dir() or os.path.dirname(self.view.document().path), name)
        path, _ = QFileDialog.getSaveFileName(self, tr("dlg.save_attachment"), base, tr("filter.all"))
        return path or None

    def _add_tab(self, doc) -> PageView:
        view = PageView(self.worker, self.tabs)
        cur = self.view
        view.resize(cur.size() if cur else self.stack.size())  # so the fit zoom is right from the start
        view._fit = self.settings.fit_mode()
        view.set_view_mode(self.settings.view_mode(), self.settings.cover())
        view.set_night(self.settings.night())
        view.set_document(doc)
        # Only react to signals from the current tab
        view.pageChanged.connect(lambda i, v=view: v is self.view and self._on_page_changed(i))
        view.zoomChanged.connect(lambda z, v=view: v is self.view and self._on_zoom_changed(z))
        view.fitModeChanged.connect(
            lambda m, v=view: v is self.view and self._on_fit_changed(m))
        self._connect_annot(view)
        i = self.tabs.addTab(view, doc.name)
        self.tabs.setTabToolTip(i, doc.path)
        self.tabs.setCurrentIndex(i)
        return view

    def set_night(self, on: bool) -> None:
        """View > Night Mode: dark pages with light text in every tab (display only; saved as a setting)."""
        on = bool(on)
        self.a_night.setChecked(on)
        self.settings.set_night(on)
        for v in self.views():
            v.set_night(on)

    def _restore_position(self, view) -> None:
        """Go to the page (and hand-set zoom) where this file was closed last time (View > Remember Last Page)."""
        if not self.settings.remember_page():
            return
        pos = self.settings.position(view.document().path)
        if pos is None:
            return
        page, zoom = pos
        if zoom:
            view.set_zoom(zoom)
        if page:
            view.go_to(page, force=True)

    def _remember_position(self, view) -> None:
        doc = view.document()
        if doc and self.settings.remember_page():     # off (default): no list of read files is kept
            zoom = view.zoom() if view.fit_mode() == FIT_NONE else 0.0
            self.settings.set_position(doc.path, view.page(), zoom)

    def close_tab(self, index: int) -> bool:
        """Close a tab. Asks to save a modified document; returns False if cancelled."""
        view = self.tabs.widget(index)
        if view is None:
            return False
        if not self._maybe_save(view):
            return False
        self._remember_position(view)
        doc = view.document()
        if view is self._active:
            self._active = None
        view.dispose()
        self._closing = True
        self.tabs.removeTab(index)   # -> currentChanged activates another tab
        self._closing = False
        view.deleteLater()
        if doc:
            doc.close()
        if self.tabs.count() == 0:
            self._home = False
            self._on_tab_changed()
        else:
            self._sync_home()
            self._update_ui()
        return True

    # ---------------- Editing ----------------
    def target_pages(self) -> list[int]:
        """Edit target: the thumbnail selection if the panel is visible, otherwise the current page."""
        v = self.view
        if v is None:
            return []
        return self._thumb_selection() or [v.page()]

    def _thumb_selection(self) -> list[int]:
        if not self.dock.isHidden() and self.side_tabs.currentWidget() is self.thumbs:
            return self.thumbs.selected_pages()
        return []

    def _edit(self, fn) -> bool:
        view = self.view
        if view is None:
            return False
        try:
            sel = fn(view.document())
        except ValueError as e:
            self.statusBar().showMessage(str(e), 4000)
            return False
        if sel is None:
            return False
        self._after_edit(view, sel)
        return True

    def _after_edit(self, view, sel: list[int]) -> None:
        """Refresh the view after an edit or undo (edits always happen in the current tab)."""
        doc = view.document()
        self.thumbs.set_document(doc)
        gen = self.worker.set_document(doc)   # the worker reopens with the new page list
        view.set_active(gen)
        view.reload_document(sel[0] if sel else None)
        self.thumbs.select_pages(sel)
        self.outline.set_document(doc)
        self.search_panel.document_changed()
        self._update_tab_title(view)
        self._update_ui()

    def rotate_pages(self, degrees: int, pages=None) -> bool:
        return self._edit(lambda d: d.rotate(pages or self.target_pages(), degrees))

    def delete_pages(self, pages=None) -> bool:
        """Delete pages after asking (confirm_delete). Deleting every page is refused without asking."""
        view = self.view
        pages = sorted(set(pages or self.target_pages()))
        if view is None or not pages:
            return False
        if len(pages) >= view.page_count():
            self.statusBar().showMessage(tr("err.delete_all"), 4000)
            return False
        if not self.confirm_delete(pages):
            return False
        return self._edit(lambda d: d.delete(pages))

    def confirm_delete(self, pages: list[int]) -> bool:
        """Ask before deleting pages (0-based). Replaced in tests."""
        B = QMessageBox.StandardButton
        ans = QMessageBox.question(
            self, APP_NAME,
            tr("msg.confirm_delete", count=len(pages), pages=page_ranges(pages)),
            B.Yes | B.No, B.Yes)
        return ans == B.Yes

    def move_pages(self, pages, to: int) -> bool:
        return self._edit(lambda d: d.move(pages, to))

    def move_selection(self, step: int) -> bool:
        """Move the target pages one step forward (-1) or back (+1)."""
        pages = self.target_pages()
        if not pages or self.view is None:
            return False
        if step < 0:
            return pages[0] > 0 and self.move_pages(pages, pages[0] - 1)
        n = self.view.page_count()
        return pages[-1] < n - 1 and self.move_pages(pages, pages[-1] + 2)

    def ask_insert_paths(self) -> list[str]:
        """PDF files to insert. Replaced in tests."""
        paths, _ = QFileDialog.getOpenFileNames(self, tr("dlg.insert_pdf"),
                                                self.settings.last_dir(), tr("filter.open"))
        return paths

    def insert_files(self, paths=None, at: int | None = None) -> bool:
        """Insert every page of the PDF files before page at (default: after the thumbnail selection, or at the end)."""
        view = self.view
        if view is None:
            return False
        paths = self.ask_insert_paths() if paths is None else paths
        if not paths:
            return False
        if at is None:
            sel = self._thumb_selection()
            at = sel[-1] + 1 if sel else view.page_count()
        others = [d for d in (self._open_document(os.path.abspath(p)) for p in paths) if d]
        if not others:
            return False
        count = sum(o.page_count for o in others)
        if not self._edit(lambda d: d.insert_documents(others, at)):
            return False
        self.statusBar().showMessage(tr("status.inserted", count=count), 4000)
        return True

    def insert_blank_page(self) -> bool:
        """Insert a blank page, the size of the last target page, after the target pages."""
        pages = self.target_pages()
        if not pages:
            return False
        size = self.doc.page_size(pages[-1])
        return self._edit(lambda d: d.insert_blank(pages[-1] + 1, size))

    def ask_extract_path(self, view) -> str | None:
        """Path for the extracted pages. Replaced in tests."""
        base = os.path.splitext(view.document().path)[0] + "_extract.pdf"
        path, _ = QFileDialog.getSaveFileName(self, tr("dlg.extract"), base, tr("filter.pdf"))
        return path or None

    def extract_pages(self, path: str | None = None, pages=None) -> bool:
        """Save the target pages (edits applied) as a new PDF. The document itself is unchanged."""
        view = self.view
        pages = pages or self.target_pages()
        if view is None or not pages:
            return False
        path = path or self.ask_extract_path(view)
        if not path:
            return False
        target = os.path.abspath(path)
        if self.find_tab(target) >= 0:
            QMessageBox.warning(self, APP_NAME, tr("msg.open_in_other_tab", path=target))
            return False
        if self._warn_used_elsewhere(target, view):
            return False
        from core.document import DocumentError
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            view.document().export_pages(pages, target)
            err = None
        except DocumentError as e:
            err = str(e)
        finally:
            QApplication.restoreOverrideCursor()
        if err is not None:
            QMessageBox.warning(self, APP_NAME, tr("msg.save_failed", path=target, err=err))
            return False
        self.statusBar().showMessage(tr("status.saved", path=target), 5000)
        return True

    def ask_print(self, printer, view) -> bool:
        """Show the print dialog (printer, copies, range). Replaced in tests."""
        from app.printing import make_dialog
        dlg = make_dialog(printer, view.page_count(), self)
        dlg.setWindowTitle(tr("dlg.print"))
        return dlg.exec() == QDialog.DialogCode.Accepted

    def print_document(self, printer=None) -> bool:
        """Print the current tab as shown on screen (page edits and unsaved annotations included)."""
        view = self.view
        if view is None:
            return False
        from app import printing  # lazy: QtPrintSupport is only loaded when printing
        printer = printer or printing.new_printer()
        printer.setDocName(view.document().name)
        if not self.ask_print(printer, view):
            return False
        pages = printing.pages_to_print(printer, view.page(), view.page_count())
        progress, step = self._progress(tr("status.printing"), len(pages))
        try:
            ok = printing.print_pages(view.document(), printer, pages, step)
            err = None if ok or progress.wasCanceled() else tr("msg.print_failed")
        except Exception as e:  # rendering errors must not lose the user's unsaved edits
            ok, err = False, f"{tr('msg.print_failed')}\n{e}"
        finally:
            progress.close()
        if err:
            QMessageBox.warning(self, APP_NAME, err)
        elif ok:
            self.statusBar().showMessage(tr("status.printed", n=len(pages)), 5000)
        return ok

    def _progress(self, text: str, count: int):
        """Window-modal progress dialog and a step(i) callback that returns False once cancelled."""
        progress = QProgressDialog(text, tr("btn.cancel"), 0, count, self)
        progress.setWindowTitle(APP_NAME)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(500)

        def step(i):
            progress.setValue(i)
            return not progress.wasCanceled()

        return progress, step

    def _run_busy(self, fn) -> None:
        """Run fn on a worker thread behind a window-modal busy dialog (no cancel), so the window keeps painting
        (pyHanko's re-encryption when saving a file with certificate security). fn must not touch Qt or a
        PdfDocument. Errors are re-raised here."""
        import threading
        from PySide6.QtCore import QEventLoop
        result = {}

        def work():
            try:
                fn()
            except BaseException as e:
                result["error"] = e

        thread = threading.Thread(target=work, name="busy", daemon=True)
        thread.start()
        thread.join(0.3)                      # short jobs finish without a dialog
        if thread.is_alive():
            dlg = QProgressDialog(tr("status.saving"), "", 0, 0, self)
            dlg.setWindowTitle(APP_NAME)
            dlg.setCancelButton(None)
            dlg.setWindowModality(Qt.WindowModality.WindowModal)
            dlg.setMinimumDuration(0)
            dlg.show()
            while thread.is_alive():
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
                thread.join(0.03)
            dlg.close()
        if "error" in result:
            raise result["error"]

    @staticmethod
    def _run_threaded(job, progress) -> list[str]:
        """Run a thread-safe export Job (pdf2docx) on a worker thread while the UI keeps painting.

        The thread only reports the page index and reads the cancel flag (plain values, no Qt calls); this loop
        moves them to and from the window-modal progress dialog. Cancel takes effect at the next page."""
        import threading
        from PySide6.QtCore import QEventLoop
        state = {"page": 0, "cancel": False}
        result = {}

        def step(i):
            state["page"] = i
            return not state["cancel"]

        def work():
            try:
                result["paths"] = job.run(step)
            except BaseException as e:  # re-raised on the UI thread
                result["error"] = e

        thread = threading.Thread(target=work, name="convert", daemon=True)
        progress.setMinimumDuration(0)
        progress.setValue(0)
        thread.start()
        while thread.is_alive():
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
            thread.join(0.03)
            progress.setValue(state["page"])
            state["cancel"] = progress.wasCanceled()
        if "error" in result:
            raise result["error"]
        return result["paths"]  # [] if the job saw the cancel; a file finished meanwhile is kept

    def ask_convert_path(self, view, fmt: str) -> str | None:
        """Target file for File > Convert (fmt: a CONVERT_EXT key). Replaced in tests."""
        base = os.path.splitext(view.document().path)[0] + CONVERT_EXT[fmt]
        path, _ = QFileDialog.getSaveFileName(self, tr("dlg.convert"), base, tr(f"filter.{fmt}"))
        return path or None

    def confirm_overwrite(self, paths: list[str]) -> bool:
        """Ask before replacing existing files that no dialog has confirmed yet. Replaced in tests."""
        B = QMessageBox.StandardButton
        ans = QMessageBox.question(
            self, APP_NAME, tr("msg.confirm_overwrite", n=len(paths), name=os.path.basename(paths[0])),
            B.Yes | B.No, B.No)
        return ans == B.Yes

    def convert_document(self, fmt: str, path: str | None = None) -> bool:
        """Convert the whole current tab (edits included) to images (one file per page), docx, xlsx or pptx."""
        view = self.view
        if view is None:
            return False
        path = path or self.ask_convert_path(view, fmt)
        if not path:
            return False
        target = os.path.abspath(path)
        if not os.path.splitext(target)[1]:
            target += CONVERT_EXT[fmt]
        from core import export
        from core.document import DocumentError
        if export.EXTENSIONS.get(os.path.splitext(target)[1].lower()) in ("png", "jpeg"):
            from core.export.images import image_paths
            # the dialog only confirmed `target`; several pages are written as name_001.png, ...
            taken = [p for p in image_paths(target, range(view.page_count()))
                     if p != target and os.path.exists(p)]
            if taken and not self.confirm_overwrite(taken):
                return False
        progress, step = self._progress(tr("status.converting"), view.page_count())
        try:
            job = export.prepare(view.document(), target)
            progress.setMaximum(job.steps)
            written = self._run_threaded(job, progress) if job.threaded else job.run(step)
            err = None
        except DocumentError as e:
            written, err = [], str(e)
        finally:
            progress.close()
        if err is not None:
            QMessageBox.warning(self, APP_NAME, tr("msg.save_failed", path=target, err=err))
            return False
        if written:
            self.statusBar().showMessage(tr("status.converted", n=len(written), path=written[0]), 5000)
        return bool(written)

    def undo(self) -> bool:
        return self._history_step(undo=True)

    def redo(self) -> bool:
        return self._history_step(undo=False)

    # ---------------- Saving ----------------
    def save_question(self, view) -> QMessageBox:
        """The "save changes?" box with Windows' usual Save / Don't Save / Cancel (Qt's default says "Discard")."""
        B = QMessageBox.StandardButton
        box = QMessageBox(QMessageBox.Icon.Question, APP_NAME,
                          tr("msg.confirm_save", name=view.document().name), B.Save | B.Discard | B.Cancel, self)
        box.setDefaultButton(B.Save)
        for button, key in ((B.Save, "btn.save"), (B.Discard, "btn.dont_save"), (B.Cancel, "btn.cancel")):
            box.button(button).setText(tr(key))
        return box

    def confirm_save(self, view) -> str:
        """When closing a modified document: 'save' / 'discard' / 'cancel'. Replaced in tests."""
        self.show_tab(self.tabs.indexOf(view))
        B = QMessageBox.StandardButton
        ans = self.save_question(view).exec()
        return {B.Save: "save", B.Discard: "discard"}.get(B(ans), "cancel")

    def ask_save_path(self, view) -> str | None:
        """Path for Save As. Replaced in tests."""
        # always a .pdf name: a converted .hwpx is saved as a new PDF
        doc = view.document()
        # a signed file gets another name, so the signed original is not replaced by just pressing Enter
        base = os.path.splitext(doc.path)[0] + ("_edited" if doc.signed() else "") + ".pdf"
        path, _ = QFileDialog.getSaveFileName(self, tr("dlg.save_as"), base, tr("filter.pdf"))
        return path or None

    def signed_question(self, view, replace: bool) -> tuple[QMessageBox, dict]:
        """The box of confirm_signed() and its buttons -> answers."""
        box = QMessageBox(QMessageBox.Icon.Warning, APP_NAME,
                          tr("msg.signed_replace" if replace else "msg.signed_copy", name=view.document().name),
                          parent=self)
        R, answers = QMessageBox.ButtonRole, {}
        if replace:
            answers[box.addButton(tr("btn.save_new"), R.AcceptRole)] = "new"
        answers[box.addButton(tr("btn.save_anyway"), R.DestructiveRole if replace else R.AcceptRole)] = "save"
        cancel = box.addButton(tr("btn.cancel"), R.RejectRole)
        answers[cancel] = "cancel"
        box.setDefaultButton(next(iter(answers)))
        box.setEscapeButton(cancel)
        return box, answers

    def confirm_signed(self, view, replace: bool) -> str:
        """Before saving breaks an electronic signature: 'save' / 'new' (Save As; only when the signed file itself
        would be replaced) / 'cancel'. Replaced in tests."""
        self.show_tab(self.tabs.indexOf(view))
        box, answers = self.signed_question(view, replace)
        box.exec()
        return answers.get(box.clickedButton(), "cancel")

    def _maybe_save(self, view) -> bool:
        view.finish_form()
        doc = view.document()
        if doc is None or not doc.modified:
            return True
        ans = self.confirm_save(view)
        if ans == "save":
            return self.save(view)
        return ans == "discard"

    def save_as(self, path: str | None = None, view=None) -> bool:
        view = view or self.view
        if view is None:
            return False
        path = path or self.ask_save_path(view)
        return bool(path) and self.save(view, path)

    def ask_doc_password(self, view) -> str | None:
        """New password, "" for none, None if cancelled. Replaced in tests."""
        from ui.dialogs.protect_dialog import ask_new_password
        return ask_new_password(self, view.document().has_password)

    def save_with_password(self, view=None, password: str | None = None, path: str | None = None) -> bool:
        """File > Save with Password: choose a password (or, for a protected file, none), then where to save."""
        view = view or self.view
        if view is None:
            return False
        if password is None:
            password = self.ask_doc_password(view)
            if password is None:
                return False
        path = path or self.ask_save_path(view)
        return bool(path) and self.save(view, path, password)

    def ask_recipients(self, spec: dict, error: str) -> dict | None:
        """Recipients, own certificate and permissions for Encrypt with Certificates. Replaced in tests."""
        from ui.dialogs.recipients_dialog import ask_recipients
        return ask_recipients(self, spec, error, [k.path for k in self._cert_keys], self.create_certificate)

    def ask_identity(self) -> dict | None:
        """Name, e-mail, password and years for a new certificate. Replaced in tests."""
        from ui.dialogs.identity_dialog import ask_identity
        return ask_identity(self)

    def ask_identity_path(self, name: str) -> str | None:
        """Where to save the new .pfx (the .cer goes next to it). Replaced in tests."""
        from PySide6.QtCore import QStandardPaths
        folder = os.path.dirname(self.settings.cert_path()) or QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation)
        base = os.path.join(folder, "".join(c for c in name if c not in '\\/:*?"<>|') or "certificate")
        path, _ = QFileDialog.getSaveFileName(self, tr("ident.save"), base + ".pfx", tr("ident.filter"))
        return path or None

    def create_certificate(self) -> str | None:
        """File > Create Certificate: a self-signed certificate as name.pfx (private, with password) and
        name.cer (public, for others). Its key is loaded into this window and becomes the default certificate.
        Returns the .pfx path, or None."""
        from core import pubsec
        spec = self.ask_identity()
        if spec is None:
            return None
        pfx = self.ask_identity_path(spec["name"])
        if not pfx:
            return None
        if not pfx.lower().endswith((".pfx", ".p12")):
            pfx += ".pfx"
        cer = os.path.splitext(pfx)[0] + ".cer"
        if os.path.exists(cer) and not self.confirm_overwrite([cer]):
            return None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            pubsec.create_identity(pfx, cer, spec["name"], spec["password"], spec["email"], spec["years"])
            key = pubsec.load_key(pfx, spec["password"])
        except pubsec.CertError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP_NAME, str(e))
            return None
        QApplication.restoreOverrideCursor()
        self._cert_keys.append(key)
        self.settings.set_cert_path(pfx)
        self.notify(tr("ident.done", pfx=pfx, cer=cer))
        return pfx

    def ask_encrypted_path(self, view) -> str | None:
        """Target of Encrypt with Certificates. Replaced in tests."""
        base = os.path.splitext(view.document().path)[0] + "_encrypted.pdf"
        path, _ = QFileDialog.getSaveFileName(self, tr("act.encrypt_cert"), base, tr("filter.pdf"))
        return path or None

    def _own_certificate(self, path: str, password: str):
        """The author's certificate: from a key loaded in this window, a .pfx (password) or a .cer file.
        Raises pubsec.CertError."""
        from core import pubsec
        key = os.path.normcase(os.path.abspath(path))
        for k in self._cert_keys:
            if k.path and os.path.normcase(os.path.abspath(k.path)) == key:
                return k.cert
        if path.lower().endswith((".pfx", ".p12")):
            k = pubsec.load_key(path, password)
            pubsec.check_cert(k.cert)
            self._cert_keys.append(k)
            return k.cert
        return pubsec.load_cert(path)

    def encrypt_with_certificates(self, path: str | None = None) -> bool:
        """File > Encrypt with Certificates: save the current tab (edits applied) as a new PDF that only the
        chosen certificates' owners can open (AES-256). The tab keeps showing the original."""
        from core import pubsec
        from core.document import DocumentError
        view = self.view
        if view is None:
            return False
        spec, error = self.settings.recipients(), ""
        if not spec.get("own_path"):
            spec["own_path"] = self.settings.cert_path()
        while True:
            ans = self.ask_recipients(spec, error)
            if ans is None:
                return False
            spec = ans
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                certs = [pubsec.load_cert(p) for p in spec["recipients"]]
                own = self._own_certificate(spec["own_path"], spec.get("own_pw", "")) if spec["own"] else None
            except pubsec.CertError as e:
                error = str(e)
                continue
            finally:
                QApplication.restoreOverrideCursor()
            break
        self.settings.set_recipients(spec)
        path = path or self.ask_encrypted_path(view)
        if not path:
            return False
        target = os.path.abspath(path)
        if self.find_tab(target) >= 0:
            QMessageBox.warning(self, APP_NAME, tr("msg.open_in_other_tab", path=target))
            return False
        if self._warn_used_elsewhere(target, view):
            return False
        self.statusBar().showMessage(tr("status.saving"))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            view.document().export_encrypted(target, certs, own, run=self._run_busy, printing=spec["print"],
                                             copying=spec["copy"], editing=spec["edit"])
            err = None
        except DocumentError as e:
            err = str(e)
        finally:
            QApplication.restoreOverrideCursor()
        if err is not None:
            self.statusBar().clearMessage()
            QMessageBox.warning(self, APP_NAME, tr("msg.save_failed", path=target, err=err))
            return False
        self.statusBar().showMessage(tr("status.saved", path=target), 5000)
        return True

    def save(self, view=None, path: str | None = None, password: str | None = None,
             signed_ok: bool = False) -> bool:
        """Save the document of view (default: current tab) to path (default: the original file).
        password: None keeps the file's protection, "" removes it, other text encrypts with it (AES-256).
        signed_ok: the user already agreed to lose the file's electronic signature."""
        view = view or self.view
        if view is None:
            return False
        doc = view.document()
        if doc.converted and (not path or os.path.normcase(os.path.abspath(path)) == os.path.normcase(doc.path)):
            return self.save_as(view=view)   # never write a PDF over the .hwpx (or other non-PDF) original
        target = os.path.abspath(path or doc.path)
        i = self.find_tab(target)
        if i >= 0 and self.tabs.widget(i) is not view:
            QMessageBox.warning(self, APP_NAME,
                                tr("msg.open_in_other_tab", path=target))
            return False
        if self._warn_used_elsewhere(target, view):
            return False
        if not signed_ok and not doc.attachments_locked and doc.signed():     # locked: save() refuses anyway
            answer = self.confirm_signed(view, os.path.normcase(target) == os.path.normcase(doc.path))
            if answer == "new":
                path = self.ask_save_path(view)
                return bool(path) and self.save(view, path, password, signed_ok=True)
            if answer != "save":
                return False
        from core.document import DocumentError
        active = view is self._active
        self.statusBar().showMessage(tr("status.saving"))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        # close the threads' file handles first (Windows file locking); a huge page may take a while to render
        if active:
            self.search_panel.release()
        else:
            self.search_panel.wait_cancelled()
        self.worker.release(30)
        try:
            doc.save(target, password, run=self._run_busy)
            ok = True
        except DocumentError as e:
            ok = False
            err = str(e)
        finally:
            QApplication.restoreOverrideCursor()
        # The saved file has the same page layout as the edits -> keep the view cache, just reconnect the worker
        cur = self._active
        gen = self.worker.set_document(cur.document() if cur else None)
        if cur is not None:
            cur.set_active(gen)
            self.thumbs._timer.start()
        if not ok:
            self.statusBar().clearMessage()
            QMessageBox.warning(self, APP_NAME, tr("msg.save_failed", path=target, err=err))
            return False
        if active:
            self.search_panel.document_changed()
        self.settings.add_recent(target)
        self._update_tab_title(view)
        self._update_ui()
        self.statusBar().showMessage(tr("status.saved", path=target), 5000)
        return True

    def _warn_used_elsewhere(self, target: str, view) -> bool:
        """True (after a warning) if another tab has pages inserted from target. Windows would refuse to replace
        the file anyway (that tab holds it open), and changing it would break that tab's page references."""
        key = os.path.normcase(target)
        for v in self.views():
            doc = v.document()
            if v is not view and doc and key in {os.path.normcase(p) for p in doc.source_paths()[1:]}:
                QMessageBox.warning(self, APP_NAME, tr("msg.used_by_other_tab", name=doc.name, path=target))
                return True
        return False

    def _update_tab_title(self, view) -> None:
        i = self.tabs.indexOf(view)
        doc = view.document()
        if i >= 0 and doc:
            self.tabs.setTabText(i, doc.name + (" *" if doc.modified else ""))
            self.tabs.setTabToolTip(i, doc.path)

    def save_text(self, path: str | None = None) -> bool:
        """Save the whole text of the current document as a UTF-8 .txt file."""
        doc = self.doc
        if doc is None:
            return False
        if not path:
            base = os.path.splitext(doc.path)[0] + ".txt"
            path, _ = QFileDialog.getSaveFileName(self, tr("dlg.save_text"), base,
                                                  tr("filter.txt"))
            if not path:
                return False
        from core.search import extract_text
        self.statusBar().showMessage(tr("status.extracting"))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            text = extract_text(doc)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            self.statusBar().clearMessage()
            QMessageBox.warning(self, APP_NAME, tr("msg.save_failed", path=path, err=e))
            return False
        QApplication.restoreOverrideCursor()
        self.statusBar().showMessage(tr("status.saved", path=path), 5000)
        return True

    def close_document(self) -> bool:
        return self.view is not None and self.close_tab(self.tabs.currentIndex())

    def _cycle_tab(self, step: int) -> None:
        n = self.tabs.count()
        if self._home:
            self.show_tab()
        elif n > 1:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % n)

    def _on_tab_changed(self) -> None:
        view = self.view
        if view is self._active and view is not None:
            return  # an earlier tab was closed and only the index changed
        if self._active is not None:
            self._active.set_active(None)
        self._active = view
        doc = view.document() if view else None
        gen = self.worker.set_document(doc)
        if view:
            view.set_active(gen)
        self.thumbs.set_document(doc)
        self.outline.set_document(doc)
        self.attach_panel.set_document(doc)
        # the tab only for documents with attachments: four tabs crowd the narrow panel
        self.side_tabs.setTabVisible(self.side_tabs.indexOf(self.attach_panel), bool(self.attach_panel.names()))
        self.search_panel.set_view(view)
        if view is None and self.search_panel.isVisible():
            self.search_panel.close_bar()
        self.stack.setCurrentIndex(1 if self.tabs.count() else 0)
        self._sync_home()
        self._on_view_mode_changed()
        self._update_ui()
        if view:
            view.setFocus()

    def _fill_recent_menu(self):
        m = self.recent_menu
        m.clear()
        files = self.settings.recent_files()[:MENU_RECENT]
        for i, path in enumerate(files, 1):
            a = m.addAction(f"&{i % 10}  {path}")
            a.triggered.connect(lambda _=False, p=path: self.open_path(p))
        if files:
            m.addSeparator()
            m.addAction(tr("recent.clear"), self._clear_recent)
        else:
            m.addAction(tr("recent.none")).setEnabled(False)

    def _clear_recent(self):
        self.settings.clear_recent()
        self._refresh_start_pages()

    def _refresh_start_pages(self) -> None:
        self.empty.refresh()
        self.home.refresh()

    # ---------------- Search panel ----------------
    SEARCH_WIDTH = 280      # the side panel is widened to at least this for the result list

    def _show_search_panel(self) -> None:
        """Ctrl+F: the side panel on its search tab (shown, and widened if narrow); remembers how it was."""
        if self.side_tabs.currentWidget() is not self.search_panel or self.dock.isHidden():
            if self._search_restore is None:
                self._search_restore = (not self.dock.isHidden(), self.side_tabs.currentIndex())
        self.side_tabs.setCurrentWidget(self.search_panel)
        self.dock.show()
        if self.dock.width() < self.SEARCH_WIDTH:
            self.resizeDocks([self.dock], [self.SEARCH_WIDTH], Qt.Orientation.Horizontal)

    def _hide_search_panel(self) -> None:
        """Closing the search puts the side panel back: its earlier tab, hidden again if Ctrl+F had opened it."""
        visible, tab = self._search_restore or (not self.dock.isHidden(), 0)
        self._search_restore = None
        if self.side_tabs.currentWidget() is self.search_panel:
            self.side_tabs.setCurrentIndex(tab)
        self.dock.setVisible(visible)

    # ---------------- State updates ----------------
    def _update_ui(self):
        v = self.view
        has = v is not None
        for a in self.doc_actions:
            a.setEnabled(has)
        self.a_remove_watermark.setEnabled(has and v.document().has_watermark())
        many = self.tabs.count() > 1 or self._home
        self.a_next_tab.setEnabled(many)
        self.a_prev_tab.setEnabled(many)
        self.page_edit.setEnabled(has)
        self.zoom_combo.setEnabled(has)
        doc = self.doc
        mod = has and doc.modified
        self.setWindowTitle(f"{doc.name}{' *' if mod else ''} - {APP_NAME}" if has else APP_NAME)
        self.a_save.setEnabled(mod)
        self.a_undo.setEnabled(has and doc.history.can_undo)
        self.a_redo.setEnabled(has and doc.history.can_redo)
        self.a_delete.setEnabled(has and doc.page_count > 1)
        self._on_page_changed(v.page() if v else 0)
        self._on_zoom_changed(v.zoom() if v else 1.0)
        self.a_fit_width.setChecked(has and v.fit_mode() == FIT_WIDTH)
        self.a_fit_page.setChecked(has and v.fit_mode() == FIT_PAGE)

    def _on_page_changed(self, index: int):
        n = self.view.page_count() if self.view else 0
        if n:
            self.page_edit.setText(str(index + 1))
            self.page_total.setText(f" / {n} ")
            self.status_page.setText(tr("status.page", page=index + 1, total=n))
            self.thumbs.set_current(index)
        else:
            self.page_edit.clear()
            self.page_total.setText(" / 0 ")
            self.status_page.clear()
        self.a_prev.setEnabled(n > 0 and index > 0)
        self.a_first.setEnabled(n > 0 and index > 0)
        self.a_next.setEnabled(index + 1 < n)
        self.a_last.setEnabled(index + 1 < n)

    def _on_zoom_changed(self, zoom: float):
        text = f"{round(zoom * 100)}%"
        self.zoom_combo.setEditText(text)
        self.status_zoom.setText(tr("status.zoom", zoom=text) if self.doc else "")

    def _on_fit_changed(self, mode: str):
        self.a_fit_width.setChecked(mode == FIT_WIDTH)
        self.a_fit_page.setChecked(mode == FIT_PAGE)
        if mode != FIT_NONE:
            self.settings.set_fit_mode(mode)

    def _set_view_mode(self, mode: str):
        if self.view:
            self.view.set_view_mode(mode)
        self.settings.set_view_mode(mode)
        self._on_view_mode_changed()

    def _toggle_cover(self, on: bool):
        if self.view:
            self.view.set_view_mode(self.view.view_mode(), on)
        self.settings.set_cover(on)

    def _on_view_mode_changed(self):
        v = self.view
        mode = v.view_mode() if v else self.settings.view_mode()
        if mode in self.mode_actions:
            self.mode_actions[mode].setChecked(True)
        self.a_cover.setChecked(v.cover() if v else self.settings.cover())
        self.a_cover.setEnabled(mode == MODE_TWO)

    def _on_page_edit(self):
        if not self.view:
            return
        if self.page_edit.text():
            self.view.go_to(int(self.page_edit.text()) - 1)
        self._on_page_changed(self.view.page())
        self.view.setFocus()

    def _on_zoom_text(self, text: str):
        if not self.view:
            return
        try:
            value = float(text.strip().rstrip("%").strip())
        except ValueError:
            self._on_zoom_changed(self.view.zoom())
            return
        self.view.set_zoom(value / 100)
        self.view.setFocus()

    def _focus_page_edit(self):
        self.page_edit.setFocus()
        self.page_edit.selectAll()

    def start_slideshow(self):
        """View > Slideshow (F5): the current tab full screen from the current page; back to the last page shown."""
        view = self.view
        if view is None or self._slideshow is not None:
            return None
        from ui.slideshow import Slideshow
        show = Slideshow(view.document(), view.page())
        show.finished.connect(lambda page, v=view: self._end_slideshow(v, page))
        self._slideshow = show
        show.start(self.screen())
        return show

    @staticmethod
    def _menu_actions(menu) -> list:
        found = []
        for a in menu.actions():
            if a.menu():
                found += MainWindow._menu_actions(a.menu())
            elif not a.isSeparator():
                found.append(a)
        return found

    def _end_slideshow(self, view, page: int) -> None:
        self._slideshow = None
        if view in self.views():
            view.go_to(page)
        self.activateWindow()

    def choose_language(self, lang: str) -> None:
        """Save the language. The UI changes after a restart (the notice is shown in the chosen language)."""
        self.settings.set_language(lang)
        self.notify(tr("msg.restart_language", lang=lang))

    def notify(self, text: str) -> None:
        """Information dialog. Replaced in tests."""
        QMessageBox.information(self, APP_NAME, text)

    def about_box(self) -> QMessageBox:
        """The About box with the Yolong character (resources/brand) as its picture."""
        box = QMessageBox(self)
        box.setWindowTitle(tr("about.title", app=APP_NAME))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(f"<b>{APP_NAME}</b> {APP_VERSION}<br>{tr('about.body')}"
                    f"<br><br><a href=\"{APP_URL}\">{APP_URL}</a>")
        # the link opens in the browser only when the user clicks it (the program itself never goes online)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        pix = QPixmap(str(BRAND_IMAGE))
        if not pix.isNull():
            ratio = self.devicePixelRatioF()
            pix = pix.scaled(round(128 * ratio), round(128 * ratio), Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
            pix.setDevicePixelRatio(ratio)
            box.setIconPixmap(pix)
        return box

    def _about(self):
        self.about_box().exec()

    # ---------------- Events ----------------
    @staticmethod
    def _dropped_files(event) -> list[str]:
        md = event.mimeData()
        if not md.hasUrls():
            return []
        return [u.toLocalFile() for u in md.urls() if u.isLocalFile()]

    def dragEnterEvent(self, event):
        if self._dropped_files(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = self._dropped_files(event)
        if paths:
            event.acceptProposedAction()
            self.open_paths(paths)

    def closeEvent(self, event):
        for v in self.views():
            if not self._maybe_save(v):
                event.ignore()
                return
        for v in self.views():
            self._remember_position(v)
        self.set_full_screen(False)      # save the normal geometry, not the full screen one
        self.settings.set_geometry(self.saveGeometry())
        self.search_panel.shutdown()
        self.worker.stop()
        for v in self.views():
            if v.document():
                v.document().close()
        super().closeEvent(event)
