"""Ask AI (session 17): AI menu and toolbar button for MainWindow.

Copies a prompt with the document text to the clipboard and opens the chosen AI site in the browser; the user pastes
it there. The app itself sends nothing (see core/ai.py). Every task opens AiDialog, except for selected text once
that task was confirmed in the dialog before: then it runs at once with the last service and language.
Replaced in tests: run_ai_dialog, ask_ai_services, open_ai_site, reveal_file.
"""
from __future__ import annotations

import os
import subprocess

from PySide6.QtCore import QUrl
from PySide6.QtGui import QActionGroup, QDesktopServices
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox, QToolButton

from app.icons import ai_icon
from core import ai
from core.i18n import LANGUAGES, language, tr


class AiMixin:
    _auto_paste = None       # AutoPaste, made on first use

    def _build_ai_menu(self, mb) -> None:
        self.ai_menu = mb.addMenu(tr("menu.ai"))
        self.ai_actions = {t: self._act(tr(f"act.ai_{t}"), lambda _=False, k=t: self.ask_ai(k)) for t in ai.TASKS}
        self.a_ai_options = self._act(tr("act.ai_options"), lambda: self.ask_ai(None))
        self.a_ai_services = self._act(tr("act.ai_services"), lambda: self.manage_ai_services())
        for a in (*self.ai_actions.values(), self.a_ai_options):
            self.ai_menu.addAction(a)
            self.doc_actions.append(a)
        self.ai_menu.addSeparator()
        self.ai_service_menu = self.ai_menu.addMenu(tr("menu.ai_service"))
        self.ai_service_menu.aboutToShow.connect(self._fill_ai_services)
        self.ai_menu.addAction(self.a_ai_services)
        self.a_ai_autopaste = self._act(tr("act.ai_autopaste"), self._set_ai_autopaste, checkable=True)
        self.a_ai_autopaste.setChecked(self.settings.ai_autopaste())
        self.ai_menu.addAction(self.a_ai_autopaste)

    def _add_ai_button(self, tb) -> None:
        self.ai_button = QToolButton(self)
        self.ai_button.setIcon(ai_icon())
        self.ai_button.setToolTip(tr("ai.title"))
        self.ai_button.setMenu(self.ai_menu)
        self.ai_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.ai_button.setObjectName("ai_button")
        tb.addSeparator()
        tb.addWidget(self.ai_button)

    def _add_ai_context(self, m: QMenu) -> None:
        """Page context menu: the tasks for the selected text and the service they use."""
        if self.view is not None and self.view.has_selection():
            m.addSeparator()
            sub = m.addMenu(tr("ai.title"))
            sub.addActions(list(self.ai_actions.values()))
            sub.addSeparator()
            sub.addMenu(self.ai_service_menu)

    # --- pasting in the browser ---
    def _set_ai_autopaste(self, on: bool) -> None:
        self.settings.set_ai_autopaste(on)
        if not on and self._auto_paste is not None:
            self._auto_paste.cancel()

    def _build_paste(self) -> None:
        from app.auto_paste import AutoPaste
        self._auto_paste = AutoPaste(self)
        self._auto_paste.finished.connect(lambda ok: None if ok else self._say_paste(self._paste_manual))

    def _say_paste(self, text: str) -> None:
        """The user has to paste: the window's usual notice, no window over the browser (the user's choice)."""
        self.statusBar().showMessage(text, 30000)

    def _paste_in_browser(self, spec: dict, attached: bool) -> None:
        """Press Ctrl+V in the browser once the site is open (if allowed), else say that the user has to."""
        self._paste_manual = tr("ai.file_copied" if attached else "ai.copied", service=spec["service"])
        if attached or not self.settings.ai_autopaste():               # attached: the file has to come first
            self._say_paste(self._paste_manual)
            return
        self._auto_paste.start(spec["service"], spec["url"], QApplication.clipboard().ownsClipboard)

    # --- services ---
    def _ai_service(self) -> tuple[str, str]:
        """The last used service, else the first of the list."""
        services = self.settings.ai_services()
        name = self.settings.ai().get("service")
        return next((s for s in services if s[0] == name), services[0])

    def _fill_ai_services(self) -> None:
        self.ai_service_menu.clear()
        group = QActionGroup(self.ai_service_menu)
        current = self._ai_service()[0]
        for name, _url in self.settings.ai_services():
            a = self.ai_service_menu.addAction(name.replace("&", "&&"))
            a.setCheckable(True)
            a.setChecked(name == current)
            a.triggered.connect(lambda _=False, n=name: self.settings.set_ai(dict(self.settings.ai(), service=n)))
            group.addAction(a)

    def ask_ai_services(self, services, parent=None):
        from ui.dialogs.ai_dialog import ServicesDialog
        dlg = ServicesDialog(parent or self, services)
        return dlg.services() if dlg.exec() == QDialog.DialogCode.Accepted else None

    def manage_ai_services(self, parent=None) -> list[tuple[str, str]]:
        services = self.ask_ai_services(self.settings.ai_services(), parent)
        if services:
            self.settings.set_ai_services(services)
        return self.settings.ai_services()

    # --- asking ---
    def run_ai_dialog(self, dlg) -> dict | None:
        return dlg.spec() if dlg.exec() == QDialog.DialogCode.Accepted else None

    def ask_ai(self, task: str | None = None) -> bool:
        """task None: the dialog with the last task ("Options...")."""
        view = self.view
        if view is None:
            return False
        doc, saved = view.document(), self.settings.ai()
        selection = view.selected_text().strip()
        texts: dict[int, str] = {}

        def page_text(i: int) -> str:
            if i not in texts:
                texts[i] = doc.page_text(i)
            return texts[i]

        done = saved.get("done") if isinstance(saved.get("done"), list) else []
        if task != ai.ASK and task in done and selection and len(selection) <= ai.LONG:
            name, url = self._ai_service()
            lang = saved.get("translate_lang" if task == ai.TRANSLATE else "lang")
            spec = {"task": task, "service": name, "url": url, "scope": "selection", "pages": [], "question": "",
                    "lang": lang if lang in LANGUAGES else language()}
        else:
            from core.page_ops import parse_range
            from ui.dialogs.ai_dialog import AiDialog
            dlg = AiDialog(self, task or saved.get("task", ai.SUMMARY), self.settings.ai_services(), saved,
                           doc.page_count, view.page(), self._thumb_selection(), selection, page_text,
                           lambda t: parse_range(t, doc.page_count), lambda: self.manage_ai_services(dlg),
                           doc.modified)
            spec = self.run_ai_dialog(dlg)
            dlg.done(0)              # stops its counting timer even if exec() never ran (tests)
            dlg.deleteLater()
            if spec is None:
                return False
            task = spec["task"]
            saved = dict(saved, task=task, service=spec["service"], done=sorted({*done, task}))
            saved["translate_lang" if task == ai.TRANSLATE else "lang"] = spec["lang"]
            self.settings.set_ai(saved)
        if self._auto_paste is None:
            self._build_paste()
        self._auto_paste.cancel()               # an earlier request that is still waiting for its site
        attached = spec["scope"] == "file"
        paged = spec["scope"] not in ("file", "selection")
        text = ai.join_pages((i, page_text(i)) for i in spec["pages"]) if paged else selection
        QApplication.clipboard().setText(ai.build_prompt(spec["task"], spec["lang"], text, spec["question"],
                                                         paged, attached))
        if not self.open_ai_site(spec["url"]):
            QMessageBox.warning(self, tr("ai.title"), tr("ai.open_failed", url=spec["url"]))
            return False
        if attached:
            self.reveal_file(doc.path)
        self._paste_in_browser(spec, attached)
        return True

    def open_ai_site(self, url: str) -> bool:
        return QDesktopServices.openUrl(QUrl(url))

    def reveal_file(self, path: str) -> None:
        """Show the file selected in Explorer, ready to be dragged into the browser."""
        # one string: explorer wants the quotes around the path only, which a list would put around /select too
        subprocess.Popen(f'explorer /select,"{os.path.normpath(os.path.abspath(path))}"')
