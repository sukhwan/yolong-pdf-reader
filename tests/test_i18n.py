"""UI language tests (Korean, English and the core.locales languages). Offscreen Qt, settings in a temp INI."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.main_window import MainWindow, plain_text
from app.settings import Settings
from core import i18n
from core.i18n import tr
from core.page_ops import DeleteCmd, identity

app = QApplication.instance() or QApplication([])


class DictionaryTest(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("ko")

    def test_same_keys(self):
        for lang in i18n.LANGUAGES:
            self.assertEqual(set(i18n.table(lang)), set(i18n.EN), lang)

    def test_placeholders_match(self):
        import string
        fields = lambda t: {f for _, f, _, _ in string.Formatter().parse(t) if f}
        for lang in i18n.LANGUAGES:
            t = i18n.table(lang)
            for key in i18n.EN:
                self.assertEqual(fields(t[key]), fields(i18n.EN[key]), (lang, key))

    def test_match_locale(self):
        cases = {"ko_KR": "ko", "ja_JP": "ja", "zh_CN": "zh_CN", "zh_SG": "zh_CN", "zh_TW": "zh_TW",
                 "zh_HK": "zh_TW", "de_AT": "de", "fr_CA": "fr", "es_MX": "es", "ru_RU": "ru", "mn_MN": "mn",
                 "en_US": "en", "it_IT": "en", "C": "en"}
        for name, lang in cases.items():
            self.assertEqual(i18n.match_locale(name), lang, name)

    def test_other_language_and_fallback(self):
        i18n.set_language("ja")
        self.assertEqual(tr("btn.save"), "保存")
        self.assertEqual(tr("status.page", page=2, total=5), "2 / 5 ページ")
        i18n.TABLES["ja"] = {k: v for k, v in i18n.TABLES["ja"].items() if k != "btn.save"}
        self.addCleanup(i18n.TABLES.pop, "ja")
        self.assertEqual(tr("btn.save"), "Save")           # a missing key falls back to English

    def test_tr(self):
        i18n.set_language("en")
        self.assertEqual(tr("status.page", page=2, total=5), "Page 2 / 5")
        self.assertEqual(tr("menu.file", lang="ko"), i18n.KO["menu.file"])
        self.assertEqual(tr("no.such.key"), "no.such.key")
        self.assertEqual(i18n.set_language("xx"), "ko")   # unknown language -> default

    def test_core_message(self):
        i18n.set_language("en")
        with self.assertRaises(ValueError) as cm:
            DeleteCmd([0, 1]).apply(list(identity(2)))
        self.assertEqual(str(cm.exception), "Cannot delete all pages")
        self.assertEqual(DeleteCmd([0]).text, "Delete")


class WindowLanguageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(os.path.join(self.tmp.name, "settings.ini"))

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()
        app.processEvents()
        self.tmp.cleanup()
        i18n.set_language("ko")

    def menus(self):
        return [a.text() for a in self.win.menuBar().actions()]

    def test_english(self):
        self.settings.set_language("en")
        self.win = MainWindow(self.settings)
        self.assertEqual(self.menus(), ["&File", "&Edit", "&Page", "&Annotate", "A&I", "&View", "&Go", "&Help"])
        self.assertEqual(self.win.a_open.text(), "&Open...")
        self.assertTrue(self.win.lang_actions["en"].isChecked())

    def test_korean(self):
        self.settings.set_language("ko")
        self.win = MainWindow(self.settings)
        self.assertEqual(self.menus()[0], i18n.KO["menu.file"])
        self.assertTrue(self.win.lang_actions["ko"].isChecked())

    def test_toolbar_has_no_access_keys_and_shows_shortcuts(self):
        self.assertEqual(plain_text("Zoom(&I)"), "Zoom")
        self.assertEqual(plain_text("Fit &Width"), "Fit Width")
        self.assertEqual(plain_text("&Open..."), "Open")
        self.settings.set_language("ko")
        self.win = MainWindow(self.settings)
        w = self.win
        zoom_in = i18n.KO["act.zoom_in"].replace("(&I)", "")
        self.assertEqual(w.a_zoom_in.iconText(), zoom_in)        # no "(I)" on the button
        self.assertEqual(w.a_zoom_in.toolTip(), zoom_in + " (Ctrl++)")
        self.assertEqual(w.a_fit_width.toolTip(), plain_text(i18n.KO["act.fit_width"]) + " (Ctrl+2)")
        self.assertEqual(w.a_zoom_in.text(), i18n.KO["act.zoom_in"])   # menu keeps its access key

    def test_german_window(self):
        self.settings.set_language("de")
        self.win = MainWindow(self.settings)
        self.assertEqual(self.menus()[0], "&Datei")
        self.assertEqual(len(self.win.lang_actions), len(i18n.LANGUAGES))
        self.assertTrue(self.win.lang_actions["de"].isChecked())

    def test_about_box_shows_character(self):
        self.settings.set_language("en")
        self.win = MainWindow(self.settings)
        box = self.win.about_box()
        self.assertFalse(box.iconPixmap().isNull())
        self.assertIn("1.", box.text())
        self.assertIn('href="https://github.com/sukhwan/yolong-pdf-reader"', box.text())
        self.assertTrue(box.windowTitle().startswith("About"))
        box.deleteLater()

    def test_choose_language_saves_and_notifies(self):
        self.settings.set_language("ko")
        self.win = MainWindow(self.settings)
        shown = []
        self.win.notify = shown.append
        self.win.lang_actions["en"].trigger()
        self.assertEqual(self.settings.language(), "en")
        self.assertEqual(shown, [i18n.EN["msg.restart_language"]])   # notice in the chosen language
        self.assertEqual(self.menus()[0], i18n.KO["menu.file"])      # the UI changes after a restart
        self.assertEqual(Settings(self.settings._s.fileName()).language(), "en")


if __name__ == "__main__":
    unittest.main()
