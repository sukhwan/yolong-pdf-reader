"""Slideshow (session 12.6): full screen, one fitted page at a time, keys/mouse to move, back to the last page."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent

from tests import test_editing
from tests.test_tabs import flush_deletes, pump
from ui.slideshow import ES_CONTINUOUS, ES_DISPLAY_REQUIRED, ES_SYSTEM_REQUIRED, keep_screen_on


def key(widget, k):
    widget.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier))


class SlideshowTest(test_editing.EditingTest):
    def test_navigate_and_return_to_last_page(self):
        w = self.win
        self.view.go_to(1)
        show = w.start_slideshow()
        self.assertIsNotNone(show)
        pump(0.05)
        self.assertTrue(show.isFullScreen())
        self.assertEqual(show.page(), 1)                 # starts at the current page
        self.assertIsNone(w.start_slideshow())           # only one at a time
        img = show.image(1)
        dpr = show.devicePixelRatioF()
        self.assertTrue(img.width() <= show.width() * dpr + 1 and img.height() <= show.height() * dpr + 1)
        self.assertTrue(abs(img.width() - show.width() * dpr) <= 1
                        or abs(img.height() - show.height() * dpr) <= 1)   # fitted to one side
        key(show, Qt.Key.Key_Right)
        key(show, Qt.Key.Key_Space)
        self.assertEqual(show.page(), 3)
        key(show, Qt.Key.Key_PageUp)
        self.assertEqual(show.page(), 2)
        show.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5),
                                         Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                         Qt.KeyboardModifier.NoModifier))
        self.assertEqual(show.page(), 3)
        key(show, Qt.Key.Key_Home)
        self.assertEqual(show.page(), 0)
        key(show, Qt.Key.Key_Escape)
        flush_deletes()
        self.assertIsNone(w._slideshow)
        self.assertEqual(self.view.page(), 0)            # the window shows the last slide's page

    def test_past_last_page_ends_and_edits_show(self):
        w = self.win
        w.rotate_pages(90, [5])                          # unsaved edits are shown
        show = w.start_slideshow()
        key(show, Qt.Key.Key_End)
        self.assertEqual(show.page(), 5)
        img = show.image(5)
        self.assertGreater(img.width(), img.height())    # the rotated page is shown landscape
        key(show, Qt.Key.Key_Right)                      # past the last page
        flush_deletes()
        self.assertIsNone(w._slideshow)
        self.assertEqual(self.view.page(), 5)

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_screen_stays_on_only_during_the_show(self):
        both = ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED
        keep_screen_on(False)
        show = self.win.start_slideshow()
        self.assertEqual(keep_screen_on(True), ES_CONTINUOUS | both)     # Windows reports the state before the call
        key(show, Qt.Key.Key_Escape)
        self.assertEqual(keep_screen_on(False) & both, 0)
        flush_deletes()

    def test_action_needs_a_document(self):
        self.assertTrue(self.win.a_slideshow.isEnabled())
        self.win.close_document()
        self.assertFalse(self.win.a_slideshow.isEnabled())
        self.assertIsNone(self.win.start_slideshow())


for _name in [n for n in dir(test_editing.EditingTest) if n.startswith("test_")]:
    setattr(SlideshowTest, _name, None)


if __name__ == "__main__":
    unittest.main()
