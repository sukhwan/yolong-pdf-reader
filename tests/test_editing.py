"""Page editing integration tests (session 5). Offscreen Qt, settings in a temp INI, dialogs replaced."""
import os
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QPoint

from app.main_window import APP_NAME, MainWindow, page_ranges
from app.settings import Settings
from tests.test_tabs import flush_deletes, pump


def make_pdf(path, n, landscape_first=False):
    d = pymupdf.open()
    for i in range(n):
        w, h = (842, 595) if landscape_first and i == 0 else (595, 842)
        d.new_page(width=w, height=h).insert_text((72, 72), f"page {i + 1} marker")
    d.set_toc([[1, "First", 1], [1, "Last", n]])
    d.save(path)
    d.close()


class EditingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "doc.pdf")
        make_pdf(self.path, 6)
        self.settings = Settings(os.path.join(self.tmp.name, "settings.ini"))
        self.win = MainWindow(self.settings)
        self.asked = []
        self.answer = "discard"
        self.win.confirm_save = lambda v: self.asked.append(v.document().name) or self.answer
        self.win.ask_save_path = lambda v: None
        self.deletes = []
        self.delete_answer = True
        self.win.confirm_delete = lambda pages: self.deletes.append(pages) or self.delete_answer
        self.win.resize(1000, 800)
        self.win.show()
        pump(0.05)
        self.assertTrue(self.win.open_path(self.path))
        self.view = self.win.view
        self.doc = self.view.document()

    def tearDown(self):
        self.answer = "discard"
        self.win.close()
        flush_deletes()
        self.tmp.cleanup()

    def texts(self):
        return [self.doc.page_text(i).split(" marker")[0].strip()
                for i in range(self.doc.page_count)]

    def assert_consistent(self, n):
        w = self.win
        self.assertEqual(self.doc.page_count, n)
        self.assertEqual(self.view.page_count(), n)
        self.assertEqual(w.thumbs.count(), n)
        self.assertEqual(w.page_total.text(), f" / {n} ")
        self.assertEqual(self.view._sizes, self.doc.page_sizes())
        self.assertEqual(self.view._gen, w.worker.gen())

    def wait_render(self, page):
        v = self.view
        deadline = time.monotonic() + 5
        while v._cache.get((page, v._zoom_key())) is None and time.monotonic() < deadline:
            pump(0.02)
        return v._cache.get((page, v._zoom_key()))

    def test_rotate_renders_rotated_and_undo(self):
        w = self.win
        img = self.wait_render(0)
        self.assertLess(img.width(), img.height())
        self.assertTrue(w.rotate_pages(90, [0]))
        self.assertEqual(w.tabs.tabText(0), "doc.pdf *")
        self.assertEqual(w.windowTitle(), f"doc.pdf * - {APP_NAME}")
        self.assertTrue(w.a_save.isEnabled() and w.a_undo.isEnabled())
        self.assert_consistent(6)
        img = self.wait_render(0)       # the worker draws the edits, not the file on disk
        self.assertGreater(img.width(), img.height())
        w.a_undo.trigger()
        self.assertEqual(w.tabs.tabText(0), "doc.pdf")
        self.assertFalse(w.a_save.isEnabled())
        self.assertTrue(w.a_redo.isEnabled())
        img = self.wait_render(0)
        self.assertLess(img.width(), img.height())

    def test_delete_move_undo_redo_keep_counts(self):
        w = self.win
        self.assertTrue(w.delete_pages([1, 2]))
        self.assert_consistent(4)
        self.assertEqual(self.texts(), ["page 1", "page 4", "page 5", "page 6"])
        self.assertTrue(w.move_pages([3], 0))
        self.assertEqual(self.texts(), ["page 6", "page 1", "page 4", "page 5"])
        self.assertEqual(w.thumbs.selected_pages(), [0])
        self.assertEqual(self.view.page(), 0)
        self.assertEqual([w.outline.topLevelItem(i).text(0) for i in range(2)],
                         ["First", "Last"])
        w.undo()
        w.undo()
        self.assert_consistent(6)
        self.assertEqual(self.texts(), [f"page {i}" for i in range(1, 7)])
        self.assertEqual(w.thumbs.selected_pages(), [1, 2])   # restored pages are selected
        w.redo()
        self.assert_consistent(4)
        self.assertFalse(w.move_pages([1], 1))   # a no-op move is not recorded

    def test_thumbnail_selection_is_target(self):
        w = self.win
        w.side_tabs.setCurrentWidget(w.thumbs)
        w.dock.show()
        w.thumbs.select_pages([2, 4])
        self.assertEqual(w.target_pages(), [2, 4])
        w.a_rot_left.trigger()
        self.assertEqual([r.rot for r in self.doc.pages], [0, 0, 270, 0, 270, 0])
        self.assertEqual(w.thumbs.selected_pages(), [2, 4])
        w.a_move_up.trigger()                     # gather and move one step forward
        self.assertEqual([r.src for r in self.doc.pages], [0, 2, 4, 1, 3, 5])
        self.assertEqual(w.thumbs.selected_pages(), [1, 2])
        r = w.thumbs.visualItemRect(w.thumbs.item(0))
        self.assertEqual(w.thumbs.drop_position(r.topLeft() + QPoint(5, 2)), 0)
        self.assertEqual(w.thumbs.drop_position(r.bottomLeft() + QPoint(5, -2)), 1)
        w.thumbs.movePages.emit([1, 2], 6)        # same path as drag and drop
        pump(0.01)
        self.assertEqual([r.src for r in self.doc.pages], [0, 1, 3, 5, 2, 4])
        w.thumbs.select_pages(list(range(6)))
        w.a_delete.trigger()                      # cannot delete them all
        self.assertEqual(self.doc.page_count, 6)

    def test_ctrl_click_toggles_thumbnail(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        w = self.win
        w.side_tabs.setCurrentWidget(w.thumbs)
        w.dock.show()
        pump(0.05)

        def click(page, mods=Qt.KeyboardModifier.NoModifier):
            w.thumbs.scrollToItem(w.thumbs.item(page))
            pos = w.thumbs.visualItemRect(w.thumbs.item(page)).center()
            QTest.mouseClick(w.thumbs.viewport(), Qt.MouseButton.LeftButton, mods, pos)
            pump(0.01)

        ctrl = Qt.KeyboardModifier.ControlModifier
        click(0)
        click(2, ctrl)
        click(3, ctrl)
        self.assertEqual(w.thumbs.selected_pages(), [0, 2, 3])
        click(2, ctrl)                            # Ctrl+click on a selected page deselects it
        self.assertEqual(w.thumbs.selected_pages(), [0, 3])

    def test_delete_asks_first(self):
        w = self.win
        self.delete_answer = False
        self.assertFalse(w.delete_pages([1, 2]))       # "No": nothing deleted
        self.assertEqual(self.deletes, [[1, 2]])
        self.assertEqual(self.doc.page_count, 6)
        self.assertFalse(self.doc.modified)
        self.delete_answer = True
        w.a_delete.trigger()                           # Delete key / menu asks too
        self.assertEqual(self.deletes[-1], [0])
        self.assertEqual(self.doc.page_count, 5)
        n = len(self.deletes)
        self.assertFalse(w.delete_pages(list(range(5))))   # all pages: refused, no prompt
        self.assertEqual(len(self.deletes), n)
        self.assertEqual(page_ranges([0, 1, 2, 4, 6, 7]), "1-3, 5, 7-8")
        self.assertEqual(page_ranges(range(0, 40, 2), limit=3), "1, 3, 5, …")

    def test_search_results_refresh_after_edit(self):
        w = self.win
        w.search_panel.open()
        w.search_panel.edit.setText("page 3")
        w.search_panel.start_search()
        deadline = time.monotonic() + 5
        while not self.view.search_state.done and time.monotonic() < deadline:
            pump(0.02)
        self.assertEqual([m.page for m in self.view.search_state.matches], [2])
        w.delete_pages([0])
        deadline = time.monotonic() + 5
        while not self.view.search_state.done and time.monotonic() < deadline:
            pump(0.02)
        self.assertEqual([m.page for m in self.view.search_state.matches], [1])

    def test_edit_with_search_open_keeps_the_page(self):
        w = self.win
        w.search_panel.open()
        w.search_panel.edit.setText("page 1")
        w.search_panel.start_search()

        def wait():
            deadline = time.monotonic() + 5
            while not self.view.search_state.done and time.monotonic() < deadline:
                pump(0.02)
        wait()
        self.view.go_to(2)
        page = self.view.page()
        w.rotate_pages(90, [page])
        wait()
        pump(0.05)
        self.assertEqual(self.view.page(), page)
        w.search_panel.step(1)                                 # F3 goes to the hit that was not shown
        self.assertEqual(self.view.page(), self.view.search_state.current().page)

    def test_save_overwrite_while_open_and_reopen(self):
        w = self.win
        self.wait_render(0)
        w.rotate_pages(90, [0])
        w.delete_pages([5])
        w.move_pages([4], 0)
        expect = self.texts()
        w.search_panel.open()
        w.search_panel.edit.setText("marker")
        w.search_panel.start_search()            # saving works even while the search thread has the file open
        self.assertTrue(w.save())
        self.assertEqual(w.tabs.tabText(0), "doc.pdf")
        self.assertFalse(self.doc.modified)
        self.assertFalse(w.a_undo.isEnabled())
        self.assert_consistent(5)
        self.assertIsNotNone(self.wait_render(0))
        w.close_document()
        self.assertEqual(self.asked, [])        # already saved, so no prompt
        self.assertTrue(w.open_path(self.path))
        self.doc = w.view.document()
        self.assertEqual(self.texts(), expect)
        self.assertEqual(self.doc.page_size(1), (842, 595))   # the original first page (rotated)

    def test_save_as_switches_tab_to_new_file(self):
        w = self.win
        new = os.path.join(self.tmp.name, "new.pdf")
        w.delete_pages([0])
        w.ask_save_path = lambda v: new
        w.a_save_as.trigger()
        self.assertEqual(w.tabs.tabText(0), "new.pdf")
        self.assertEqual(w.tabs.tabToolTip(0), new)
        self.assertEqual(pymupdf.open(self.path).page_count, 6)
        self.assertEqual(pymupdf.open(new).page_count, 5)
        self.assertEqual(self.settings.recent_files()[0], new)

    def test_save_as_refuses_file_open_in_other_tab(self):
        other = os.path.join(self.tmp.name, "other.pdf")
        make_pdf(other, 2)
        w = self.win
        w.open_path(other)
        w.tabs.setCurrentIndex(0)
        w.delete_pages([0])
        from PySide6.QtWidgets import QMessageBox
        orig = QMessageBox.warning
        QMessageBox.warning = staticmethod(lambda *a, **k: None)
        try:
            self.assertFalse(w.save_as(other))
        finally:
            QMessageBox.warning = orig
        self.assertEqual(pymupdf.open(other).page_count, 2)

    def test_close_prompts_and_cancel_keeps_tab(self):
        w = self.win
        w.delete_pages([0])
        self.answer = "cancel"
        self.assertFalse(w.close_document())
        self.assertEqual(w.tabs.count(), 1)
        self.assertFalse(w.close())             # closing the window is cancelled too
        self.assertEqual(self.asked, ["doc.pdf", "doc.pdf"])
        self.answer = "save"
        self.assertTrue(w.close_document())
        self.assertEqual(pymupdf.open(self.path).page_count, 5)

    def test_save_question_buttons(self):
        """Windows' usual Save / Don't Save / Cancel instead of Qt's "Discard"."""
        from PySide6.QtWidgets import QMessageBox
        from core.i18n import language, set_language
        B = QMessageBox.StandardButton
        old = language()
        self.addCleanup(set_language, old)
        for lang, texts in (("en", ["Save", "Don't Save", "Cancel"]), ("ko", ["저장", "저장 안 함", "취소"])):
            set_language(lang)
            box = MainWindow.save_question(self.win, self.view)
            self.assertEqual([box.button(b).text() for b in (B.Save, B.Discard, B.Cancel)], texts)
            self.assertIs(box.defaultButton(), box.button(B.Save))
            box.deleteLater()

    def test_close_discard_leaves_file(self):
        w = self.win
        w.rotate_pages(90, [0])
        self.answer = "discard"
        self.assertTrue(w.close_document())
        self.assertEqual(pymupdf.open(self.path)[0].rotation, 0)


if __name__ == "__main__":
    unittest.main()
