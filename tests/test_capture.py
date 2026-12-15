"""Session 18: capture a rectangle of a page to the clipboard or a PNG file."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QAction, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolBar

from tests import test_editing
from tests.test_annotations import send_mouse, to_widget


class CaptureTest(test_editing.EditingTest):
    def setUp(self):
        super().setUp()
        self.paths = []
        self.reply = None
        self.target = "copy"
        self.frames = []
        self.win.ask_capture_target = lambda: self.frames.append(self.view._captured) or self.target
        self.win.ask_capture_path = lambda suggested: self.paths.append(suggested) or self.reply
        QApplication.clipboard().clear()

    def drag(self, a, b, page=0):
        send_mouse(self.view, QEvent.Type.MouseButtonPress, to_widget(self.view, page, a))
        send_mouse(self.view, QEvent.Type.MouseMove, to_widget(self.view, page, b))
        self.view.grab()                       # the rectangle is painted
        send_mouse(self.view, QEvent.Type.MouseButtonRelease, to_widget(self.view, page, b))

    def test_button_copies_to_the_clipboard_only(self):
        w = self.win
        w.set_highlighter(True)
        w.findChild(QToolBar, "main_toolbar").widgetForAction(w.a_capture).click()
        self.assertEqual(self.view.tool(), "capture")
        self.assertFalse(w.a_highlight.isChecked())
        self.drag((250, 160), (50, 60))        # any direction
        img = QApplication.clipboard().image()
        self.assertAlmostEqual(img.width(), 200 * 300 / 72, delta=8)
        self.assertAlmostEqual(img.height(), 100 * 300 / 72, delta=8)
        self.assertEqual(self.view.tool(), "capture")        # stays on for the next capture
        self.assertTrue(w.a_capture.isChecked())
        self.drag((50, 60), (100, 160))
        self.assertAlmostEqual(QApplication.clipboard().image().width(), 50 * 300 / 72, delta=8)
        w.findChild(QToolBar, "main_toolbar").widgetForAction(w.a_capture).click()
        self.assertEqual(self.view.tool(), "highlight")      # the button again: the tool used before
        self.assertFalse(w.a_capture.isChecked())
        self.assertEqual(self.paths, [])
        self.assertFalse(self.doc.modified)
        self.assertEqual([f[0] for f in self.frames], [0, 0])     # the frame is kept while the menu is open
        self.assertIsNone(self.view._captured)

    def test_shortcut(self):
        w = self.win
        button = w.findChild(QToolBar, "main_toolbar").widgetForAction(w.a_capture)
        self.assertIn("Ctrl+Shift+C", button.toolTip())
        w.activateWindow()
        self.view.setFocus()
        QApplication.processEvents()
        keys = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
        QTest.keyClick(self.view, Qt.Key.Key_C, keys)
        self.assertEqual(self.view.tool(), "capture")
        QTest.keyClick(self.view, Qt.Key.Key_C, keys)          # again: off
        self.assertEqual(self.view.tool(), "select")
        used = [k.toString() for a in w.findChildren(QAction) for k in a.shortcuts()]
        self.assertEqual(used.count("Ctrl+Shift+C"), 1)

    def test_menu_offers_clipboard_and_file(self):
        m = self.win.capture_menu()
        self.assertEqual([a.data() for a in m.actions()], ["copy", "file"])

    def test_save_to_a_file(self):
        w = self.win
        self.target = "file"
        self.reply = os.path.join(self.tmp.name, "cut.png")
        w.set_capture_tool()
        self.drag((50, 60), (250, 160))
        self.assertTrue(self.paths[0].endswith("doc_p1.png"))
        saved = QImage(self.reply)
        self.assertAlmostEqual(saved.width(), 200 * 300 / 72, delta=8)
        self.assertAlmostEqual(saved.dotsPerMeterX(), 11811, delta=20)       # 300 dpi
        self.assertTrue(QApplication.clipboard().image().isNull())           # only where it was asked to go
        open(self.paths[0], "wb").close()      # the suggested name is taken now
        self.assertTrue(w.capture_name(self.view, 0).endswith("doc_p1_2.png"))
        self.reply = None                      # dialog cancelled
        self.assertFalse(w.capture(0, (50, 60), (90, 90)))

    def test_closing_the_menu_keeps_nothing(self):
        self.target = None
        self.win.set_capture_tool()
        self.drag((50, 60), (250, 160))
        self.assertTrue(QApplication.clipboard().image().isNull())
        self.assertEqual(self.paths, [])
        self.assertEqual(self.view.tool(), "capture")

    def test_capture_shows_the_right_part_of_the_edited_page(self):
        """The picture is that part of the page as displayed: rotation and unsaved highlights included."""
        w = self.win
        x0, y0, x1, y1 = self.doc.search_page(0, "marker")[0]
        self.doc.add_highlight(0, (x0 + 1, (y0 + y1) / 2), (x1 - 1, (y0 + y1) / 2), (1, 1, 0))
        self.doc.rotate([0], 90)
        r = self.doc.search_page(0, "marker")[0]
        img = w.capture_image(self.view, 0, r[:2], r[2:])
        colors = [img.pixelColor(x, y) for x in range(0, img.width(), 3) for y in range(0, img.height(), 3)]
        self.assertTrue(any(c.red() > 200 and c.green() > 200 and c.blue() < 120 for c in colors))
        self.assertTrue(any(c.red() < 120 and c.green() < 120 for c in colors))      # text

    def test_slip_captures_nothing_and_esc_ends(self):
        w = self.win
        w.set_hand_tool()
        w.set_capture_tool()
        self.drag((50, 60), (51, 61))
        self.assertEqual(self.view.tool(), "capture")
        self.assertTrue(QApplication.clipboard().image().isNull())
        QTest.keyClick(self.view, Qt.Key.Key_Escape)
        self.assertEqual(self.view.tool(), "hand")


for _name in [n for n in dir(test_editing.EditingTest) if n.startswith("test_")]:
    setattr(CaptureTest, _name, None)          # reuse the setup only


if __name__ == "__main__":
    unittest.main()
