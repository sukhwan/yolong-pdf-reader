"""Watermark: text on chosen pages (all / current / selected / range), one undo step, preview, saved as content."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from app.main_window import MainWindow
from app.settings import Settings
from core.annotations import WM_COLORS, Watermark
from core.document import PdfDocument
from core.i18n import set_language
from core.page_ops import parse_range
from tests.test_editing import make_pdf
from ui.dialogs.watermark_dialog import ALL, CURRENT, RANGE, SELECTED, WatermarkDialog

app = QApplication.instance() or QApplication([])
RED = WM_COLORS["red"]


def tinted(pix) -> list[tuple[int, int, int]]:
    """Reddish pixels of a pixmap (red watermark on white paper)."""
    out = []
    for y in range(0, pix.height, 3):
        for x in range(0, pix.width, 3):
            r, g, b = pix.pixel(x, y)[:3]
            if r - g > 40:
                out.append((r, g, b))
    return out


class ParseRangeTest(unittest.TestCase):
    def setUp(self):
        set_language("en")

    def test_ranges(self):
        self.assertEqual(parse_range("2-5", 10), [1, 2, 3, 4])
        self.assertEqual(parse_range("1, 3, 7-9", 10), [0, 2, 6, 7, 8])
        self.assertEqual(parse_range("2~3, 3", 10), [1, 2])
        self.assertEqual(parse_range("8-", 10), [7, 8, 9])
        self.assertEqual(parse_range("1-", 3), [0, 1, 2])

    def test_bad_ranges(self):
        for text in ("", "12-15", "0", "5-2", "a", "1-x"):
            with self.assertRaises(ValueError):
                parse_range(text, 10)


class WatermarkDocTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.pdf")
        make_pdf(self.path, 6)
        self.doc = PdfDocument(self.path)

    def tearDown(self):
        self.doc.close()
        self.tmp.cleanup()

    def add(self, pages, **kw):
        spec = {"text": "CONFIDENTIAL", "size": 0, "color": RED, "opacity": 0.3, "angle": 45} | kw
        return self.doc.add_watermark(pages, **spec)

    def test_pages_and_one_undo_step(self):
        self.assertEqual(self.add([1, 2, 3, 4]), [1, 2, 3, 4])
        marked = [i for i in range(6) if self.doc.has_watermark([i])]
        self.assertEqual(marked, [1, 2, 3, 4])
        self.doc.undo()                                     # one Ctrl+Z removes all four
        self.assertFalse(self.doc.has_watermark())
        self.doc.redo()
        self.assertTrue(self.doc.has_watermark([4]))
        self.add([2], text="DRAFT")                         # replaces, never stacks
        wms = [a for a in self.doc.pages[2].annots if isinstance(a, Watermark)]
        self.assertEqual([w.text for w in wms], ["DRAFT"])
        self.doc.remove_watermarks()
        self.assertFalse(self.doc.has_watermark())
        with self.assertRaises(ValueError):
            self.doc.remove_watermarks()
        with self.assertRaises(ValueError):
            self.add([0], text="   ")

    def test_follows_page_moves(self):
        self.add([0])
        moved = self.doc.move([0], 3)                       # the watermark goes where the page goes
        self.assertEqual([i for i in range(6) if self.doc.has_watermark([i])], moved)
        self.assertNotEqual(moved, [0])

    def test_render_preview_and_save(self):
        plain = self.doc.render(0, 0.5)
        self.add([0])
        pix = pymupdf.Pixmap(pymupdf.csRGB, plain.width, plain.height, self.doc.render(0, 0.5).samples, 0)
        reds = tinted(pix)
        self.assertTrue(reds)
        self.assertTrue(all(g > 120 for _, g, _ in reds))   # 30 % opacity: pink, never solid red
        # preview draws another watermark without changing the page
        wm = self.doc.make_watermark(1, "X", 0, (0, 0, 1), 1.0, 0)
        self.assertIsNotNone(self.doc.preview_watermark(1, wm, 0.3))
        self.assertFalse(self.doc.has_watermark([1]))
        out = os.path.join(self.tmp.name, "out.pdf")
        self.doc.save(out)
        with pymupdf.open(out) as d:
            self.assertTrue(tinted(d[0].get_pixmap(matrix=pymupdf.Matrix(0.5, 0.5))))
            self.assertFalse(tinted(d[1].get_pixmap(matrix=pymupdf.Matrix(0.5, 0.5))))

    def test_auto_size_and_rotated_page(self):
        self.doc.rotate([0], 90)
        wm = self.doc.make_watermark(0, "CONFIDENTIAL", 0, RED, 0.3, 0)
        self.assertEqual(wm.rotate % 360, 90)
        w, h = self.doc.page_size(0)
        self.add([0], angle=0)
        pix = pymupdf.Pixmap(pymupdf.csRGB, *self._wh(0), self.doc.render(0, 0.5).samples, 0)
        xs = [x for y in range(0, pix.height, 2) for x in range(0, pix.width, 2) if self._red(pix, x, y)]
        ys = [y for y in range(0, pix.height, 2) for x in range(0, pix.width, 2) if self._red(pix, x, y)]
        # horizontal as seen on screen: wide, not tall, and about centered
        self.assertGreater(max(xs) - min(xs), 3 * (max(ys) - min(ys)))
        self.assertAlmostEqual((max(xs) + min(xs)) / 2, w * 0.25, delta=w * 0.05)

    def _wh(self, i):
        r = self.doc.render(i, 0.5)
        return r.width, r.height

    @staticmethod
    def _red(pix, x, y):
        r, g, _ = pix.pixel(x, y)[:3]
        return r - g > 40


def make_png(path, w=400, h=200) -> bytes:
    """Red top half, blue bottom half (shows which way up it is)."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, w, h), 0)
    pix.set_rect(pymupdf.IRect(0, 0, w, h // 2), (220, 0, 0))
    pix.set_rect(pymupdf.IRect(0, h // 2, w, h), (0, 0, 220))
    pix.save(path)
    with open(path, "rb") as f:
        return f.read()


class ImageWatermarkTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.pdf")
        make_pdf(self.path, 4)
        self.png = make_png(os.path.join(self.tmp.name, "logo.png"))
        self.doc = PdfDocument(self.path)

    def tearDown(self):
        self.doc.close()
        self.tmp.cleanup()

    def colored(self, pix):
        reds, blues = [], []
        for y in range(0, pix.height, 2):
            for x in range(0, pix.width, 2):
                r, g, b = pix.pixel(x, y)[:3]
                if r - b > 40:
                    reds.append((x, y, g))
                elif b - r > 40:
                    blues.append((x, y, g))
        return reds, blues

    def test_size_opacity_and_upright(self):
        self.doc.rotate([1], 90)
        self.doc.add_watermark([0, 1], kind="image", image=self.png, scale=0.5, opacity=0.3)
        for i in (0, 1):
            w, h = self.doc.page_size(i)
            r = self.doc.render(i, 0.5)
            reds, blues = self.colored(pymupdf.Pixmap(pymupdf.csRGB, r.width, r.height, r.samples, 0))
            xs = [x for x, _, _ in reds + blues]
            self.assertAlmostEqual((max(xs) - min(xs)) / 0.5, w * 0.5, delta=6)     # half the page width
            self.assertLess(sum(y for _, y, _ in reds) / len(reds),                 # red on top, as seen
                            sum(y for _, y, _ in blues) / len(blues))
            self.assertTrue(all(g > 120 for _, _, g in reds))                       # translucent
        self.doc.undo()
        self.assertFalse(self.doc.has_watermark())
        with self.assertRaises(ValueError):
            self.doc.add_watermark([0], kind="image", image=b"not an image", scale=0.5, opacity=0.3)

    def test_saved_once(self):
        self.doc.add_watermark(range(4), kind="image", image=self.png, scale=0.5, opacity=0.5)
        out = os.path.join(self.tmp.name, "out.pdf")
        self.doc.save(out)
        with pymupdf.open(out) as d:
            imgs = {img[0] for page in d for img in page.get_images(full=True)}
            self.assertEqual(len(imgs), 1)                  # one image object shared by every page
            r, g, b = d[2].get_pixmap(matrix=pymupdf.Matrix(0.5, 0.5)).pixel(148, 200)[:3]
            self.assertTrue(r > b + 40 or b > r + 40)


class WatermarkUiTest(unittest.TestCase):
    def setUp(self):
        set_language("en")
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "a.pdf")
        make_pdf(self.path, 6)

    def tearDown(self):
        self.tmp.cleanup()

    def dialog(self, selected=(), init=None):
        self.previews = []

        def preview(spec):
            self.previews.append(spec)
            img = QImage(20, 30, QImage.Format.Format_RGB888)
            img.fill(0xFFFFFF)
            return img
        return WatermarkDialog(None, WM_COLORS, init or {}, 2, list(selected), preview,
                               lambda t: parse_range(t, 6))

    def test_dialog(self):
        dlg = self.dialog()
        self.assertTrue(self.previews)                      # preview drawn on open
        spec = dlg.spec()
        self.assertEqual((spec["size"], spec["color"], spec["opacity"], spec["angle"]),
                         (0, WM_COLORS["gray"], 0.3, 45))
        self.assertEqual(dlg.pages(), list(range(6)))
        self.assertFalse(dlg.target.button(SELECTED).isVisibleTo(dlg))
        dlg.target.button(CURRENT).setChecked(True)
        self.assertEqual(dlg.pages(), [2])
        dlg.range.setText("12-15")
        dlg.target.button(RANGE).setChecked(True)
        self.assertIn("12-15", dlg.problem())
        dlg.range.setText("2-5")
        self.assertEqual(dlg.pages(), [1, 2, 3, 4])
        dlg.opacity_box.setValue(55)
        dlg.set_color((0.2, 0.6, 0.2))                      # "other color" adds a custom entry
        dlg.auto.setChecked(False)
        dlg.size.setValue(40)
        self.assertEqual(dlg.spec() | {"text": "", "kind": "text", "image": "", "scale": 0.5},
                         {"kind": "text", "image": "", "scale": 0.5, "text": "", "size": 40, "color": (0.2, 0.6, 0.2),
                                                     "opacity": 0.55, "angle": 45})
        dlg.text.setText(" ")
        self.assertTrue(dlg.problem())
        # last settings come back; a selection of thumbnails is the default target
        dlg = self.dialog(selected=[0, 3], init={"text": "DRAFT", "size": 50, "color": list(RED),
                                                 "opacity": 0.6, "angle": 0})
        self.assertEqual(dlg.spec(), {"kind": "text", "text": "DRAFT", "size": 50, "color": RED, "opacity": 0.6,
                                      "angle": 0, "image": "", "scale": 0.5})
        self.assertEqual(dlg.pages(), [0, 3])
        dlg.target.button(ALL).setChecked(True)
        self.assertEqual(len(dlg.pages()), 6)

    def test_dialog_fixed_size(self):
        dlg = self.dialog()
        dlg.show()
        app.processEvents()
        self.assertEqual(dlg.minimumSize(), dlg.maximumSize())   # can't be stretched into empty space
        h = dlg.height()
        dlg.kind.button(1).click()                               # image rows: the size follows the content
        app.processEvents()
        self.assertEqual(dlg.minimumSize(), dlg.maximumSize())
        self.assertNotEqual(dlg.height(), 0)
        self.assertLess(abs(dlg.height() - h), h)
        dlg.close()

    def test_dialog_image(self):
        dlg = self.dialog()
        self.assertFalse(dlg.is_image())
        dlg.ask_image_path = lambda: ""                     # cancelled: nothing changes
        dlg._on_browse()
        self.assertFalse(dlg.is_image())
        dlg.ask_image_path = lambda: "C:/logo.png"          # choosing a file switches to image
        dlg._on_browse()
        self.assertTrue(dlg.is_image())
        self.assertFalse(dlg.form.isRowVisible(dlg.text))
        dlg.scale_box.setValue(30)
        spec = dlg.spec()
        self.assertEqual((spec["kind"], spec["image"], spec["scale"]), ("image", "C:/logo.png", 0.3))
        dlg.image.setText("")
        self.assertTrue(dlg.problem())
        dlg = self.dialog(init={"kind": "image", "image": "C:/x.png", "scale": 0.7})
        self.assertTrue(dlg.is_image())
        self.assertEqual(dlg.spec()["scale"], 0.7)

    def test_window_image_flow(self):
        png = os.path.join(self.tmp.name, "logo.png")
        make_png(png)
        win = MainWindow(Settings(os.path.join(self.tmp.name, "s.ini")))
        win.show()
        try:
            self.assertTrue(win.open_path(self.path))
            notes = []
            win.notify = notes.append
            spec = {"kind": "image", "image": os.path.join(self.tmp.name, "missing.png"), "scale": 0.5,
                    "opacity": 0.3}
            self.assertFalse(win.add_watermark(dict(spec), [0]))
            self.assertTrue(notes)
            spec["image"] = png
            self.assertTrue(win.add_watermark(dict(spec), [0, 1]))
            a, b = (next(x for x in win.doc.pages[i].annots) for i in (0, 1))
            self.assertIs(a.image, b.image)                 # the bytes are shared, not copied per page
            self.assertEqual(win.settings.watermark()["image"], png)
            win.confirm_save = lambda view: "discard"
        finally:
            win.close()

    def test_window_flow(self):
        win = MainWindow(Settings(os.path.join(self.tmp.name, "s.ini")))
        win.show()
        try:
            self.assertTrue(win.open_path(self.path))
            self.assertFalse(win.a_remove_watermark.isEnabled())
            win.ask_watermark = lambda view: None
            self.assertFalse(win.add_watermark())
            spec = {"text": "DRAFT", "size": 0, "color": RED, "opacity": 0.4, "angle": 45}
            win.ask_watermark = lambda view: (dict(spec), [1, 2, 3, 4])
            self.assertTrue(win.add_watermark())
            self.assertTrue(win.a_remove_watermark.isEnabled())
            self.assertEqual(win.settings.watermark()["text"], "DRAFT")
            self.assertTrue(win.a_undo.isEnabled())
            win.a_undo.trigger()
            self.assertFalse(win.doc.has_watermark())
            win.a_redo.trigger()
            self.assertTrue(win.doc.has_watermark([4]))
            self.assertTrue(win.remove_watermark())
            self.assertFalse(win.doc.has_watermark())
            self.assertFalse(win.a_remove_watermark.isEnabled())
            win.confirm_save = lambda view: "discard"
        finally:
            win.close()


if __name__ == "__main__":
    unittest.main()
