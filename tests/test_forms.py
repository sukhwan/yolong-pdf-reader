"""Session 19.6: filling in form fields: values, appearance, page edits, saving, merging, and typing in the window."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QListWidget

from core import forms
from core.document import PdfDocument
from core.i18n import tr
from tests import test_editing
from tests.form_sample import make_form
from tests.test_annotations import send_mouse, to_widget
from tests.test_editing import pump

NAME, MEMO, CODE, AGREE, RED, GREEN, CITY, FRUIT, TWICE = 0, 1, 2, 3, 4, 5, 6, 7, 10
BLUE, TWICE2, OTHER, BARE = 0, 1, 2, 3               # page 2


def fields(path) -> dict:
    """Field name -> values of its widgets, read by PyMuPDF."""
    out = {}
    with pymupdf.open(path) as d:
        for page in d:
            for w in page.widgets():
                out.setdefault(w.field_name, []).append(w.field_value)
    return out


class FormDocTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "form.pdf")
        make_form(self.path)
        self.doc = PdfDocument(self.path)

    def tearDown(self):
        self.doc.close()
        self.tmp.cleanup()

    def out(self, name="out.pdf"):
        return os.path.join(self.tmp.name, name)

    def value(self, page, idx, doc=None):
        return (doc or self.doc).form_field(page, idx).value

    def has_ink(self, page, idx, doc=None):
        """Something other than the background is drawn inside the field."""
        doc = doc or self.doc
        x0, y0, x1, y1 = (round(v) for v in doc.form_rect(page, doc.form_field(page, idx)))
        r = doc.render(page, 1.0)
        rows = [r.samples[y * r.stride + (x0 + 3) * 3:y * r.stride + (x1 - 3) * 3] for y in range(y0 + 3, y1 - 3)]
        return len({row[i:i + 3] for row in rows for i in range(0, len(row), 3)}) > 1

    def fill_all(self):
        d = self.doc
        for page, idx, value in ((0, NAME, "홍길동 Straße"), (0, MEMO, "서울특별시 종로구\n둘째 줄"), (0, CODE, "A1나"),
                                 (0, AGREE, "Yes"), (1, BLUE, "blue"), (0, CITY, "s"), (0, FRUIT, ("Apple", "Plum")),
                                 (0, TWICE, "두 쪽에"), (1, OTHER, "가운데"), (1, BARE, "Yes")):
            self.assertIsNotNone(d.fill_field(page, idx, value))

    def test_listing(self):
        kinds = [(f.idx, f.kind) for f in self.doc.form_fields(0)]
        self.assertEqual(kinds, [(0, "text"), (1, "text"), (2, "text"), (3, "check"), (4, "radio"), (5, "radio"),
                                 (6, "combo"), (7, "list"), (10, "text")])      # not: read-only, signature
        self.assertEqual(self.doc.form_field(0, CITY).options, (("s", "서울"), ("b", "부산"), ("Other", "Other")))
        self.assertEqual(self.doc.form_field(0, CODE).maxlen, 6)
        self.assertTrue(self.doc.has_form())
        self.assertFalse(self.doc.xfa_only())
        self.assertEqual(self.doc.form_field_at(0, (80, 75)).idx, NAME)
        self.assertIsNone(self.doc.form_field_at(0, (80, 445)))
        self.assertIsNone(self.doc.form_field_at(2, (80, 75)))

    def test_fill_undo(self):
        self.assertFalse(self.has_ink(0, NAME))
        self.assertEqual(self.doc.fill_field(0, NAME, "홍길동"), [0])
        self.assertIsNone(self.doc.fill_field(0, NAME, "홍길동"))
        self.assertTrue(self.has_ink(0, NAME))
        self.assertTrue(self.has_ink(0, NAME))                # drawn again: the source still has its fields
        self.doc.undo()
        self.assertEqual(self.value(0, NAME), "")
        self.assertFalse(self.has_ink(0, NAME))
        self.assertFalse(self.doc.modified)
        self.doc.redo()
        self.assertEqual(self.value(0, NAME), "홍길동")

    def test_shared_fields(self):
        self.assertEqual(self.doc.fill_field(0, TWICE, "both"), [0, 1])
        self.assertEqual(self.value(1, TWICE2), "both")
        self.doc.fill_field(0, RED, "red")
        self.assertEqual([self.value(0, RED), self.value(0, GREEN), self.value(1, BLUE)], ["red", "Off", "Off"])
        self.doc.fill_field(1, BLUE, "blue")
        self.assertEqual([self.value(0, RED), self.value(0, GREEN), self.value(1, BLUE)], ["Off", "Off", "blue"])
        self.doc.undo()
        self.assertEqual(self.value(0, RED), "red")

    def test_saved_like_shown(self):
        self.fill_all()
        shown = [self.doc.render(i, 1.5).samples for i in (0, 1)]
        self.doc.save(self.out())
        for i in (0, 1):
            self.assertEqual(self.doc.render(i, 1.5).samples, shown[i])
        got = fields(self.out())
        self.assertEqual(got["name"], ["홍길동 Straße"])
        self.assertEqual(got["memo"], ["서울특별시 종로구\n둘째 줄"])
        self.assertEqual(got["agree"], ["Yes"])
        self.assertEqual(got["twice"], ["두 쪽에"] * 2)
        self.assertEqual(got["other.name"], ["가운데"])
        self.assertEqual(self.value(0, FRUIT), ("Apple", "Plum"))
        self.assertEqual((self.value(0, CITY), self.value(1, BLUE), self.value(1, BARE)), ("s", "blue", "Yes"))
        self.doc.fill_field(0, NAME, "다시")                   # fields stay fields
        self.doc.save()
        self.assertEqual(fields(self.out())["name"], ["다시"])

    def test_korean_font_embedded(self):
        self.doc.fill_field(0, NAME, "홍길동")
        self.doc.save(self.out())
        with pymupdf.open(self.out()) as d:
            w = next(d[0].widgets())
            ap = int(d.xref_get_key(w.xref, "AP/N")[1].split()[0])
            res = d.xref_get_key(ap, "Resources")
            text = d.xref_object(int(res[1].split()[0])) if res[0] == "xref" else res[1]
            self.assertIn("yolong-nanum", text)
            objs = [d.xref_object(x, compressed=True) for x in range(1, d.xref_length())]
            fonts = [o for o in objs if "/FontDescriptor/" in o and "Nanum" in o]
            self.assertEqual(len(fonts), 1)
            self.assertIn("/FontFile2", fonts[0])
        self.assertLess(os.path.getsize(self.out()), 100_000)        # a subset, not the whole font

    def test_rotated_moved_deleted_page(self):
        self.doc.fill_field(1, OTHER, "홍길동")
        self.doc.rotate([1], 90)
        self.assertTrue(self.has_ink(1, OTHER))
        self.doc.fill_field(1, TWICE2, "turned")
        self.doc.move([1], 0)
        self.assertEqual((self.value(0, OTHER), self.value(1, TWICE)), ("홍길동", "turned"))
        shown = self.doc.render(0, 1.0).samples
        self.doc.delete([1])
        self.doc.save(self.out())
        self.assertEqual(self.doc.render(0, 1.0).samples, shown)
        got = fields(self.out())
        self.assertEqual((got["other.name"], got["twice"]), (["홍길동"], ["turned"]))
        self.assertEqual(self.value(0, OTHER), "홍길동")       # MuPDF's select() drops the form: put back
        self.assertIsNotNone(self.doc.fill_field(0, BARE, "Yes"))
        with pymupdf.open(self.out()) as d:
            root = d.pdf_catalog()
            self.assertNotEqual(d.xref_get_key(root, "AcroForm/DR/Font/Helv")[0], "null")

    def test_merged(self):
        other = self.out("other.pdf")
        make_form(other)
        self.fill_all()
        self.doc.insert_blank(1, (300, 300))
        self.doc.insert_documents([PdfDocument(other)], 4)
        self.doc.fill_field(4, NAME, "둘째 파일")
        self.assertEqual((self.value(0, NAME), self.value(4, NAME)), ("홍길동 Straße", "둘째 파일"))
        self.doc.save(self.out())
        self.assertEqual((self.value(0, NAME), self.value(4, NAME)), ("홍길동 Straße", "둘째 파일"))
        self.assertEqual((self.value(2, BLUE), self.value(2, TWICE2), self.value(5, TWICE2)), ("blue", "두 쪽에", ""))
        self.doc.fill_field(0, RED, "red")                     # still one group across the pages of its file
        self.assertEqual(self.value(2, BLUE), "Off")
        self.doc.fill_field(5, BLUE, "blue")
        self.assertEqual(self.value(0, RED), "red")
        with pymupdf.open(self.out()) as d:
            self.assertEqual(d.page_count, 7)

    def test_extract_takes_no_other_pages_along(self):
        self.fill_all()
        self.doc.export_pages([1], self.out())
        with pymupdf.open(self.out()) as d:
            self.assertEqual(d.page_count, 1)
            pages = [x for x in range(1, d.xref_length()) if d.xref_get_key(x, "Type")[1] == "/Page"]
            self.assertEqual(len(pages), 1)
        self.assertEqual(fields(self.out())["twice"], ["두 쪽에"])

    def test_need_appearances_and_xfa(self):
        make_form(self.out("x.pdf"), "/NeedAppearances true/XFA(old)")
        doc = PdfDocument(self.out("x.pdf"))
        self.assertFalse(doc.xfa_only())
        doc.fill_field(0, NAME, "홍길동")
        doc.save(self.out())
        doc.close()
        with pymupdf.open(self.out()) as d:
            root = d.pdf_catalog()
            self.assertEqual(d.xref_get_key(root, "AcroForm/NeedAppearances")[0], "null")
            self.assertEqual(d.xref_get_key(root, "AcroForm/XFA")[0], "null")
            locked = next(w for w in d[0].widgets() if w.field_name == "locked")
            self.assertNotEqual(d.xref_get_key(locked.xref, "AP/N")[0], "null")     # its value stays visible

    def test_xfa_only(self):
        with pymupdf.open() as d:
            d.new_page()
            d.xref_set_key(d.pdf_catalog(), "AcroForm", "<</Fields[]/XFA(form)>>")
            d.save(self.out())
        doc = PdfDocument(self.out())
        self.assertTrue(doc.xfa_only())
        doc.close()

    def test_layout(self):
        size, lines = forms.fit_text("가나다라마바사", 40, 200, 10, True)
        self.assertEqual("".join(lines), "가나다라마바사")
        self.assertGreater(len(lines), 1)
        self.assertEqual(forms.fit_text("one two three", 45, 200, 10, True)[1][0], "one two")
        self.assertLess(forms.fit_text("a long text in a short field", 60, 20, 12, False)[0], 12)
        self.assertEqual(forms.fit_text("", 60, 24, 0, False)[0], 20)
        self.assertEqual(forms.fit_text("a\n\nb", 60, 200, 10, True)[1], ["a", "", "b"])


class FormWindowTest(unittest.TestCase):
    """EditingTest's window, without running its tests again."""
    tearDown = test_editing.EditingTest.tearDown

    def setUp(self):
        test_editing.EditingTest.setUp(self)
        self.file = os.path.join(self.tmp.name, "form.pdf")
        make_form(self.file)
        self.assertTrue(self.win.open_path(self.file))
        self.view = self.win.view
        self.doc = self.view.document()

    def value(self, page, idx):
        return self.doc.form_field(page, idx).value

    def click(self, page, idx):
        x0, y0, x1, y1 = self.doc.form_rect(page, self.doc.form_field(page, idx))
        pos = to_widget(self.view, page, ((x0 + x1) / 2, (y0 + y1) / 2))
        send_mouse(self.view, QEvent.Type.MouseButtonPress, pos)
        send_mouse(self.view, QEvent.Type.MouseButtonRelease, pos)

    def key(self, key, mod=Qt.KeyboardModifier.NoModifier):
        QTest.keyClick(self.view.form_editor() or self.view, key, mod)

    def test_hint(self):
        self.assertEqual(self.win.statusBar().currentMessage(), tr("status.form_hint"))

    def test_type_and_tab(self):
        self.click(0, NAME)
        self.view.form_editor().setText("홍길동")
        self.key(Qt.Key.Key_Tab)
        self.assertEqual(self.value(0, NAME), "홍길동")
        self.assertEqual(self.view.form_focus(), (0, MEMO))
        self.view.form_editor().setPlainText("a\nb")
        self.key(Qt.Key.Key_Tab)
        self.assertEqual(self.value(0, MEMO), "a\nb")
        self.key(Qt.Key.Key_Backtab)
        self.assertEqual(self.view.form_focus(), (0, MEMO))
        self.view.form_editor().setPlainText("gone")
        self.key(Qt.Key.Key_Escape)
        self.assertIsNone(self.view.form_editor())
        self.assertEqual(self.value(0, MEMO), "a\nb")
        self.win.undo()
        self.win.undo()
        self.assertEqual(self.value(0, NAME), "")
        self.assertFalse(self.doc.modified)

    def test_tab_through_everything(self):
        self.click(0, NAME)
        seen = []
        while self.view.form_focus():
            seen.append(self.view.form_focus())
            self.key(Qt.Key.Key_Tab)
        self.assertEqual(seen, [(0, NAME), (0, MEMO), (0, CODE), (0, AGREE), (0, RED), (0, CITY), (0, FRUIT),
                                (0, TWICE), (1, BLUE), (1, TWICE2), (1, OTHER), (1, BARE)])
        self.assertFalse(self.doc.modified)
        self.assertEqual(self.view.page(), 1)

    def test_buttons(self):
        self.click(0, AGREE)
        self.assertEqual(self.value(0, AGREE), "Yes")
        self.key(Qt.Key.Key_Space)
        self.assertEqual(self.value(0, AGREE), "Off")
        self.click(0, GREEN)
        self.click(0, GREEN)
        self.assertEqual(self.value(0, GREEN), "green")
        self.key(Qt.Key.Key_Left)
        self.assertEqual((self.value(0, RED), self.value(0, GREEN)), ("red", "Off"))

    def test_choices(self):
        self.view.open_field(0, CITY, click=False)          # as with Tab: the list stays closed
        box = self.view.form_editor()
        self.assertIsInstance(box, QComboBox)
        box.setCurrentIndex(box.findText("부산"))
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.value(0, CITY), "b")
        self.click(0, FRUIT)
        rows = self.view.form_editor()
        self.assertIsInstance(rows, QListWidget)
        rows.item(0).setSelected(True)
        rows.item(2).setSelected(True)
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.value(0, FRUIT), ("Apple", "Plum"))

    def test_commands_keep_the_open_value(self):
        self.click(0, NAME)
        self.view.form_editor().setText("저장")
        self.win.a_save.trigger()
        self.assertEqual(fields(self.file)["name"], ["저장"])
        self.view = self.win.view
        self.click(0, NAME)
        self.view.form_editor().setText("닫기")
        self.answer = "save"
        self.win.close_tab(self.win.tabs.currentIndex())
        self.assertEqual(fields(self.file)["name"], ["닫기"])

    def test_switching_tabs_keeps_the_value(self):
        self.click(0, NAME)
        self.view.form_editor().setText("탭")
        self.win.show_tab(0)
        pump(0.05)
        self.assertEqual(self.value(0, NAME), "탭")
        self.assertIsNone(self.view.form_editor())

    def test_click_elsewhere_and_delete_key(self):
        self.click(0, NAME)
        self.view.form_editor().setText("x")
        self.key(Qt.Key.Key_Delete)                         # not: delete the page
        self.assertEqual(self.deletes, [])
        pos = to_widget(self.view, 0, (400, 600))
        send_mouse(self.view, QEvent.Type.MouseButtonPress, pos)
        send_mouse(self.view, QEvent.Type.MouseButtonRelease, pos)
        self.assertEqual(self.value(0, NAME), "x")
        self.assertIsNone(self.view.form_focus())

    def test_tint_on_screen_only(self):
        test_editing.EditingTest.wait_render(self, 0)
        pump(0.05)
        x0, y0, x1, y1 = self.doc.form_rect(0, self.doc.form_field(0, NAME))
        pt = ((x0 + x1) / 2, (y0 + y1) / 2)
        pos = to_widget(self.view, 0, pt)
        color = self.view.viewport().grab().toImage().pixelColor(QPoint(round(pos.x()), round(pos.y())))
        self.assertGreater(color.blue() - color.red(), 30)
        r = self.doc.render(0, 1.0)
        k = round(pt[1]) * r.stride + round(pt[0]) * 3
        self.assertEqual(r.samples[k:k + 3], b"\xff\xff\xff")

    def test_editor_follows_scrolling(self):
        self.click(0, NAME)
        editor = self.view.form_editor()
        top = editor.y()
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.value() + 30)
        pump(0.05)
        self.assertEqual(editor.y(), top - 30)
        self.assertIs(self.view.form_editor(), editor)

    def test_other_tool_leaves_fields_alone(self):
        self.win.a_highlight.trigger()
        self.click(0, AGREE)
        self.assertEqual(self.value(0, AGREE), "Off")
        self.assertFalse(self.doc.modified)

    def test_missing_glyphs(self):
        self.win.fill_field(0, NAME, "漢")
        self.assertEqual(self.win.statusBar().currentMessage(), tr("status.form_glyphs", chars="漢"))


if __name__ == "__main__":
    unittest.main()
