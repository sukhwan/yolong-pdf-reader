"""Tab (multiple documents) integration tests. Offscreen Qt, settings in a temp INI file (registry untouched)."""
import gc
import os
import re
import tempfile
import time
import unittest
import weakref

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from app.main_window import APP_NAME, MainWindow
from app.settings import Settings
from core.layout import MODE_CONTINUOUS, MODE_SINGLE
from ui.page_view import INACTIVE_BUDGET

app = QApplication.instance() or QApplication([])


def pump(seconds=0.0):
    end = time.monotonic() + seconds
    while True:
        app.processEvents()
        if time.monotonic() >= end:
            break
        time.sleep(0.005)


def flush_deletes():
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
    gc.collect()


class TabsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.pdfs = []
        for name, n in (("a.pdf", 30), ("b.pdf", 50), ("c.pdf", 70)):
            path = os.path.join(cls.tmp.name, name)
            d = pymupdf.open()
            for i in range(n):
                d.new_page(width=595, height=842).insert_text((72, 72), f"{name} {i + 1}")
            if name == "a.pdf":
                d.set_toc([[1, "Intro", 1], [1, "End", 30]])
            d.save(path)
            d.close()
            cls.pdfs.append(path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.ini = os.path.join(self.tmp.name, "settings.ini")
        if os.path.exists(self.ini):
            os.remove(self.ini)
        self.settings = Settings(self.ini)
        self.win = MainWindow(self.settings)
        self.win.resize(1000, 800)
        self.win.show()
        pump(0.05)

    def tearDown(self):
        self.win.close()
        flush_deletes()

    def wait_render(self, view, page):
        deadline = time.monotonic() + 5
        while view._cache.get((page, view._zoom_key())) is None and time.monotonic() < deadline:
            pump(0.02)

    def test_start_page_lists_recent_files(self):
        """With no document open, the window lists the recent files (click opens one) above the hint."""
        w = self.win
        page = w.empty
        self.assertIs(w.stack.currentWidget(), page)
        self.assertFalse(page.column.isVisible())             # nothing opened yet: only the hint
        self.assertTrue(page.hint.isVisible())
        for p in self.pdfs:
            w.open_path(p)
        missing = os.path.join(self.tmp.name, "gone.pdf")
        self.settings.add_recent(missing)
        while w.tabs.count():
            w.close_tab(0)
        pump(0.02)
        self.assertIs(w.stack.currentWidget(), page)
        self.assertEqual([b.toolTip() for b in page.buttons], [missing] + self.pdfs[::-1])
        self.assertFalse(page.buttons[0].isEnabled())         # a file that no longer exists is grayed out
        self.assertEqual(page.buttons[1].name, "c.pdf")
        self.assertEqual(page.buttons[1].folder, os.path.dirname(self.pdfs[2]))
        page.buttons[2].click()                               # b.pdf
        self.assertEqual(os.path.basename(w.view.document().path), "b.pdf")
        w.close_tab(0)
        self.assertTrue(page.clear_button.isVisible())
        page.clear_button.click()                             # Clear List on the start page
        self.assertEqual(self.settings.recent_files(), [])
        self.assertEqual(page.buttons, [])
        self.assertFalse(page.column.isVisible())

    def test_start_page_shows_twenty_and_scrolls(self):
        """Up to 20 files on the start page (the File menu keeps 10); a low window scrolls the list."""
        w = self.win
        for i in range(22):
            self.settings.add_recent(os.path.join(self.tmp.name, f"x{i}.pdf"))
        w.empty.refresh()
        self.assertEqual(len(w.empty.buttons), 20)
        self.assertEqual(w.empty.buttons[0].toolTip(), os.path.join(self.tmp.name, "x21.pdf"))
        w._fill_recent_menu()
        self.assertEqual(len([a for a in w.recent_menu.actions() if a.text().startswith("&")]), 10)
        w.resize(900, 500)
        pump(0.05)
        bar = w.empty.scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)                  # not all rows fit: the list scrolls
        self.assertLess(w.empty.column.geometry().bottom(), w.empty.hint.geometry().top())

    def test_start_page_pins_files(self):
        """Pinned files are listed first in the user's order: pin button, context menu, dragging; they survive
        Clear List, and opening one doesn't move it."""
        w, page = self.win, self.win.empty
        a, b, c = self.pdfs
        gone = os.path.join(self.tmp.name, "gone.pdf")
        for p in (gone, a, b, c):
            self.settings.add_recent(p)
        page.refresh()

        def listed():
            return [x.path for x in page.buttons]

        def row(path):
            return next(r for r in page.rows if r.path == path)
        self.assertEqual(listed(), [c, b, a, gone])
        row(a).pin.click()
        row(gone).pin.click()                                 # a missing file can be pinned and unpinned too
        row(b).pin.click()
        self.assertEqual(listed(), [a, gone, b, c])
        flush_deletes()                                       # the clicked buttons' old rows
        pump(0.02)
        menu = page.context_menu(row(b))
        self.assertEqual([x.isEnabled() for x in menu.actions() if not x.isSeparator()], [True, True, False])
        menu.actions()[2].trigger()                           # Move Up
        self.assertEqual(listed(), [a, b, gone, c])
        pump(0.02)
        # drag: the grip of the last pinned row to the top; then a row itself below the pinned ones
        self.drag(row(gone).grip, row(a).button)
        self.assertEqual(listed(), [gone, a, b, c])
        self.drag(row(a).button, row(c).button)
        self.assertEqual(listed(), [gone, b, a, c])
        self.assertIs(w.stack.currentWidget(), page)          # dragging didn't open the file
        self.assertEqual(Settings(self.ini).pinned_files(), [gone, b, a])
        row(a).button.click()
        w.close_tab(0)
        self.assertEqual(listed(), [gone, b, a, c])
        page.clear_button.click()
        self.assertEqual(listed(), [gone, b, a])
        self.assertFalse(page.clear_button.isVisible())
        row(b).pin.click()                                    # not in the recent list any more: added again
        self.assertEqual(listed(), [gone, a, b])
        self.assertEqual(self.settings.recent_files(), [b])

    def test_home_button(self):
        """Home shows the start page over the open documents; the tabs stay and a click on one returns."""
        from PySide6.QtTest import QTest
        w = self.win
        for p in self.pdfs[:2]:
            w.open_path(p)
        view = w.view
        w.home_button.click()
        pump(0.02)
        self.assertTrue(w.home.isVisible() and w.tabs.tabBar().isVisible())
        self.assertEqual(w.home.size(), view.size())
        self.assertEqual([b.path for b in w.home.buttons], [self.pdfs[1], self.pdfs[0]])
        self.assertIsNone(w.view)
        self.assertFalse(w.a_save_as.isEnabled() or w.a_close.isEnabled())
        self.assertEqual(w.windowTitle(), APP_NAME)
        bar = w.tabs.tabBar()
        QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(1).center())    # the current tab
        self.assertIs(w.view, view)
        self.assertFalse(w.home.isVisible() or w.home_button.isChecked())
        self.assertIs(w._active, view)
        w.show_home()
        w.home.buttons[1].click()                              # a.pdf is open: its tab
        self.assertEqual((w.tabs.count(), w.tabs.currentIndex()), (2, 0))
        self.assertFalse(w.home.isVisible())
        w.show_home()
        w.home.buttons[0].click()                              # the recent order is unchanged: b.pdf
        self.assertIs(w.view, view)
        w.show_home()
        w._cycle_tab(1)                                        # Ctrl+Tab
        self.assertIs(w.view, view)
        w.show_home()
        w.open_path(self.pdfs[2])                              # a new tab leaves Home
        self.assertEqual(w.view.document().path, self.pdfs[2])
        w.show_home()
        QTest.keyClick(w, Qt.Key.Key_Escape)
        self.assertIsNotNone(w.view)
        w.show_home()
        w.close_tab(2)                                         # closing the current tab stays on Home
        self.assertTrue(w.home.isVisible() and w._home)
        self.assertIsNone(w._active)
        w.close_tab(0)
        w.close_tab(0)
        self.assertFalse(w._home)
        self.assertIs(w.stack.currentWidget(), w.empty)
        w.open_path(self.pdfs[0])
        self.assertIsNotNone(w.view)

    def drag(self, source, target):
        from PySide6.QtTest import QTest
        start = source.rect().center()
        first, last = source.mapToGlobal(start), target.mapToGlobal(target.rect().center())
        QTest.mousePress(source, Qt.MouseButton.LeftButton, pos=start)
        for pos in ((first + last) / 2, last):                # global: the row moves under the mouse
            move = QMouseEvent(QEvent.Type.MouseMove, QPointF(source.mapFromGlobal(pos)), QPointF(pos),
                               Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            QCoreApplication.sendEvent(source, move)
        QTest.mouseRelease(source, Qt.MouseButton.LeftButton, pos=start)
        pump(0.02)

    def test_settings_use_ini_not_registry(self):
        self.win._set_view_mode(MODE_SINGLE)
        self.settings._s.sync()
        self.assertEqual(os.path.normcase(os.path.abspath(self.settings._s.fileName())),
                         os.path.normcase(self.ini))
        with open(self.ini, encoding="utf-8") as f:
            self.assertIn("single", f.read())

    def test_remember_page_is_off_by_default(self):
        w = self.win
        self.assertFalse(w.a_remember_page.isChecked())
        w.open_path(self.pdfs[1])
        w.view.go_to(20)
        w.close_document()
        self.assertIsNone(self.settings.position(self.pdfs[1]))   # nothing stored while off
        w.open_path(self.pdfs[1])
        self.assertEqual(w.view.page(), 0)

    def test_reopen_restores_last_page_and_zoom(self):
        w = self.win
        w.a_remember_page.trigger()                          # View > Remember Last Page
        self.assertTrue(self.settings.remember_page())
        w.open_path(self.pdfs[1])
        w.view.go_to(20)
        w.close_document()
        w.open_path(self.pdfs[1])
        self.assertEqual(w.view.page(), 20)
        self.assertNotEqual(w.view.fit_mode(), "none")       # fit mode kept, no zoom stored
        w.view.set_zoom(1.75)
        w.view.go_to(33)
        w.close()                                            # closing the window remembers too
        self.assertEqual(self.settings.position(self.pdfs[1]), (33, 1.75))
        self.win = MainWindow(self.settings)
        self.win.resize(1000, 800)
        self.win.open_path(self.pdfs[1])                     # opened before show, like a command-line file
        self.win.show()
        pump(0.05)
        self.assertEqual(self.win.view.page(), 33)
        self.assertAlmostEqual(self.win.view.zoom(), 1.75)
        self.win.close_document()
        self.win.open_path(self.pdfs[0])                     # unknown file starts at the top
        self.assertEqual(self.win.view.page(), 0)

    def test_full_screen_reading_mode(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QToolBar
        w = self.win
        w.open_path(self.pdfs[0])
        tb = w.findChild(QToolBar, "main_toolbar")
        side = self.settings.side_panel()
        w.dock.setVisible(True)
        self.assertIn(w.a_zoom_in, w.actions())             # shortcuts still work with the menu bar hidden
        w.a_fullscreen.trigger()
        pump(0.05)
        self.assertTrue(w.is_full_screen())
        self.assertTrue(w.a_fullscreen.isChecked())
        for widget in (tb, w.tabs.tabBar(), w.dock):
            self.assertFalse(widget.isVisible())
        self.assertTrue(w.view.isVisible())
        self.assertTrue(self.settings.side_panel())          # hiding the panel for full screen is not saved
        QTest.keyClick(w.view, Qt.Key.Key_Escape)            # Esc from the page returns
        pump(0.05)
        self.assertFalse(w.is_full_screen())
        self.assertFalse(w.a_fullscreen.isChecked())
        for widget in (tb, w.dock):
            self.assertTrue(widget.isVisible())
        self.assertTrue(w.tabs.tabBar().isVisible())        # shown again, even with one tab
        self.assertFalse(w.statusBar().isVisible())         # off by default
        w.set_full_screen(True)
        w.close()                                            # closing leaves full screen first
        self.assertFalse(w.is_full_screen())
        self.settings.set_side_panel(side)

    def test_compact_chrome(self):
        """Hidden menu bar (☰ button, Alt shows it), status bar off with messages as a notice, tab bar for every document."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QToolBar
        from core.i18n import tr
        w = self.win
        mb = w.menuBar()
        self.assertFalse(mb.isVisible())
        self.assertEqual([a.menu() for a in w.main_menu.actions()], [a.menu() for a in mb.actions()])
        self.assertTrue(w.menu_button.isVisible())
        self.assertEqual(w.menu_button.text(), tr("act.menu"))
        self.assertEqual(w.menu_button.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        tb_actions = w.findChild(QToolBar, "main_toolbar").actions()
        self.assertTrue(tb_actions[1].isSeparator())         # ☰ Menu | open ...
        self.assertIs(tb_actions[2], w.a_open)
        w.open_path(self.pdfs[0])
        self.assertTrue(w.tabs.tabBar().isVisible())         # the file name tab even for one document
        w.open_path(self.pdfs[1])
        self.assertTrue(w.tabs.tabBar().isVisible())
        w.close_document()
        self.assertTrue(w.tabs.tabBar().isVisible())
        # Alt alone shows the menu bar with its first menu open; closing the menu hides the bar again
        QTest.keyClick(w.view, Qt.Key.Key_Alt)
        pump(0.05)
        self.assertTrue(mb.isVisible())
        first = mb.actions()[0].menu()
        self.assertTrue(first.isVisible())
        first.hide()
        pump(0.05)
        self.assertFalse(mb.isVisible())
        # Alt + access key opens that menu
        view_menu = mb.actions()[4]
        key = re.search(r"&(\w)", view_menu.text()).group(1).upper()
        QTest.keyClick(w.view, getattr(Qt.Key, f"Key_{key}"), Qt.KeyboardModifier.AltModifier)
        pump(0.05)
        self.assertTrue(view_menu.menu().isVisible())
        view_menu.menu().hide()
        pump(0.05)
        self.assertFalse(mb.isVisible())
        # status bar off: messages show as a notice; turning it on is saved
        self.assertFalse(w.statusBar().isVisible())
        w.statusBar().showMessage("hello", 3000)
        self.assertTrue(w.toast.isVisible())
        self.assertEqual(w.toast.text(), "hello")
        w.statusBar().clearMessage()
        self.assertFalse(w.toast.isVisible())
        w.a_statusbar.trigger()
        self.assertTrue(w.statusBar().isVisible())
        self.assertTrue(self.settings.status_bar())
        w.statusBar().showMessage("hello", 3000)
        self.assertFalse(w.toast.isVisible())
        w.set_status_bar(False)

    def test_menu_bar_option(self):
        """View > Menu Bar keeps the menu bar shown and hides the ☰ button; saved; full screen still hides it."""
        w = self.win
        mb = w.menuBar()
        w.a_menubar.trigger()
        pump(0.05)                                            # the toolbar hides the ☰ widget on its next layout
        self.assertTrue(self.settings.menu_bar())
        self.assertTrue(mb.isVisible())
        self.assertFalse(w.menu_button.isVisible())
        first = mb.actions()[0].menu()
        w._show_menu_bar(mb.actions()[0])
        pump(0.05)
        first.hide()
        pump(0.05)
        self.assertTrue(mb.isVisible())                       # closing a menu keeps a shown menu bar
        w.set_full_screen(True)
        self.assertFalse(mb.isVisible())
        w.set_full_screen(False)
        self.assertTrue(mb.isVisible())
        w.close()
        self.win = MainWindow(self.settings)                  # the choice is remembered
        self.win.show()
        pump(0.05)
        self.assertTrue(self.win.menuBar().isVisible())
        self.assertTrue(self.win.a_menubar.isChecked())
        self.win.set_menu_bar(False)
        pump(0.05)
        self.assertFalse(self.win.menuBar().isVisible())
        self.assertTrue(self.win.menu_button.isVisible())
        self.assertFalse(self.settings.menu_bar())

    def test_recent_files_button(self):
        from PySide6.QtWidgets import QToolBar
        w = self.win
        tb = w.findChild(QToolBar, "main_toolbar")
        self.assertIs(w.recent_button.menu(), w.recent_menu)
        self.assertTrue(w.recent_button.isVisible())
        self.assertIs(tb.actions()[tb.actions().index(w.a_open) + 1].defaultWidget(), w.recent_button)
        w.open_path(self.pdfs[2])
        w.recent_menu.aboutToShow.emit()                     # the same menu fills itself when shown
        self.assertIn(os.path.abspath(self.pdfs[2]), [a.text().split(None, 1)[-1] for a in w.recent_menu.actions() if a.text()])

    def test_night_mode(self):
        w = self.win
        w.open_path(self.pdfs[0])
        self.wait_render(w.view, w.view.page())

        def center():
            img = w.view.viewport().grab().toImage()
            return img.pixelColor(img.width() // 2, img.height() // 2).lightness()

        self.assertGreater(center(), 240)                    # white paper
        w.a_night.trigger()
        self.assertTrue(self.settings.night())
        self.assertTrue(w.view.night())
        self.assertLess(center(), 50)                        # dark paper
        w.open_path(self.pdfs[1])                            # new tabs follow
        self.assertTrue(w.view.night())
        w.set_night(False)
        self.assertFalse(any(v.night() for v in w.views()))
        self.assertFalse(self.settings.night())

    def test_thumbnail_size(self):
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QImage, QWheelEvent
        from ui.thumbnail_panel import THUMB_H, THUMB_SIZES
        w = self.win
        w.dock.setVisible(True)
        w.side_tabs.setCurrentWidget(w.thumbs)
        w.open_path(self.pdfs[0])
        t = w.thumbs
        self.assertEqual(t.thumb_size(), THUMB_H)
        before = w.dock.width()

        def wheel(dy):
            ev = QWheelEvent(QPointF(20, 20), QPointF(20, 20), QPoint(0, 0), QPoint(0, dy),
                             Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier,
                             Qt.ScrollPhase.NoScrollPhase, False)
            t.wheelEvent(ev)

        wheel(60)                                            # half a notch (high-resolution wheel): no step yet
        self.assertEqual(t.thumb_size(), THUMB_H)
        wheel(60)                                            # Ctrl+wheel up, a whole notch: one size bigger
        self.assertEqual(t.thumb_size(), 200)
        self.assertEqual(t.iconSize().height(), 200)
        pump(0.3)                                            # once the wheel stops
        self.assertGreater(w.dock.width(), before)           # the panel widens to fit
        deadline = time.monotonic() + 5                      # visible thumbnails are rendered again, bigger
        while time.monotonic() < deadline:
            pump(0.02)
            pm = t.item(0).icon().pixmap(t.iconSize())
            if pm.height() / pm.devicePixelRatio() > 160:
                break
        self.assertGreater(pm.height() / pm.devicePixelRatio(), 160)
        wheel(120)                                           # the image is scaled at once, before its render
        pm = t.item(0).icon().pixmap(t.item(0).icon().availableSizes()[0])
        self.assertGreater(pm.height() / pm.devicePixelRatio(), 230)
        img = QImage(10, 10, QImage.Format.Format_RGB888)
        t._on_rendered(w.worker.gen(), "thumb", 0, 200, img)   # a render of the previous size: ignored
        self.assertNotIn(0, t._loaded)
        for _ in range(10):
            wheel(-120)
        self.assertEqual(t.thumb_size(), THUMB_SIZES[0])     # stops at the smallest
        t.set_thumb_size(THUMB_H)
        w.close()
        self.win = MainWindow(self.settings)                 # not remembered: the default at every start
        self.assertEqual(self.win.thumbs.thumb_size(), THUMB_H)

    def test_open_many_and_reopen_switches(self):
        w = self.win
        self.assertEqual(w.open_paths(self.pdfs), 3)
        self.assertEqual(w.tabs.count(), 3)
        self.assertEqual([w.tabs.tabText(i) for i in range(3)], ["a.pdf", "b.pdf", "c.pdf"])
        self.assertEqual(w.tabs.tabToolTip(0), os.path.abspath(self.pdfs[0]))
        self.assertEqual(w.tabs.currentIndex(), 2)
        self.assertTrue(w.open_path(self.pdfs[0].upper()))  # same file even if only the case differs
        self.assertEqual(w.tabs.count(), 3)
        self.assertEqual(w.tabs.currentIndex(), 0)
        self.assertEqual(w.windowTitle(), f"a.pdf - {APP_NAME}")

    def test_state_per_tab_and_panels_follow(self):
        w = self.win
        w.open_paths(self.pdfs[:2])
        a, b = w.views()
        w.tabs.setCurrentIndex(0)
        a.go_to(10)
        a.set_zoom(2.0)
        w.tabs.setCurrentIndex(1)
        w._set_view_mode(MODE_SINGLE)
        b.go_to(5)
        self.assertEqual(w.thumbs.count(), 50)
        self.assertEqual(w.windowTitle(), f"b.pdf - {APP_NAME}")
        self.assertEqual(w.page_edit.text(), "6")
        w.tabs.setCurrentIndex(0)
        pump(0.05)
        self.assertEqual((a.page(), round(a.zoom(), 3), a.view_mode()), (10, 2.0, MODE_CONTINUOUS))
        self.assertEqual(w.thumbs.count(), 30)
        self.assertEqual(w.outline.topLevelItemCount(), 2)
        self.assertEqual(w.page_edit.text(), "11")
        self.assertEqual(w.zoom_combo.currentText(), "200%")
        self.assertTrue(w.mode_actions[MODE_CONTINUOUS].isChecked())
        w.tabs.setCurrentIndex(1)
        self.assertEqual((b.page(), b.view_mode()), (5, MODE_SINGLE))
        self.assertTrue(w.mode_actions[MODE_SINGLE].isChecked())
        # signals from an inactive tab do not change the toolbar
        a.go_to(20)
        self.assertEqual(w.page_edit.text(), "6")

    def test_inactive_tab_stops_and_shrinks_cache(self):
        w = self.win
        w.open_path(self.pdfs[0])
        a = w.view
        a.set_zoom(1.5)
        for p in range(5):
            a.go_to(p)
            self.wait_render(a, p)
        self.assertGreater(a.cache_bytes(), INACTIVE_BUDGET)
        w.open_path(self.pdfs[1])
        b = w.view
        self.assertFalse(a.is_active())
        self.assertTrue(b.is_active())
        self.assertLessEqual(a.cache_bytes(), INACTIVE_BUDGET)
        self.assertGreater(a.cache_bytes(), 0)   # recently viewed pages remain, shown instantly on switch
        self.assertEqual(b._gen, w.worker.gen())
        self.wait_render(b, 0)
        self.assertIsNotNone(b._cache.get((0, b._zoom_key())))

    def test_shortcut_actions_cycle_and_close(self):
        w = self.win
        w.open_paths(self.pdfs)
        w.a_next_tab.trigger()
        self.assertEqual(w.tabs.currentIndex(), 0)
        w.a_prev_tab.trigger()
        self.assertEqual(w.tabs.currentIndex(), 2)
        w.a_close.trigger()
        self.assertEqual(w.tabs.count(), 2)
        self.assertEqual(w.thumbs.count(), w.view.page_count())
        w.close_tab(0)   # close an earlier tab that is not current
        self.assertEqual(w.tabs.count(), 1)
        self.assertTrue(w.view.is_active())
        self.assertFalse(w.a_next_tab.isEnabled())
        w.a_close.trigger()
        self.assertEqual(w.tabs.count(), 0)
        self.assertEqual(w.stack.currentIndex(), 0)   # the hint screen
        self.assertEqual(w.windowTitle(), APP_NAME)
        self.assertEqual(w.thumbs.count(), 0)
        self.assertFalse(w.a_close.isEnabled())

    def test_repeated_open_close_does_not_leak(self):
        w = self.win
        refs = []
        for _ in range(15):
            w.open_paths(self.pdfs)
            pump(0.02)
            refs.extend(weakref.ref(v) for v in w.views())
            while w.tabs.count():
                w.close_document()
            flush_deletes()
        self.assertEqual(w.tabs.count(), 0)
        self.assertEqual(sum(r() is not None for r in refs), 0)


class HandoverTest(unittest.TestCase):
    def test_reply_before_opening(self):
        """Opening may wait for a password; the process that sent the file must get its answer first."""
        with tempfile.TemporaryDirectory() as tmp:
            win = MainWindow(Settings(os.path.join(tmp, "s.ini")))
            opened = []
            win.open_paths = opened.append
            self.assertEqual(win.handover({"cmd": "open", "paths": ["a.pdf"]}), {"ok": True})
            self.assertEqual(opened, [])
            pump(0.05)
            self.assertEqual(opened, [["a.pdf"]])
            win.close()


if __name__ == "__main__":
    unittest.main()
