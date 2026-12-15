"""FormMixin for MainWindow (session 19.6): takes the values typed into form fields over into the document.

ui/form_tool.py does the mouse and keyboard work in the page view, core/forms.py reads and writes the fields. No
toolbar button or menu item: fields simply work with the select and hand tools, a hint says so when a form is opened.
"""
from __future__ import annotations

from core.annotations import missing_chars
from core.i18n import tr


class FormMixin:
    def _connect_forms(self, view) -> None:
        view.formFilled.connect(lambda page, idx, value, v=view: self.fill_field(page, idx, value, v))
        view.formTyped.connect(lambda v=view: v is self.view and self.a_save.setEnabled(
            v.document().modified or v.form_changed()))          # Ctrl+S with the first value still in the editor

    def _finish_input(self, *_) -> None:
        """Before any command runs: keep what is still in a field's editor."""
        if self.view is not None:
            self.view.finish_form()

    def fill_field(self, page: int, idx: int, value, view=None) -> bool:
        view = view or self.view
        doc = view.document() if view else None
        pages = doc.fill_field(page, idx, value) if doc else None
        if pages is None:
            return False
        if view is self.view:
            self._after_annot(view, pages)
        else:                                  # the tab was left with the editor open
            view.invalidate_pages(pages)
            self._update_tab_title(view)
        field = doc.form_field(page, idx)
        missing = missing_chars(field.shown) if isinstance(value, str) and field.kind in ("text", "combo") else ""
        if missing:
            self.statusBar().showMessage(tr("status.form_glyphs", chars=missing[:20]), 8000)
        return True

    def _form_hint(self, doc) -> None:
        """After opening doc: say that it can be filled in, or that it can't be."""
        if doc.has_form():
            self.statusBar().showMessage(tr("status.form_hint"), 8000)
        elif doc.xfa_only():
            self.statusBar().showMessage(tr("status.form_xfa"), 12000)
