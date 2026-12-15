"""Session 19: stamp and signature pictures: preparing the image, placing, moving, resizing, saving."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from app.settings import Settings
from core import stamps
from core.document import PdfDocument
from core.i18n import tr
from tests import test_editing
from tests.test_annotations import send_mouse, to_widget
from tests.test_editing import pump
from tests.test_marks import make_turned

PAPER, INK = (205, 203, 200), (200, 30, 40)


def picture(paper=PAPER, size=(300, 200), box=(100, 50, 200, 90), fmt="png"):
    """A photo of a stamp: a red box (wider than high) on grayish paper, its left half darker."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, *size), 0)
    pix.set_rect(pix.irect, paper)
    pix.set_rect(pymupdf.IRect(*box), INK)
    pix.set_rect(pymupdf.IRect(box[0], box[1], (box[0] + box[2]) // 2, box[3]), (120, 0, 0))
    return pix.tobytes(fmt)


def with_orientation(jpeg: bytes, value: int) -> bytes:
    tiff = b"MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01" + value.to_bytes(2, "big") + b"\0\0\0\0\0\0"
    exif = b"Exif\0\0" + tiff
    return jpeg[:2] + b"\xff\xe1" + (len(exif) + 2).to_bytes(2, "big") + exif + jpeg[2:]


class PrepareTest(unittest.TestCase):
    def test_background_and_margin_go(self):
        for fmt in ("png", "jpeg"):
            pix = pymupdf.Pixmap(stamps.prepare(picture(fmt=fmt)))
            self.assertTrue(pix.alpha)
            self.assertAlmostEqual(pix.width, 100, delta=3)
            self.assertAlmostEqual(pix.height, 40, delta=3)
            self.assertEqual(pix.pixel(80, 20)[3], 255)

    def test_inner_background_is_clear(self):
        pix = pymupdf.Pixmap(picture())
        pix.set_rect(pymupdf.IRect(140, 60, 160, 80), PAPER)
        out = pymupdf.Pixmap(stamps.prepare(pix.tobytes("png")))
        self.assertEqual(out.pixel(50, 20)[3], 0)
        self.assertEqual(out.pixel(80, 20)[3], 255)

    def test_kept_as_it_is(self):
        out = pymupdf.Pixmap(stamps.prepare(picture(), clear=False))
        self.assertEqual((out.width, out.height, out.alpha), (300, 200, 0))
        white = pymupdf.Pixmap(stamps.prepare(picture((255, 255, 255), box=(0, 0, 1, 1))))
        self.assertTrue(white.width)
        own = pymupdf.Pixmap(stamps.prepare(stamps.prepare(picture())))       # already transparent: no second pass
        self.assertEqual(own.pixel(80, 20)[3], 255)

    def test_phone_photo_is_turned_upright(self):
        out = pymupdf.Pixmap(stamps.prepare(with_orientation(picture(fmt="jpeg"), 6)))
        self.assertGreater(out.height, out.width * 2)
        self.assertLess(out.pixel(20, 20)[0], 150)          # the dark left end is on top now

    def test_big_and_bad(self):
        with pymupdf.open() as d:
            page = d.new_page(width=400, height=300)
            page.draw_rect((5, 5, 395, 295), fill=(0.8, 0.1, 0.1))
            photo = page.get_pixmap(matrix=pymupdf.Matrix(10, 10)).tobytes("png")
        big = pymupdf.Pixmap(stamps.prepare(photo))
        self.assertTrue(700 < max(big.width, big.height) <= 1500)
        self.assertRaises(ValueError, stamps.prepare, b"no image")


class StampDocTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "doc.pdf")
        make_turned(self.path)
        self.doc = PdfDocument(self.path)
        self.addCleanup(self.doc.close)
        self.png = stamps.prepare(picture())

    def pixel(self, index, x, y):
        img = self.doc.render(index, 2)
        k = int(y * 2) * img.stride + int(x * 2) * 3
        return tuple(img.samples[k:k + 3])

    def check(self, index, rect):
        """The stamp fills rect, upright: dark left half, red right half."""
        x0, y0, x1, y1 = rect
        y = (y0 + y1) / 2
        dark, red = self.pixel(index, x0 + (x1 - x0) * 0.25, y), self.pixel(index, x0 + (x1 - x0) * 0.75, y)
        self.assertLess(dark[0], 150)
        self.assertGreater(red[0], 180)
        self.assertLess(red[1], 80)
        for p in ((x0 - 3, y), (x1 + 3, y), (x0 + 5, y0 - 3), (x0 + 5, y1 + 3)):
            self.assertEqual(self.pixel(index, *p), (255, 255, 255))

    def test_upright_on_turned_pages_and_saved(self):
        rects = []
        for i in range(4):
            self.doc.add_stamp(i, (200, 350), self.png, 100)
            rects.append(self.doc.note_rect(i, 0))
            for got, want in zip(rects[i], (150, 330, 250, 370)):
                self.assertAlmostEqual(got, want, delta=1)
            self.check(i, rects[i])
        self.doc.save()
        for i in range(4):
            self.check(i, rects[i])
        self.assertLess(os.path.getsize(self.path), 60_000)

    def test_move_resize_undo(self):
        self.doc.add_stamp(1, (200, 350), self.png, 100)
        self.doc.set_stamp_rect(1, 0, (20, 300, 70, 320), "cmd.resize_stamp")
        self.check(1, (20, 300, 70, 320))
        self.doc.undo()
        self.assertAlmostEqual(self.doc.note_rect(1, 0)[0], 150, delta=1)

    def test_resize_after_turning_the_page(self):
        self.doc.add_stamp(0, (200, 350), self.png, 100)
        self.doc.rotate([0], 90)
        x0, y0, x1, y1 = self.doc.note_rect(0, 0)
        self.assertGreater(y1 - y0, 2 * (x1 - x0))
        self.doc.set_stamp_rect(0, 0, (50, 50, 90, 150))
        for got, want in zip(self.doc.note_rect(0, 0), (50, 50, 90, 150)):
            self.assertAlmostEqual(got, want, delta=0.1)

    def test_stays_on_the_page_and_hit(self):
        self.doc.add_stamp(0, (0, 0), self.png, 5000)
        x0, y0, x1, _ = self.doc.note_rect(0, 0)
        self.assertGreaterEqual(min(x0, y0), -0.1)
        self.assertLessEqual(x1, 400.1)
        self.assertEqual(self.doc.stamp_at(0, (10, 10)), 0)
        self.assertEqual(self.doc.stamp_at(0, (10, 450)), -1)

    def test_form_fields_stay_visible(self):
        """A page with a stamp is drawn from a copy, which must keep the form fields."""
        with pymupdf.open() as d:
            w = pymupdf.Widget()
            w.field_name, w.field_type = "name", pymupdf.PDF_WIDGET_TYPE_TEXT
            w.rect, w.fill_color = pymupdf.Rect(50, 50, 200, 80), (1, 1, 0)
            d.new_page(width=400, height=500).add_widget(w)
            path = self.path + ".form.pdf"
            d.save(path)
        self.doc = PdfDocument(path)
        self.addCleanup(self.doc.close)
        self.assertEqual(self.pixel(0, 150, 60), (255, 255, 0))
        self.doc.add_stamp(0, (200, 350), self.png, 100)
        self.assertEqual(self.pixel(0, 150, 60), (255, 255, 0))


class StampToolTest(unittest.TestCase):
    """EditingTest's window, without running its tests again."""
    tearDown = test_editing.EditingTest.tearDown

    def setUp(self):
        test_editing.EditingTest.setUp(self)
        self.file = os.path.join(self.tmp.name, "seal.png")
        with open(self.file, "wb") as f:
            f.write(picture())
        self.files = []
        self.win.ask_stamp_path = lambda: self.files.append(1) or self.file

    def mouse(self, kind, pt):
        send_mouse(self.view, kind, to_widget(self.view, 0, pt))

    def drag(self, a, b):
        self.mouse(QEvent.Type.MouseButtonPress, a)
        self.mouse(QEvent.Type.MouseMove, b)
        self.mouse(QEvent.Type.MouseButtonRelease, b)

    def stamps(self):
        return self.doc.pages[0].annots

    def center(self, k=0):
        x0, y0, x1, y1 = self.doc.note_rect(0, k)
        return (x0 + x1) / 2, (y0 + y1) / 2

    def test_place_move_resize(self):
        w = self.win
        w.a_stamp_choose.trigger()
        self.assertEqual((self.view.tool(), len(self.files)), ("stamp", 1))
        self.drag((200, 200), (200, 200))
        self.assertEqual(len(self.stamps()), 1)
        self.assertEqual(self.view.picked_stamp(), (0, 0))
        self.drag((200, 200), (230, 220))                # move
        self.assertAlmostEqual(self.center()[0], 230, delta=2)
        self.assertAlmostEqual(self.center()[1], 220, delta=2)
        x0, y0, x1, y1 = self.doc.note_rect(0, 0)
        self.drag((x1, y1), (x0 + 2 * (x1 - x0), y1))    # resize: twice as wide, proportions kept
        a0, b0, a1, b1 = self.doc.note_rect(0, 0)
        self.assertAlmostEqual(a0, x0, delta=0.5)
        self.assertAlmostEqual(b0, y0, delta=0.5)
        self.assertAlmostEqual((a1 - a0) / (x1 - x0), 2, delta=0.1)
        self.assertAlmostEqual((a1 - a0) / (b1 - b0), (x1 - x0) / (y1 - y0), delta=0.05)
        self.assertAlmostEqual(self.settings.stamps()[0][1], a1 - a0, delta=0.5)     # the next one is as big
        for left in (2, 1, 0):
            w.undo()
        self.assertEqual(self.stamps(), ())
        self.assertIsNone(self.view.picked_stamp())

    def test_click_beside_lets_go_first(self):
        self.win.use_stamp(self.file)
        for pt, count, picked in (((100, 200), 1, (0, 0)), ((300, 200), 1, None), ((300, 200), 2, (0, 1)),
                                  ((100, 200), 2, (0, 0))):
            self.drag(pt, pt)
            self.assertEqual((len(self.stamps()), self.view.picked_stamp()), (count, picked))

    def test_delete_and_escape_keys(self):
        self.win.use_stamp(self.file)
        self.drag((200, 200), (200, 200))

        def press(key):
            for kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
                ev = QKeyEvent(kind, key, Qt.KeyboardModifier.NoModifier)
                ev.ignore()
                QApplication.sendEvent(self.view, ev)
                if kind == QEvent.Type.ShortcutOverride:
                    taken = ev.isAccepted()
            return taken
        self.assertTrue(press(Qt.Key.Key_Delete))        # not the window's "delete page"
        self.assertEqual((self.stamps(), self.deletes), ((), []))
        self.win.undo()
        self.drag((200, 200), (200, 200))
        press(Qt.Key.Key_Escape)
        self.assertEqual((len(self.stamps()), self.view.picked_stamp()), (1, None))
        self.assertFalse(press(Qt.Key.Key_F2))
        self.assertEqual(self.view.tool(), "stamp")
        press(Qt.Key.Key_Escape)                         # again: back to the select tool
        self.assertEqual(self.view.tool(), "select")

    def test_only_in_the_page_menu(self):
        from PySide6.QtWidgets import QToolBar
        w, entry = self.win, self.win.stamp_menu.menuAction()
        with_it = [m.title() for m in w.main_menu.findChildren(type(w.stamp_menu)) + [
            a.menu() for a in w.menuBar().actions()] if m and entry in m.actions()]
        self.assertEqual(with_it, [tr("menu.page")])
        self.assertNotIn(w.a_stamp, w.findChild(QToolBar, "main_toolbar").actions())
        self.assertTrue(entry.isEnabled())
        w.close_tab(0)
        self.assertFalse(entry.isEnabled())

    def test_recent_pictures_and_cancel(self):
        w = self.win
        w.ask_stamp_path = lambda: ""
        w.a_stamp_choose.trigger()                       # cancelled: the tool used before stays
        self.assertFalse(w.a_stamp.isChecked())
        self.assertTrue(w.a_select.isChecked())
        self.assertTrue(w.use_stamp(self.file))
        w._fill_stamp_menu()
        self.assertEqual([a.text() for a in w.stamp_menu.actions() if a.isChecked()][0], "seal.png")
        again = type(w)(Settings(self.settings._s.fileName()))
        self.assertEqual(again.settings.stamps()[0][0], self.file)
        again.close()
        said = []
        w.notify = said.append
        bad = os.path.join(self.tmp.name, "bad.png")
        with open(bad, "wb") as f:
            f.write(b"nothing")
        self.assertFalse(w.use_stamp(bad))
        self.assertEqual((len(said), len(self.settings.stamps())), (1, 1))

    def test_keep_background(self):
        self.win.a_stamp_clear.trigger()
        self.assertFalse(self.settings.stamp_clear())
        self.win.use_stamp(self.file)
        self.assertEqual(pymupdf.Pixmap(self.win._stamp[1]).width, 300)
        self.win.a_stamp_clear.trigger()
        self.assertLess(pymupdf.Pixmap(self.win._stamp[1]).width, 110)

    def test_other_tool_and_page_edits_let_go(self):
        self.win.use_stamp(self.file)
        self.drag((200, 200), (200, 200))
        self.win.set_select_tool()
        self.assertIsNone(self.view.picked_stamp())
        self.win.edit_stamp(0, 0)
        self.assertEqual((self.view.tool(), self.view.picked_stamp()), ("stamp", (0, 0)))
        self.win._edit(lambda d: d.delete([0]))
        self.assertIsNone(self.view.picked_stamp())
        pump(0.1)


if __name__ == "__main__":
    unittest.main()
