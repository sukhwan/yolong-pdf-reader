"""Ask AI: prompt text, service list, dialog, and the window's copy-and-open flow (no browser, no network)."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PySide6.QtWidgets import QApplication, QMenu

from app.auto_paste import AutoPaste, title_words
from app.main_window import MainWindow
from app.settings import Settings
from core import ai
from core.i18n import LANGUAGES, set_language
from ui.dialogs.ai_dialog import ALL, CURRENT, FILE, RANGE, SELECTION, ServicesDialog

app = QApplication.instance() or QApplication([])


class PromptTest(unittest.TestCase):
    def setUp(self):
        set_language("en")

    def tearDown(self):
        set_language("ko")

    def test_prompt_is_in_the_ui_language(self):
        seen = set()
        for code in LANGUAGES:
            set_language(code)
            for task in ai.TASKS:
                out = ai.build_prompt(task, "de", "body", "why?", paged=True)
                self.assertIn("Deutsch", out)           # the answer's language is a separate choice
                self.assertNotIn("prompt.", out)
                seen.add(out)
        self.assertEqual(len(seen), len(LANGUAGES) * len(ai.TASKS))

    def test_every_task_names_the_language(self):
        for task in ai.TASKS:
            for code, name in LANGUAGES.items():
                out = ai.build_prompt(task, code, "body", "why?")
                self.assertIn(name, out)
                self.assertIn("body", out)
                self.assertNotIn("{", out)

    def test_question_only_for_ask(self):
        self.assertIn("Question: why?", ai.build_prompt(ai.ASK, "en", "body", " why? "))
        self.assertNotIn("why?", ai.build_prompt(ai.SUMMARY, "en", "body", "why?"))

    def test_pages_and_attached(self):
        text = ai.join_pages([(0, "one"), (1, "  "), (2, "three")])
        self.assertEqual(text, "[p.1]\none\n\n[p.3]\nthree")
        self.assertNotIn("<document>", ai.build_prompt(ai.SUMMARY, "en", attached=True))

    def test_text_is_used_literally(self):
        out = ai.build_prompt(ai.SUMMARY, "en", "a {lang} b\0c")
        self.assertIn("a {lang} bc", out)

    def test_urls(self):
        self.assertEqual(ai.clean_url("perplexity.ai"), "https://perplexity.ai")
        self.assertEqual(ai.clean_url("http://localhost:3000/"), "http://localhost:3000/")
        for bad in ("", "https://", "file:///C:/Windows/notepad.exe", "javascript:alert(1)", "a b.com", "http://[x"):
            self.assertEqual(ai.clean_url(bad), "", bad)

    def test_services(self):
        self.assertEqual(ai.clean_services("junk"), list(ai.SERVICES))
        self.assertEqual(ai.clean_services([["A", "a.com"], ["A", "b.com"], ["B", "file:///x"], 3]),
                         [("A", "https://a.com")])


class AutoPasteTest(unittest.TestCase):
    """AutoPaste with a fake clock, window in front and key press."""
    def setUp(self):
        self.now, self.front, self.held, self.ours, self.keys = 0.0, (1, "", "explorer.exe"), False, True, ""
        self.p = AutoPaste(clock=lambda: self.now)
        self.p.foreground = lambda: self.front
        self.p.keys_down = lambda: self.held
        self.p.send_ctrl = self.send
        self.results = []
        self.p.finished.connect(self.results.append)
        self.p.start("ChatGPT", "https://chatgpt.com/", lambda: self.ours)

    def tearDown(self):
        self.p.cancel()

    def send(self, vk):
        self.keys += chr(vk)
        return True

    @property
    def sent(self):
        return self.keys.count("V")

    def run_for(self, seconds):
        end = self.now + seconds
        while self.now < end and self.p.active():
            self.now += 0.2
            self.p.poll()

    def test_pastes_once_the_page_has_settled(self):
        self.run_for(2)
        self.front = (2, "ChatGPT - Chrome", "chrome.exe")
        self.run_for(2.5)
        self.assertEqual(self.sent, 0)
        self.run_for(2)
        self.assertEqual((self.keys, self.results, self.p.active()), ("AV", [True], False))   # replaces a draft

    def test_window_change_after_selecting(self):
        self.front = (2, "ChatGPT", "chrome.exe")
        while not self.keys:
            self.run_for(0.2)
        self.front = (3, "Document - Word", "winword.exe")
        self.run_for(5)
        self.assertEqual(self.keys, "A")

    def test_never_in_another_window(self):
        for front in ((2, "ChatGPT notes - Notepad", "notepad.exe"), (3, "My Bank - Chrome", "chrome.exe"),
                      (4, "ChatGPT - Log in", "chrome.exe"), (0, "", "")):
            self.front = front
            self.run_for(5)
        self.run_for(30)
        self.assertEqual((self.sent, self.results), (0, [False]))

    def test_switching_windows_starts_the_wait_again(self):
        good = (2, "ChatGPT", "msedge.exe")
        for front in (good, (3, "Mail", "chrome.exe"), good):
            self.front = front
            self.run_for(2.4)
        self.assertEqual(self.sent, 0)

    def test_waits_for_held_keys(self):
        self.front, self.held = (2, "ChatGPT", "msedge.exe"), True
        self.run_for(6)
        self.assertEqual(self.sent, 0)
        self.held = False
        self.run_for(1)
        self.assertEqual(self.sent, 1)

    def test_stops_when_something_else_was_copied(self):
        self.front, self.ours = (2, "ChatGPT", "msedge.exe"), False
        self.run_for(6)
        self.assertEqual((self.sent, self.results), (0, [False]))

    def test_title_words(self):
        self.assertEqual(title_words("Mine", "https://www.perplexity.ai/x"), {"mine", "perplexity"})


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(os.path.join(self.tmp.name, "s.ini"))
        self.settings.set_language("en")
        self.settings.set_ai_autopaste(False)      # no real key press; the tests below use a fake browser
        self.path = os.path.join(self.tmp.name, "a.pdf")
        doc = pymupdf.open()
        for i in range(3):
            doc.new_page().insert_text((72, 72), f"Text of page {i + 1}")
        doc.new_page()
        doc.save(self.path)
        doc.close()
        self.win = MainWindow(self.settings)
        self.opened, self.revealed, self.dialogs = [], [], 0
        self.win.open_ai_site = lambda url: self.opened.append(url) or True
        self.win.reveal_file = self.revealed.append
        self.win.run_ai_dialog = self.run_dialog
        self.setup = lambda dlg: None
        self.win.open_path(self.path)
        QApplication.clipboard().clear()

    def tearDown(self):
        self.win.close()
        self.win.worker.stop()
        self.tmp.cleanup()
        set_language("ko")

    def run_dialog(self, dlg):
        self.dialogs += 1
        self.setup(dlg)
        self.error = dlg.problem()
        return None if self.error else dlg.spec()

    def test_summary_of_the_document(self):
        self.assertTrue(self.win.ask_ai(ai.SUMMARY))
        text = QApplication.clipboard().text()
        self.assertIn("[p.1]\nText of page 1", text)
        self.assertIn("Text of page 3", text)
        self.assertNotIn("[p.4]\n", text)
        self.assertNotIn(self.path, text)
        self.assertEqual(self.opened, ["https://chatgpt.com/"])
        self.assertEqual(self.revealed, [])
        self.assertIn("Ctrl+V", self.win.statusBar().currentMessage())      # auto paste is off

    def test_range_service_and_language_are_used(self):
        def setup(dlg):
            dlg.range.setText("2")
            dlg._on_range()
            dlg.service.setCurrentIndex(dlg.service.findText("Claude"))
            dlg.lang.setCurrentIndex(dlg.lang.findData("de"))
        self.setup = setup
        self.assertTrue(self.win.ask_ai(ai.SUMMARY))
        text = QApplication.clipboard().text()
        self.assertIn("Deutsch", text)
        self.assertIn("Text of page 2", text)
        self.assertNotIn("Text of page 1", text)
        self.assertEqual(self.opened, ["https://claude.ai/new"])
        self.assertEqual(self.win._ai_service()[0], "Claude")

    def test_errors_keep_the_clipboard(self):
        self.assertFalse(self.win.ask_ai(ai.ASK))                    # no question
        self.assertTrue(self.error)
        self.setup = lambda d: (d.range.setText("9"), d._on_range())
        self.assertFalse(self.win.ask_ai(ai.SUMMARY))                # bad range
        self.setup = lambda d: (d.range.setText("4"), d._on_range())
        self.assertFalse(self.win.ask_ai(ai.SUMMARY))                # a page without text
        self.assertEqual(QApplication.clipboard().text(), "")
        self.assertEqual(self.opened, [])

    def test_attach_file(self):
        self.setup = lambda d: d.scopes[FILE].setChecked(True)
        self.assertTrue(self.win.ask_ai(ai.SUMMARY))
        self.assertNotIn("Text of page", QApplication.clipboard().text())
        self.assertEqual(len(self.revealed), 1)

    def test_default_scope(self):
        scopes = []
        self.setup = lambda d: scopes.append(d.scope())
        self.win.ask_ai(ai.SUMMARY)
        self.win.ask_ai(ai.TRANSLATE)
        self.win.view.select_all()
        self.win.ask_ai(ai.EXPLAIN)
        self.assertEqual(scopes, [ALL, CURRENT, SELECTION])

    def test_selection_runs_at_once_the_second_time(self):
        self.win.view.select_all()
        self.assertTrue(self.win.ask_ai(ai.SUMMARY))
        self.assertTrue(self.win.ask_ai(ai.SUMMARY))
        self.assertEqual((self.dialogs, len(self.opened)), (1, 2))
        self.assertTrue(self.win.ask_ai(ai.TRANSLATE))               # another task asks first
        self.assertTrue(self.win.ask_ai(None))                       # Options... always asks
        self.assertEqual(self.dialogs, 3)

    def test_auto_paste_is_started_and_can_be_stopped(self):
        self.win.a_ai_autopaste.trigger()
        self.assertTrue(self.settings.ai_autopaste())
        self.win._build_paste()
        paste = self.win._auto_paste
        paste.foreground = lambda: (0, "", "")
        paste.send_ctrl = lambda vk: self.fail("no browser in front")
        self.assertTrue(self.win.ask_ai(ai.SUMMARY))
        self.assertTrue(paste.active())
        self.assertEqual(self.win.statusBar().currentMessage(), "")
        paste.finished.emit(True)
        self.assertEqual(self.win.statusBar().currentMessage(), "")  # no message when it worked
        paste.finished.emit(False)
        self.assertIn("ChatGPT", self.win.statusBar().currentMessage())
        self.setup = lambda d: d.scopes[FILE].setChecked(True)
        self.assertTrue(self.win.ask_ai(ai.SUMMARY))                 # the file has to be dragged in first
        self.assertFalse(paste.active())

    def test_question_is_not_stored(self):
        self.setup = lambda d: d.question.setPlainText("secret question")
        self.assertTrue(self.win.ask_ai(ai.ASK))
        self.assertIn("secret question", QApplication.clipboard().text())
        self.assertNotIn("secret", str(self.settings.ai()))

    def test_actions_need_a_document(self):
        self.assertTrue(self.win.ai_actions[ai.SUMMARY].isEnabled())
        self.win.close_document()
        self.assertFalse(self.win.ai_actions[ai.SUMMARY].isEnabled())
        self.assertFalse(self.win.ask_ai(ai.SUMMARY))

    def test_custom_service(self):
        dlg = ServicesDialog(self.win, self.settings.ai_services())
        dlg._append("Mine", "example.com")
        dlg.accept()
        self.assertEqual(dlg.result(), 1)
        self.win.ask_ai_services = lambda services, parent=None: dlg.services()
        self.win.manage_ai_services()
        self.assertEqual(self.settings.ai_services(), [*ai.SERVICES, ("Mine", "https://example.com")])
        self.win._fill_ai_services()
        self.win.ai_service_menu.actions()[-1].trigger()
        self.win.ask_ai(ai.SUMMARY)
        self.assertEqual(self.opened, ["https://example.com"])

    def test_context_menu(self):
        m = QMenu()
        self.win._add_ai_context(m)
        self.assertTrue(m.isEmpty())                                 # only for selected text
        self.win.view.select_all()
        self.win._add_ai_context(m)
        sub = m.actions()[-1].menu()
        self.assertEqual(sub.actions()[:5], list(self.win.ai_actions.values()))
        services = sub.actions()[-1].menu()
        services.aboutToShow.emit()
        self.assertEqual([a.text() for a in services.actions()], [n for n, _ in ai.SERVICES])
        services.actions()[1].trigger()
        self.assertEqual(self.win._ai_service()[0], "Gemini")
        m.deleteLater()
        self.assertIs(self.win.ai_service_menu, services)            # shared with the AI menu

    def test_bad_service_is_refused(self):
        dlg = ServicesDialog(self.win, [("A", "file:///C:/x.exe")])
        dlg.accept()
        self.assertEqual(dlg.result(), 0)
        dlg.remove()
        dlg.table.setCurrentCell(0, 0)
        dlg.remove()
        dlg.restore()
        self.assertEqual(dlg.services(), list(ai.SERVICES))


if __name__ == "__main__":
    unittest.main()
