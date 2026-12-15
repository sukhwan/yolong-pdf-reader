"""ChromeMixin for MainWindow: as much screen as possible for the pages.

- The menu bar is hidden by default (View > Menu Bar shows it and hides the ☰ button); a ☰ button at the start
  of the toolbar holds every menu. Alt alone or Alt+access key
  shows the menu bar until its menu closes (like Windows Explorer), so keyboard use stays as before.
- The status bar is off by default (View > Status Bar); while it is hidden its messages appear as a small
  notice at the bottom left of the page area.
- Home: a button at the right end of the tab bar shows the start page while documents are open.
- Full screen reading mode (View > Full Screen, F11): only the pages stay.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel, QMenu, QStackedWidget, QToolBar, QToolButton

from app.icons import home_icon, menu_icon
from core.i18n import tr
from ui.start_page import StartPage

TOAST_STYLE = ("background: rgba(40, 40, 40, 215); color: white; border-radius: 4px; padding: 4px 10px;")


HOME_STYLE = """
QToolButton { border: none; border-radius: 4px; padding: 2px 10px; margin: 1px 4px; color: #222222; }
QToolButton:hover { background: #e2e2e2; }
QToolButton:checked { background: #dcdcdc; font-weight: bold; }
"""


class _Cover(QObject):
    """Keeps a widget as large as its parent, which is no layout's business here (the tab widget's page area)."""

    def __init__(self, widget):
        super().__init__(widget)
        self.widget = widget
        widget.parentWidget().installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Resize:
            self.widget.resize(event.size())
        return False


class ChromeMixin:
    # --- Home: the start page while documents are open ---
    def _make_start_page(self, parent) -> StartPage:
        page = StartPage(self.settings, parent)
        page.openRequested.connect(self.open_path)
        page.clearRequested.connect(self._clear_recent)
        return page

    def _build_home(self) -> None:
        """The Home button (corner of the tab bar) and its start page, which covers the tabs' page area. The tabs
        stay as they are below it; while it is shown `view` is None, so the window acts as with no document."""
        self._home = self._closing = False
        self.home_button = QToolButton(self.tabs)
        self.home_button.setText(tr("tab.home"))
        self.home_button.setIcon(home_icon())
        self.home_button.setIconSize(QSize(16, 16))
        self.home_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.home_button.setToolTip(tr("start.recent"))
        self.home_button.setCheckable(True)
        self.home_button.setStyleSheet(HOME_STYLE)
        self.home_button.clicked.connect(lambda on: self.show_home() if on else self.show_tab())
        self.tabs.setCornerWidget(self.home_button, Qt.Corner.TopRightCorner)
        self.home = self._make_start_page(self.tabs.findChild(QStackedWidget))
        self.home.hide()
        _Cover(self.home)
        self.tabs.currentChanged.connect(self._on_current_changed)
        # a click on the tab that is already current changes nothing in the tab bar, but it leaves Home
        self.tabs.tabBarClicked.connect(lambda i: i >= 0 and self._home and self.show_tab(i))

    def show_home(self) -> None:
        """Show the start page over the open documents (Home button)."""
        if self.tabs.count() and not self._home:
            self._home = True
            self._on_tab_changed()

    def show_tab(self, index: int | None = None) -> None:
        """Show a tab (default: the current one), leaving Home."""
        if index is not None and index != self.tabs.currentIndex():
            self.tabs.setCurrentIndex(index)        # -> _on_current_changed
        elif self._home:
            self._home = False
            self._on_tab_changed()

    def _on_current_changed(self, _index: int) -> None:
        if not self._closing:       # closing a tab while Home is shown stays there
            self._home = False
        self._on_tab_changed()

    def _sync_home(self) -> None:
        """The start page and the Home button as self._home says; the current tab looks inactive meanwhile."""
        self.home_button.setChecked(self._home)
        for i in range(self.tabs.count()):
            dim = self._home and i == self.tabs.currentIndex()
            self.tabs.tabBar().setTabTextColor(i, QColor("#9a9a9a") if dim else QColor())
        if self._home:
            self.home.resize(self.home.parentWidget().size())
            self.home.show()
            self.home.raise_()
            self.home.setFocus()
        else:
            self.home.hide()

    # --- ☰ menu button and the hidden menu bar ---
    def _build_menu_button(self, tb: QToolBar) -> None:
        mb = self.menuBar()
        self.main_menu = QMenu(self)
        for a in mb.actions():
            if a.menu():
                self.main_menu.addMenu(a.menu())
                a.menu().aboutToHide.connect(lambda: QTimer.singleShot(0, self._maybe_hide_menu_bar))
        self.menu_button = QToolButton(self)
        self.menu_button.setObjectName("menu_button")
        self.menu_button.setIcon(menu_icon())
        self.menu_button.setText(tr("act.menu"))
        self.menu_button.setToolTip(tr("act.menu"))
        self.menu_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)   # "☰ Menu"
        self.menu_button.setMenu(self.main_menu)
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._menu_button_action = tb.addWidget(self.menu_button)
        self._menu_separator = tb.addSeparator()
        self._alt_alone = False
        self._show_menu_bar_always(self.settings.menu_bar())

    def set_menu_bar(self, on: bool) -> None:
        """View > Menu Bar: keep the menu bar visible (the ☰ button is hidden then) or hide it (default)."""
        on = bool(on)
        self.settings.set_menu_bar(on)
        self._show_menu_bar_always(on)

    def _show_menu_bar_always(self, on: bool) -> None:
        self.a_menubar.setChecked(on)
        self._menu_button_action.setVisible(not on)
        self._menu_separator.setVisible(not on)
        self.menuBar().setVisible(on and not self.is_full_screen())

    def _menu_bar_pinned(self) -> bool:
        return self.a_menubar.isChecked() and not self.is_full_screen()

    def _show_menu_bar(self, action=None) -> None:
        mb = self.menuBar()
        mb.show()
        mb.setActiveAction(action or mb.actions()[0])

    def _maybe_hide_menu_bar(self) -> None:
        mb = self.menuBar()
        if self._menu_bar_pinned():
            return
        if mb.isVisible() and not any(a.menu() and a.menu().isVisible() for a in mb.actions()):
            mb.hide()

    def _menu_for_key(self, key: int):
        """The top-level menu whose access key (&X in its text) is key, or None."""
        if not Qt.Key.Key_A <= key <= Qt.Key.Key_Z and not Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            return None
        ch = chr(key).lower()
        for a in self.menuBar().actions():
            m = re.search(r"&(\w)", a.text())
            if m and m.group(1).lower() == ch:
                return a
        return None

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape and self.a_capture.isChecked():
            self.end_capture()
            event.accept()
            return
        if key == Qt.Key.Key_Escape and self.a_stamp.isChecked():      # no toolbar button shows that tool
            self.set_select_tool()
            event.accept()
            return
        if key == Qt.Key.Key_Escape and self.is_full_screen():
            self.set_full_screen(False)
            event.accept()
            return
        if key == Qt.Key.Key_Escape and self._home:
            self.show_tab()
            event.accept()
            return
        self._alt_alone = key == Qt.Key.Key_Alt
        if (event.modifiers() == Qt.KeyboardModifier.AltModifier and not self.menuBar().isVisible()
                and (action := self._menu_for_key(key)) is not None):
            self._show_menu_bar(action)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Alt and self._alt_alone and not self.menuBar().isVisible():
            self._alt_alone = False
            self._show_menu_bar()
            event.accept()
            return
        self._alt_alone = False
        super().keyReleaseEvent(event)

    # --- Status bar (off by default) and its messages as a notice ---
    def _build_status_toast(self) -> None:
        self.toast = QLabel(self.stack)
        self.toast.setStyleSheet(TOAST_STYLE)
        self.toast.hide()
        self.statusBar().messageChanged.connect(self._on_status_message)
        self.statusBar().setVisible(self.settings.status_bar())

    def set_status_bar(self, on: bool) -> None:
        on = bool(on)
        self.a_statusbar.setChecked(on)
        self.settings.set_status_bar(on)
        if not self.is_full_screen():
            self.statusBar().setVisible(on)
        self._on_status_message(self.statusBar().currentMessage())

    def _on_status_message(self, text: str) -> None:
        if not text or self.statusBar().isVisible():
            self.toast.hide()
            return
        self.toast.setText(text)
        self.toast.adjustSize()
        self.toast.setMaximumWidth(max(100, self.stack.width() - 24))
        self.toast.move(12, self.stack.height() - self.toast.height() - 12)
        self.toast.show()
        self.toast.raise_()

    # --- Full screen reading mode ---
    def is_full_screen(self) -> bool:
        return self._full_state is not None

    def set_full_screen(self, on: bool) -> None:
        """View > Full Screen (F11): reading mode. Only the pages stay (toolbar, tab bar, side panel and status
        bar hidden); scrolling, zoom and every shortcut work as usual. F11 or Esc returns."""
        on = bool(on)
        self.a_fullscreen.setChecked(on)
        if on == self.is_full_screen():
            return
        tb = self.findChild(QToolBar, "main_toolbar")
        if on:
            self._full_state = (self.isMaximized(), self.dock.isVisible())
            for w in (self.menuBar(), tb, self.statusBar(), self.tabs.tabBar(), self.home_button,
                      self.dock):
                w.hide()
            self.showFullScreen()
        else:
            maximized, side = self._full_state
            self._full_state = None
            tb.show()
            self.menuBar().setVisible(self.a_menubar.isChecked())
            self.statusBar().setVisible(self.settings.status_bar())
            self.tabs.tabBar().show()
            self.home_button.show()
            self.dock.setVisible(side)
            self.showMaximized() if maximized else self.showNormal()
        if self.view:
            self.view.setFocus()
