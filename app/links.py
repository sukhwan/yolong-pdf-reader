"""LinkMixin for MainWindow (session 19): follow a link clicked on a page.

Links to a page of the document scroll there. Web and mail links show the full address first and open in the default
browser / mail program only after a yes (the app itself makes no connection). Links that start a program or open
another file are not followed (core.links).
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox

from core.i18n import tr

SHOWN = 400      # longer addresses are cut in the question (the site is named separately)


class LinkMixin:
    def _connect_links(self, view) -> None:
        view.linkClicked.connect(lambda page, link, v=view: v is self.view and self.follow_link(page, link))

    def follow_link(self, page: int, link) -> bool:
        from core import links
        t = self.doc.link_target(page, link)
        if t.kind == links.PAGE:
            self.view.show_point(t.page, t.point)
            return True
        if t.kind == links.WEB:
            return self.ask_open_link(t.address) and self.open_link(t.address)
        self.statusBar().showMessage(tr("status.link_gone" if t.kind == links.GONE else "status.link_blocked"), 5000)
        return False

    def link_question(self, address: str) -> QMessageBox:
        from core import links
        B = QMessageBox.StandardButton
        shown = address if len(address) <= SHOWN else address[:SHOWN] + "…"
        site = links.host(address)
        text = (tr("msg.open_link", url=shown, site=site) if site else tr("msg.open_mail", url=shown))
        box = QMessageBox(QMessageBox.Icon.Question, self.windowTitle(), text, B.Open | B.Cancel, self)
        box.setTextFormat(Qt.TextFormat.PlainText)      # the address comes from the file
        box.setDefaultButton(B.Open)
        box.button(B.Open).setText(tr("btn.open_link"))
        box.button(B.Cancel).setText(tr("btn.cancel"))
        return box

    def ask_open_link(self, address: str) -> bool:
        """Open this address? Replaced in tests."""
        return self.link_question(address).exec() == QMessageBox.StandardButton.Open

    def open_link(self, address: str) -> bool:
        """Hand the address to Windows (default browser / mail program). Replaced in tests."""
        return QDesktopServices.openUrl(QUrl(address))
