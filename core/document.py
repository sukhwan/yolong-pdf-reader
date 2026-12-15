"""PDF document wrapper (UI-independent).

Importing PyMuPDF takes a few hundred ms, so the UI imports this module lazily.
"""
from __future__ import annotations

import os
import tempfile
import threading
from dataclasses import dataclass

import pymupdf

from core import annotations, forms, hwp, links, pubsec, signatures
from core.annotations import (WATERMARKS, AnnotCmd, FileEdit, Highlight, ImageStamp, ImageWatermark, PagesAnnotCmd, TextNote,
                              Watermark)
from core.formats import IMAGE_EXTS
from core.i18n import tr
from core.page_ops import (Command, DeleteCmd, History, InsertCmd, MoveCmd, PageRef, RotateCmd,
                           blank_page, identity)

CONTEXT_CHARS = 40      # search result list: characters of context kept on each side of a hit


class DocumentError(Exception):
    """Raised when a file cannot be opened."""


class CertificateRequired(DocumentError):
    """The file is encrypted for certificates (core.pubsec): open it again with PdfDocument(path, key)."""


@dataclass(frozen=True)
class RenderedPage:
    """RGB888 pixel buffer. The UI side wraps it in a QImage."""
    width: int
    height: int
    stride: int
    samples: bytes


class PdfDocument(forms.FormsMixin):
    """A PDF plus its edits. Sources: 0 = this file, 1+ = PDFs inserted by merging (see core.page_ops).

    _sources is an immutable tuple of (path, password) swapped as a whole, so reopen() can read it from
    another thread; _docs holds this object's own open handles (index = source id). For a file encrypted
    for certificates the "password" is the pubsec.Key that decrypts it."""

    def __init__(self, path: str, key: pubsec.Key | None = None):
        self.path = os.path.abspath(path)
        self._docs = [self._open(self.path, key)]
        self._sources: tuple[tuple[str, str | pubsec.Key | None], ...] = ((self.path, key),)
        self._sizes: dict[tuple[int, int], tuple[float, float]] = {}   # (source, page) -> size
        self._words: dict[tuple[int, int], list] = {}   # (source, page) -> annotations.page_chars()
        self._file_annots: dict[tuple[int, int], list] = {}   # (source, page) -> annotations in the file
        self._links: dict[tuple[int, int], list] = {}         # (source, page) -> links of the page
        self._forms: dict[tuple[int, int], list] = {}         # (source, page) -> form fields (core.forms)
        # Edit result = page list (immutable tuple, swapped as a whole, so other threads can read it safely)
        # (reopen reads it from another thread, so it is built up front on the UI thread)
        self._refs: tuple[PageRef, ...] | None = (
            None if self._doc.needs_pass else identity(self._doc.page_count))
        self.history = History()

    @property
    def _doc(self):
        return self._docs[0]

    @property
    def _password(self) -> str | pubsec.Key | None:
        return self._sources[0][1]

    @property
    def attachments_locked(self) -> bool:
        """The file's attachments alone are encrypted for certificates (the pages are not): attachment_data()
        needs a key, and the file can't be saved (re-encrypting only the attachments is not supported)."""
        return bool(getattr(self._doc, "_yolong_locked", False))

    def attachments(self) -> list[tuple[str, int]]:
        """(name, size in bytes or -1 if unknown) of the file's attachments (embedded files)."""
        out = []
        try:
            for name in self._doc.embfile_names():
                info = self._doc.embfile_info(name)
                size = info.get("size", -1)
                out.append((name, size if isinstance(size, int) else -1))
        except Exception:
            pass
        return out

    def attachment_data(self, name: str, key: pubsec.Key | None = None) -> bytes:
        """The content of attachment name. Locked attachments (attachments_locked) need key: without one, or with
        a key that is not a recipient, CertificateRequired is raised."""
        if not self.attachments_locked:
            try:
                return self._doc.embfile_get(name)
            except Exception as e:
                key = key or self.cert_key   # e.g. a /Crypt filter MuPDF can't read: pyHanko can
                if key is None:
                    raise DocumentError(str(e)) from e
        if key is None:
            raise CertificateRequired(tr("cert.required"))
        try:
            return pubsec.attachment(self.path, name, key)
        except pubsec.CertError as e:
            raise CertificateRequired(str(e)) from None

    @property
    def cert_key(self) -> pubsec.Key | None:
        """The certificate key the file was opened with (certificate security), else None."""
        pw = self._password
        return pw if isinstance(pw, pubsec.Key) else None

    @property
    def has_password(self) -> bool:
        """True if the file needed a password to open (the one entered is kept for reopen() and saving)."""
        return bool(self._password)

    def signed(self) -> bool:
        """True if the file holds an electronic signature that save() would break (core.signatures)."""
        return not self.converted and signatures.has_signature(self._doc, self.path)

    @property
    def converted(self) -> bool:
        """True if the file is not a PDF (e.g. .hwpx) and is shown through an in-memory PDF copy.
        Saving must then go to a new .pdf file: writing back would replace the original with a PDF."""
        return os.path.splitext(self.path)[1].lower() != ".pdf"

    @staticmethod
    def _open(path: str, password: str | pubsec.Key | None = None):
        if isinstance(password, pubsec.Key):
            return _open_pubsec(path, password)
        try:
            if os.path.splitext(path)[1].lower() == ".hwp":
                doc = _as_pdf(path, lambda: _open_hwp(path))
            else:
                doc = pymupdf.open(path)
                if not doc.is_pdf:
                    doc = _as_pdf(path, doc)
        except hwp.HwpError as e:
            raise DocumentError(str(e)) from None
        except Exception as e:  # FileNotFoundError, FileDataError, etc.
            if pubsec.is_pubsec(path):          # MuPDF can't open certificate security
                doc = _open_locked(path)        # only the attachments encrypted: no key needed to read it
                if doc is not None:
                    return doc
                raise CertificateRequired(tr("cert.required")) from None
            raise DocumentError(str(e)) from e
        if doc.needs_pass and password is None and pubsec.is_pubsec(path):   # first open only (no reopen scan)
            doc.close()
            raise CertificateRequired(tr("cert.required"))
        if doc.needs_pass and password is not None:
            doc.authenticate(password)
        return doc

    # --- Password ---
    @property
    def needs_password(self) -> bool:
        return bool(self._doc.is_encrypted)

    def authenticate(self, password: str) -> bool:
        ok = bool(self._doc.authenticate(password))
        if ok:
            self._sources = ((self.path, password),) + self._sources[1:]
            self._refs = identity(self._doc.page_count)
        return ok

    def reopen(self) -> "PdfDocument":
        """A fresh copy of the same files (for use on another thread; document objects must not be shared across threads).

        The edits (page list) and inserted source files are passed along too -> the copy draws the edited result."""
        refs, sources = self.pages, self._sources
        other = PdfDocument(self.path, self.cert_key)
        if other.needs_password and sources[0][1] is not None:
            other.authenticate(sources[0][1])
        for path, pw in sources[1:]:
            other._docs.append(self._open(path, pw))
        other._sources = sources
        other._refs = refs
        return other

    # --- Source files (merging) ---
    def add_source(self, other: "PdfDocument") -> int:
        """Adopt an opened (and authenticated) document as a source; returns its source id.

        The same file is added only once; other is closed if its file is already a source."""
        key = os.path.normcase(other.path)
        for i, (path, _) in enumerate(self._sources):
            if os.path.normcase(path) == key:
                other.close()
                return i
        self._docs.append(other._doc)
        self._sources = self._sources + ((other.path, other._password),)
        return len(self._docs) - 1

    def source_paths(self) -> list[str]:
        return [p for p, _ in self._sources]

    def insert_documents(self, others, at: int) -> list[int]:
        """Insert every page of the opened documents others (in order) before page at, as one undoable step."""
        items = []
        for other in others:
            n = other._doc.page_count
            sid = self.add_source(other)
            items += [PageRef(i, 0, sid) for i in range(n)]
        return self.execute(InsertCmd(at, items))

    def insert_blank(self, at: int, size: tuple[float, float]) -> list[int]:
        """Insert a blank page of size (display width, height) before page at."""
        return self.execute(InsertCmd(at, [blank_page(*size)], "cmd.insert_blank"))

    # --- Page list and editing ---
    @property
    def pages(self) -> tuple[PageRef, ...]:
        if self._refs is None:
            self._refs = identity(self._doc.page_count)
        return self._refs

    def _run(self, cmd: Command, undo: bool = False) -> list[int]:
        refs = list(self.pages)
        sel = cmd.undo(refs) if undo else cmd.apply(refs)
        self._refs = tuple(refs)
        return sel

    def execute(self, cmd: Command) -> list[int]:
        """Run a command and record it. Returns the pages to select. Raises ValueError on failure (list unchanged)."""
        sel = self._run(cmd)
        self.history.push(cmd)
        return sel

    def rotate(self, pages, degrees: int) -> list[int]:
        return self.execute(RotateCmd(pages, degrees))

    def delete(self, pages) -> list[int]:
        return self.execute(DeleteCmd(pages))

    def move(self, pages, to: int) -> list[int] | None:
        cmd = MoveCmd(pages, to)
        return None if cmd.is_noop else self.execute(cmd)

    def undo(self) -> list[int] | None:
        cmd = self.history.take_undo()
        return None if cmd is None else self._run(cmd, undo=True)

    def redo(self) -> list[int] | None:
        cmd = self.history.take_redo()
        return None if cmd is None else self._run(cmd)

    @property
    def modified(self) -> bool:
        return self.history.modified

    # --- Saving ---
    def _build(self, refs) -> "pymupdf.Document":
        """A new PDF made of refs (pages of any source and blank pages), edits applied, outline of source 0 kept."""
        out = pymupdf.open()
        i = 0
        while i < len(refs):
            r = refs[i]
            if r.blank:
                out.new_page(width=r.size[0], height=r.size[1])
                i += 1
                continue
            j = i + 1      # one insert_pdf call per run of consecutive pages of one source
            while (j < len(refs) and refs[j].source == r.source
                   and refs[j].src == refs[j - 1].src + 1):
                j += 1
            out.insert_pdf(self._docs[r.source], from_page=r.src, to_page=refs[j - 1].src, widgets=False)
            i = j
        forms.copy_fields(out, [(k, self._docs[r.source], r.src) for k, r in enumerate(refs) if not r.blank])
        self._restore_links(out, refs)
        for k, r in enumerate(refs):
            if r.rot:
                page = out.load_page(k)
                page.set_rotation((page.rotation + r.rot) % 360)
        _add_annots(out, refs)
        try:
            out.set_metadata(self._doc.metadata or {})
            out.set_toc(self._toc_for(refs))
        except Exception:
            pass
        return out

    def _restore_links(self, out, refs) -> None:
        """insert_pdf keeps a link to another page only if that page is in the same call (_build makes one per run
        of consecutive pages): add the links between runs again. Links to pages left out stay dropped.
        Rect and target are written in PDF coordinates: insert_link() is wrong for pages with /Rotate."""
        pos: dict[tuple[int, int], int] = {}
        for k, r in enumerate(refs):
            if not r.blank:
                pos.setdefault((r.source, r.src), k)
        for k, r in enumerate(refs):
            if r.blank:
                continue
            source = self._docs[r.source]
            src_page = source.load_page(r.src)
            wanted = [l for l in src_page.get_links()
                      if l["kind"] in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED)
                      and (r.source, _page_no(l)) in pos]
            if not wanted:
                continue
            page = out.load_page(k)
            have = [l["from"] for l in page.get_links()]
            for l in wanted:
                box = l["from"]
                if any(max(abs(a - b) for a, b in zip(box, h)) < 0.5 for h in have):
                    continue
                no = _page_no(l)
                to = l.get("to")
                to = pymupdf.Point(to) if isinstance(to, (tuple, list, pymupdf.Point)) else pymupdf.Point(0, 0)
                if l["kind"] == pymupdf.LINK_GOTO:       # displayed coordinates; named targets come in PDF ones
                    to = to * _to_pdf(source.load_page(no))
                known = {x[0] for x in page.annot_xrefs()}
                page.insert_link({"kind": pymupdf.LINK_GOTO, "from": box, "page": pos[r.source, no],
                                  "to": pymupdf.Point(0, 0)})
                raw = box * _to_pdf(src_page)
                for xref in {x[0] for x in page.annot_xrefs()} - known:
                    out.xref_set_key(xref, "Rect", f"[{raw.x0:g} {raw.y0:g} {raw.x1:g} {raw.y1:g}]")
                    out.xref_set_key(xref, "A", f"<</S/GoTo/D[{out.page_xref(pos[r.source, no])} 0 R"
                                                f"/XYZ {to.x:g} {to.y:g} {l.get('zoom') or 0:g}]>>")

    def _toc_for(self, refs) -> list[list]:
        pos = _first_positions(refs)
        toc, prev = [], 0
        for lvl, title, page, *_ in self._doc.get_toc(simple=True):
            p = pos.get(page - 1)
            if p is not None:
                prev = min(lvl, prev + 1)    # dropped parents must not leave level gaps
                toc.append([prev, title, p + 1])
        return toc

    def _write_temp(self, out, target: str, **kw) -> str:
        fd, tmp = tempfile.mkstemp(suffix=".tmp", prefix="~yolong", dir=os.path.dirname(target))
        os.close(fd)
        try:
            out.save(tmp, garbage=1, deflate=True, **kw)
        except Exception:
            _remove(tmp)
            raise
        return tmp

    def save(self, path: str | None = None, password: str | None = None, run=None) -> None:
        """Save the edits to path (default: the original file) and reopen that file.

        password: None keeps the file's protection as it is; "" saves without a password; any other text encrypts
        with AES-256 and that password (as both user and owner password: whoever opens it may do everything).

        Writes everything to a temp file in the same folder, then swaps it in with os.replace (the original survives a failure).
        Without merged/blank pages the source is edited with select() + set_rotation (encryption kept);
        otherwise a new PDF is built (_build) and, if the original was encrypted, encrypted with the entered password.
        Windows cannot replace an open file, so this document's handles on target are closed here, but
        reopen() copies (render worker, search) must be closed by the caller first.
        After saving, page numbers refer to the new file, so the undo history is cleared.
        Certificate security is kept by encrypting the written file again with pyHanko (slow for big files):
        run(fn) may run that step on another thread (the UI passes a busy dialog); it touches no document."""
        target = os.path.abspath(path or self.path)
        if self.attachments_locked:
            raise DocumentError(tr("err.save_locked_attach"))
        refs = self.pages
        try:
            if all(r.source == 0 for r in refs):
                out = self._open(self.path, self._password or "")
                order = [r.src for r in refs]
                if order != list(range(out.page_count)):
                    forms.select_pages(out, order)     # the outline is cleaned up as well
                for i, r in enumerate(refs):
                    if r.rot:
                        page = out.load_page(i)
                        page.set_rotation((page.rotation + r.rot) % 360)
                _add_annots(out, refs)
                kw = {"encryption": pymupdf.PDF_ENCRYPT_KEEP}
            else:
                out = self._build(refs)
                kw = _encryption(self._password)
            if password is not None:
                kw = _encryption(password)
            elif self.cert_key:       # plain temp file (the in-memory copy has an empty-password /Encrypt)
                kw = _encryption(None)
            try:
                tmp = self._write_temp(out, target, **kw)
            finally:
                out.close()
            if password is None and self.cert_key:     # keep the certificate security (same recipients)
                key, source = self.cert_key, self.path
                try:
                    (run or (lambda fn: fn()))(lambda: pubsec.encrypt_like(tmp, key, source))
                except Exception:
                    _remove(tmp)
                    raise
        except DocumentError:
            raise
        except Exception as e:
            raise DocumentError(str(e)) from e
        key = os.path.normcase(target)
        hit = [i for i, (p, _) in enumerate(self._sources) if os.path.normcase(p) == key]
        for i in hit:
            self._docs[i].close()
        try:
            os.replace(tmp, target)
        except OSError as e:
            _remove(tmp)
            for i in hit:               # original intact -> keep the edit state
                self._docs[i] = _open_retry(*self._sources[i])
            raise DocumentError(str(e)) from e
        pw = self._password if password is None else (password or None)
        new = _open_retry(target, pw)   # before closing anything else: a failure leaves the other handles usable
        for i, d in enumerate(self._docs):
            if i not in hit:
                d.close()
        self.path = target
        self._docs = [new]
        self._sources = ((target, pw),)
        self._sizes.clear()
        self._words.clear()
        self._file_annots.clear()
        self._links.clear()
        self._forms.clear()
        self._refs = identity(self._doc.page_count)
        self.history.clear()

    def export_pages(self, pages, path: str) -> None:
        """Save pages (0-based, in document order, edits applied) as a new unencrypted PDF. The document is unchanged."""
        target = os.path.abspath(path)
        if os.path.normcase(target) in {os.path.normcase(p) for p, _ in self._sources}:
            raise DocumentError(tr("err.export_open_file"))
        tmp = None
        try:
            out = self.build(pages)
            try:
                tmp = self._write_temp(out, target)
            finally:
                out.close()
            os.replace(tmp, target)
        except Exception as e:
            if tmp:
                _remove(tmp)          # e.g. target is open in another program
            raise DocumentError(str(e)) from e

    def export_encrypted(self, path: str, certs: list, own=None, run=None, **perms) -> None:
        """Save every page (edits applied) as a new PDF encrypted with AES-256 for recipients' certificates
        (pubsec.encrypt_for: certs with the permissions perms, own with all). The document is unchanged (its
        tab keeps showing this file), like export_pages; open files can't be the target. run(fn) may run the
        pure-Python encryption on another thread (it touches no document)."""
        target = os.path.abspath(path)
        if os.path.normcase(target) in {os.path.normcase(p) for p, _ in self._sources}:
            raise DocumentError(tr("err.export_open_file"))
        tmp = None
        try:
            out = self.build()
            try:
                tmp = self._write_temp(out, target, **_encryption(None))
            finally:
                out.close()
            (run or (lambda fn: fn()))(lambda: pubsec.encrypt_for(tmp, certs, own, **perms))
            os.replace(tmp, target)
        except Exception as e:
            if tmp:
                _remove(tmp)
            if isinstance(e, DocumentError):
                raise
            raise DocumentError(str(e)) from e

    def build(self, pages=None) -> "pymupdf.Document":
        """A new in-memory PDF of pages (0-based, document order; default all) with every edit applied
        (rotation, blank pages, highlights, notes as content). The caller closes it. Used by export and conversion."""
        refs = self.pages
        idx = range(len(refs)) if pages is None else sorted(set(pages))
        picked = [refs[i] for i in idx if 0 <= i < len(refs)]
        if not picked:
            raise DocumentError(tr("err.no_target"))
        try:
            return self._build(picked)
        except Exception as e:   # a bare MuPDF error would escape the UI's DocumentError handling silently
            raise DocumentError(str(e)) from e

    # --- Info ---
    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    def page_size(self, index: int) -> tuple[float, float]:
        """Page size (points, rotation applied). Loads the page, so it is cached by source page number."""
        ref = self.pages[index]
        if ref.blank:
            size = ref.size
        else:
            size = self._sizes.get((ref.source, ref.src))
            if size is None:
                r = self._docs[ref.source].load_page(ref.src).rect
                size = self._sizes[(ref.source, ref.src)] = (r.width, r.height)
        return size[::-1] if ref.rot in (90, 270) else size

    def page_sizes(self) -> list[tuple[float, float]]:
        """All page sizes (1000 pages ~ 30 ms)."""
        return [self.page_size(i) for i in range(self.page_count)]

    def outline(self) -> list[tuple[int, str, int]]:
        """Outline of the document itself (inserted files add none): (level 1+, title, page from 0 or -1)."""
        try:
            toc = self._doc.get_toc(simple=True)
        except Exception:
            return []
        pos = _first_positions(self.pages)
        return [(lvl, title, pos.get(page - 1, -1)) for lvl, title, page, *_ in toc]

    # --- Text ---
    def search_page(self, index: int, text: str) -> list[tuple[float, float, float, float]]:
        """Positions of text on a page (points, display coordinates with rotation applied). Case-insensitive."""
        ref = self.pages[index]
        if ref.blank:
            return []
        page = self._docs[ref.source].load_page(ref.src)
        m = _display_matrix(page, ref.rot)
        return [tuple(r * m) for r in page.search_for(text)]

    def search_page_context(self, index: int, text: str, reach: int = CONTEXT_CHARS):
        """Like search_page, with the text around each hit for the result list:
        [(rect, before, hit, after)]. The context is the rest of the hit's line, at most reach characters.
        Built from the word list (extracted in C); a word the hit cuts through is split at estimated character
        positions (its width shared evenly), close enough for a snippet. get_textbox() and rawdict were tried:
        both loop over characters in Python, which held the interpreter lock and froze the UI during a
        background search of a large file."""
        ref = self.pages[index]
        if ref.blank:
            return []
        page = self._docs[ref.source].load_page(ref.src)
        tp = page.get_textpage()           # one text extraction for the search and every snippet
        hits = page.search_for(text, textpage=tp)
        if not hits:
            return []
        words = tp.extractWORDS()          # (x0, y0, x1, y1, word, block, line, n), in reading order
        m = _display_matrix(page, ref.rot)
        out = []
        for r in hits:
            cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
            w0 = next((w for w in words if w[0] <= cx <= w[2] and w[1] <= cy <= w[3]), None)
            line = [w for w in words if w[5] == w0[5] and w[6] == w0[6]] if w0 else []
            parts = ["", "", ""]
            for k, w in enumerate(line):
                if k:
                    parts[0 if w[0] <= r.x0 else (2 if w[0] >= r.x1 else 1)] += " "
                if w[2] <= r.x0 or w[0] >= r.x1:      # wholly before / after the hit
                    parts[0 if w[2] <= r.x0 else 2] += w[4]
                    continue
                step = (w[2] - w[0]) / max(1, len(w[4]))
                for i, ch in enumerate(w[4]):
                    x = w[0] + step * (i + 0.5)
                    parts[0 if x < r.x0 else (2 if x > r.x1 else 1)] += ch
            before, hit, after = parts
            out.append((tuple(r * m), before[-reach:], hit.strip() or text, after[:reach]))
        return out

    def page_text(self, index: int) -> str:
        ref = self.pages[index]
        return "" if ref.blank else self._docs[ref.source].load_page(ref.src).get_text()

    # --- Highlights (coordinates: display points of page index; stored unrotated, see core.annotations) ---
    def _page_words(self, ref):
        key = (ref.source, ref.src)
        words = self._words.get(key)
        if words is None:
            page = self._docs[ref.source].load_page(ref.src)
            words = self._words[key] = annotations.page_chars(page)
        return words

    def _matrix(self, ref):
        """Unrotated source coordinates -> display points (blank pages included)."""
        if ref.blank:
            return _rot_shift(pymupdf.Identity, pymupdf.Rect(0, 0, *ref.size), ref.rot)
        return _display_matrix(self._docs[ref.source].load_page(ref.src), ref.rot)

    def _rotation(self, ref) -> int:
        """Total display rotation of a page (its own /Rotate + extra rot)."""
        own = 0 if ref.blank else self._docs[ref.source].load_page(ref.src).rotation
        return (own + ref.rot) % 360

    def _to_source(self, ref, pts):
        inv = ~self._matrix(ref)
        return [tuple(pymupdf.Point(p) * inv) for p in pts]

    def text_rects(self, index: int, a, b) -> tuple:
        """Line rectangles (source coordinates) of the text selected by dragging from a to b (display points)."""
        ref = self.pages[index]
        if ref.blank:
            return ()
        a, b = self._to_source(ref, (a, b))
        return annotations.select_rects(self._page_words(ref), a, b)

    def all_text_rects(self, index: int) -> list[tuple[float, float, float, float]]:
        """Display line rectangles of all the text on page index (Edit > Select All)."""
        ref = self.pages[index]
        chars = [] if ref.blank else self._page_words(ref)
        if not chars:
            return []
        mid = lambda c: ((c[0] + c[2]) / 2, (c[1] + c[3]) / 2)
        return self.display_rects(index, annotations.select_rects(chars, mid(chars[0]), mid(chars[-1])))

    def selected_text(self, index: int, a, b) -> str:
        """Text selected by dragging from a to b (display points) on page index ("" if none)."""
        ref = self.pages[index]
        if ref.blank:
            return ""
        a, b = self._to_source(ref, (a, b))
        return annotations.span_text(annotations.select_span(self._page_words(ref), a, b))

    def display_rects(self, index: int, rects) -> list[tuple[float, float, float, float]]:
        """Source coordinates -> display points of page index."""
        ref = self.pages[index]
        if not rects:
            return []
        m = self._matrix(ref)
        return [tuple(pymupdf.Rect(r) * m) for r in rects]

    def add_highlight(self, index: int, a, b, color, kind: str = annotations.HIGHLIGHT) -> list[int] | None:
        """Highlight, underline or strike out (kind) the text between a and b (display points).
        None if no text was selected."""
        rects = self.text_rects(index, a, b)
        if not rects:
            return None
        turns = ()          # a highlight fills the whole box, so only lines need the direction of the text
        if kind != annotations.HIGHLIGHT:
            ref = self.pages[index]
            turns = annotations.line_turns(self._docs[ref.source].load_page(ref.src), rects)
        annots = self.pages[index].annots + (Highlight(rects, tuple(color), kind, turns),)
        return self.execute(AnnotCmd(index, annots, f"cmd.{kind}"))

    def add_ink(self, index: int, points, color, width: float) -> list[int]:
        """Add a pen stroke through points (display points)."""
        ref = self.pages[index]
        ink = annotations.make_ink(self._to_source(ref, points), color, width)
        return self.execute(AnnotCmd(index, ref.annots + (ink,), "cmd.pen"))

    def annot_at(self, index: int, pt) -> int:
        """Index of the topmost unsaved annotation (highlight or note) under pt (display points), or -1."""
        ref = self.pages[index]
        if not ref.annots:
            return -1
        (x, y), = self._to_source(ref, (pt,))
        for k in range(len(ref.annots) - 1, -1, -1):
            if not isinstance(ref.annots[k], FileEdit) and ref.annots[k].contains(x, y):
                return k
        return -1

    def delete_annot(self, index: int, k: int) -> list[int]:
        annots = self.pages[index].annots
        if not 0 <= k < len(annots):
            raise ValueError(tr("err.no_target"))
        key = "cmd.delete_note" if isinstance(annots[k], TextNote) else \
            f"cmd.delete_{getattr(annots[k], 'kind', annotations.HIGHLIGHT)}"
        return self.execute(AnnotCmd(index, annots[:k] + annots[k + 1:], key))

    # --- Text notes (session 8; stored like highlights, see core.annotations) ---
    def add_note(self, index: int, pt, text: str, size: float, color) -> list[int] | None:
        """Add a text note whose top-left corner is pt (display points). None for empty text."""
        text = text.rstrip()
        if not text.strip():
            return None
        ref = self.pages[index]
        base = (pt[0], pt[1] + annotations.font().ascender * size)   # first baseline, display points
        (pos,) = self._to_source(ref, (base,))
        note = TextNote(pos, text, float(size), tuple(color), self._rotation(ref))
        return self.execute(AnnotCmd(index, ref.annots + (note,), "cmd.add_note"))

    def _replace_note(self, index: int, k: int, note, key: str) -> list[int]:
        annots = self.pages[index].annots
        if not (0 <= k < len(annots) and isinstance(annots[k], TextNote)):
            raise ValueError(tr("err.no_target"))
        return self.execute(AnnotCmd(index, annots[:k] + (note(annots[k]),) + annots[k + 1:], key))

    def move_note(self, index: int, k: int, dx: float, dy: float) -> list[int]:
        """Move note k by (dx, dy) display points."""
        ref = self.pages[index]
        m = self._matrix(ref)

        def moved(n):
            p = pymupdf.Point(n.pos) * m + (dx, dy)
            return n._replace(pos=tuple(p * ~m))
        return self._replace_note(index, k, moved, "cmd.move_note")

    def edit_note(self, index: int, k: int, text: str, size: float) -> list[int]:
        """Change the text and size of note k; empty text deletes it."""
        if not text.strip():
            return self.delete_annot(index, k)
        return self._replace_note(index, k, lambda n: n._replace(text=text.rstrip(), size=float(size)),
                                  "cmd.edit_note")

    # --- Stamp and signature pictures (session 19; annotations.ImageStamp in PageRef.annots) ---
    def add_stamp(self, index: int, pt, image: bytes, side: float) -> list[int]:
        """Put image (a PNG from core.stamps) on page index, centered on pt (display points) but inside the page;
        side = its longer side in points. It becomes the last annotation of the page."""
        ref = self.pages[index]
        iw, ih = annotations.image_size(image)
        pw, ph = self.page_size(index)
        scale = min(side / max(iw, ih), pw / iw, ph / ih)
        w, h = iw * scale, ih * scale
        x = min(max(pt[0], w / 2), pw - w / 2)
        y = min(max(pt[1], h / 2), ph - h / 2)
        (center,) = self._to_source(ref, ((x, y),))
        stamp = ImageStamp(tuple(center), image, (w, h), self._rotation(ref))
        return self.execute(AnnotCmd(index, ref.annots + (stamp,), "cmd.stamp"))

    def is_stamp(self, index: int, k: int) -> bool:
        return 0 <= index < len(self.pages) and 0 <= k < len(self.pages[index].annots) and isinstance(
            self.pages[index].annots[k], ImageStamp)

    def stamp_at(self, index: int, pt) -> int:
        """Index of the topmost unsaved stamp under pt (display points), or -1."""
        ref = self.pages[index]
        if not any(isinstance(a, ImageStamp) for a in ref.annots):
            return -1
        (p,) = self._to_source(ref, (pt,))
        return next((k for k in range(len(ref.annots) - 1, -1, -1)
                     if isinstance(ref.annots[k], ImageStamp) and ref.annots[k].contains(*p)), -1)

    def set_stamp_rect(self, index: int, k: int, rect, key: str = "cmd.move_stamp") -> list[int]:
        """Move or resize stamp k to rect (display points)."""
        if not self.is_stamp(index, k):
            raise ValueError(tr("err.no_target"))
        ref = self.pages[index]
        x0, y0, x1, y1 = rect
        stamp = ref.annots[k]
        size = (x1 - x0, y1 - y0)
        if (self._rotation(ref) - stamp.rotate) % 180:      # the page was turned after the stamp was added
            size = size[::-1]
        (center,) = self._to_source(ref, (((x0 + x1) / 2, (y0 + y1) / 2),))
        stamp = stamp._replace(center=tuple(center), size=size)
        return self.execute(AnnotCmd(index, ref.annots[:k] + (stamp,) + ref.annots[k + 1:], key))

    # --- Watermarks (session 14; Watermark in PageRef.annots, one per page) ---
    def make_watermark(self, index: int, text: str, size: float, color, opacity: float,
                       angle: int) -> Watermark:
        """A watermark centered on page index; size 0 = fit the page (annotations.auto_size)."""
        text = " ".join(text.split())
        if not text:
            raise ValueError(tr("wm.empty"))
        ref = self.pages[index]
        w, h = self.page_size(index)
        if not size:
            size = annotations.auto_size(text, w, h, angle)
        (center,) = self._to_source(ref, ((w / 2, h / 2),))
        return Watermark(tuple(center), text, float(size), tuple(color),
                         min(1.0, max(0.1, float(opacity))), int(angle), self._rotation(ref))

    def make_image_watermark(self, index: int, image: bytes, scale: float, opacity: float) -> ImageWatermark:
        """An image watermark centered on page index, scale (0.1..1) of the page width (and height at most)."""
        iw, ih = annotations.image_size(image)
        w, h = self.page_size(index)
        scale = min(1.0, max(0.1, float(scale)))
        dw = w * scale
        dh = dw * ih / iw
        if dh > h * scale:
            dh = h * scale
            dw = dh * iw / ih
        ref = self.pages[index]
        (center,) = self._to_source(ref, ((w / 2, h / 2),))
        return ImageWatermark(tuple(center), image, (dw, dh), min(1.0, max(0.1, float(opacity))),
                              self._rotation(ref))

    def make_any_watermark(self, index: int, spec: dict):
        """Watermark from dialog settings: kind "image" (image = bytes, scale) or text (text, size, color, angle)."""
        op = spec.get("opacity", annotations.WM_OPACITY)
        if spec.get("kind") == "image":
            return self.make_image_watermark(index, spec["image"], spec.get("scale", 0.5), op)
        return self.make_watermark(index, spec["text"], spec.get("size", 0),
                                   spec.get("color", annotations.WM_COLORS["gray"]), op,
                                   spec.get("angle", annotations.WM_ANGLE))

    def _without_watermark(self, index: int) -> tuple:
        return tuple(a for a in self.pages[index].annots if not isinstance(a, WATERMARKS))

    def add_watermark(self, pages, **spec) -> list[int]:
        """Put a watermark (make_any_watermark settings) on every page in pages, replacing an unsaved one
        there; one undo step."""
        pages = sorted(set(pages))
        if not pages:
            raise ValueError(tr("err.no_target"))
        new = {i: self._without_watermark(i) + (self.make_any_watermark(i, spec),) for i in pages}
        return self.execute(PagesAnnotCmd(new, "cmd.watermark"))

    def has_watermark(self, pages=None) -> bool:
        idx = range(len(self.pages)) if pages is None else pages
        return any(isinstance(a, WATERMARKS) for i in idx for a in self.pages[i].annots)

    def remove_watermarks(self, pages=None) -> list[int]:
        """Remove the unsaved watermarks of pages (all pages if None); one undo step."""
        idx = range(len(self.pages)) if pages is None else pages
        new = {i: self._without_watermark(i) for i in idx if self.has_watermark([i])}
        if not new:
            raise ValueError(tr("err.no_target"))
        return self.execute(PagesAnnotCmd(new, "cmd.remove_watermark"))

    def preview_watermark(self, index: int, wm, scale: float) -> RenderedPage:
        """Page index drawn with wm instead of its unsaved watermark (dialog preview; nothing changes)."""
        ref = self.pages[index]
        return self._render_copy(ref._replace(annots=self._without_watermark(index) + (wm,)), scale)

    # --- Annotations already in the file (session 8.5; FileEdit in PageRef.annots, see core.annotations) ---
    def file_annots(self, index: int) -> list:
        """FileAnnot list of page index as it is now (deleted ones left out, recolored ones with the new color)."""
        ref = self.pages[index]
        if ref.blank:
            return []
        key = (ref.source, ref.src)
        found = self._file_annots.get(key)
        if found is None:
            page = self._docs[ref.source].load_page(ref.src)
            found = self._file_annots[key] = annotations.list_file_annots(page)
        edits = annotations.file_edits(ref.annots)
        out = []
        for fa in found:
            e = edits.get(fa.idx)
            if e is None:
                out.append(fa)
            elif e.color is not None:
                out.append(fa._replace(color=e.color))
        return out

    def file_annot_at(self, index: int, pt):
        """The topmost FileAnnot under pt (display points), or None."""
        found = self.file_annots(index)
        if not found:
            return None
        (x, y), = self._to_source(self.pages[index], (pt,))
        for fa in reversed(found):
            if fa.contains(x, y):
                return fa
        return None

    def edit_file_annot(self, index: int, idx: int, color=None) -> list[int]:
        """Delete (color None) or recolor file annotation idx of page index; undoable."""
        if not any(fa.idx == idx for fa in self.file_annots(index)):
            raise ValueError(tr("err.no_target"))
        annots = self.pages[index].annots
        rest = tuple(a for a in annots if not (isinstance(a, FileEdit) and a.idx == idx))
        key = "cmd.delete_annot" if color is None else "cmd.recolor_annot"
        return self.execute(AnnotCmd(index, rest + (FileEdit(idx, None if color is None else tuple(color)),), key))

    # --- Links (session 19, core.links): read from the source pages, so they follow page edits ---
    def _turned(self, ref):
        """Source page as displayed (own /Rotate applied) -> display points (extra rotation from editing)."""
        return _rot_shift(pymupdf.Identity, self._docs[ref.source].load_page(ref.src).rect, ref.rot)

    @staticmethod
    def _page_to_pdf(page):
        return _to_pdf(page)

    def link_at(self, index: int, pt) -> "links.Link | None":
        """The topmost link under pt (display points) on page index, or None."""
        ref = self.pages[index]
        if ref.blank:
            return None
        key = (ref.source, ref.src)
        found = self._links.get(key)
        if found is None:
            found = self._links[key] = links.list_links(self._docs[ref.source].load_page(ref.src))
        if not found:
            return None
        x, y = pymupdf.Point(pt) * ~self._turned(ref)
        for link in reversed(found):
            x0, y0, x1, y1 = link.rect
            if x0 <= x <= x1 and y0 <= y <= y1:
                return link
        return None

    def link_target(self, index: int, link) -> "links.Target":
        """What link (from link_at(index, ...)) opens now: a page moved by editing is found, a deleted one is GONE."""
        if link.external:
            url = links.web_address(link.uri)
            return links.Target(links.WEB, address=url) if url else links.Target(links.BLOCKED)
        source = self.pages[index].source
        no, pt = links.resolve(self._docs[source], link.uri)
        for k, r in enumerate(self.pages):
            if no >= 0 and not r.blank and (r.source, r.src) == (source, no):
                return links.Target(links.PAGE, k, tuple(pymupdf.Point(pt) * self._turned(r)) if pt else None)
        return links.Target(links.GONE)

    def is_note(self, index: int, k: int) -> bool:
        return isinstance(self.pages[index].annots[k], TextNote)

    def note_rect(self, index: int, k: int) -> tuple[float, float, float, float]:
        """Display rectangle of annotation k (a note or stamp)."""
        ref = self.pages[index]
        return tuple(pymupdf.Rect(ref.annots[k].rect()) * self._matrix(ref))

    # --- Rendering ---
    def render(self, index: int, scale: float, max_pixels: int = 40_000_000) -> RenderedPage:
        """Render at scale (1.0 = 72 dpi). If too large, shrink to at most max_pixels."""
        w, h = self.page_size(index)
        if w * h * scale * scale > max_pixels:
            scale = (max_pixels / (w * h)) ** 0.5
        ref = self.pages[index]
        if annotations.needs_copy(ref.annots) or (ref.blank and ref.annots):    # e.g. a pen line on a blank page
            return self._render_copy(ref, scale)
        if ref.blank:
            pw, ph = max(1, round(w * scale)), max(1, round(h * scale))
            return RenderedPage(pw, ph, pw * 3, b"\xff" * (pw * 3 * ph))
        page = self._docs[ref.source].load_page(ref.src)
        # unsaved highlights are added to this in-memory page just for drawing (the file is untouched)
        made = annotations.add_to_page(page, ref.annots) if ref.annots else []
        try:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale).prerotate(ref.rot),
                                  alpha=False)
        finally:
            for a in made:
                page.delete_annot(a)
        return RenderedPage(pix.width, pix.height, pix.stride, pix.samples)

    def page_image(self, index: int, scale: float, fmt: str = "png", quality: int = 90) -> bytes:
        """The page as shown on screen (render()), encoded as "png" or "jpeg" bytes."""
        page = self.render(index, scale)
        pix = pymupdf.Pixmap(pymupdf.csRGB, page.width, page.height, page.samples, 0)
        return pix.tobytes("png") if fmt == "png" else pix.tobytes("jpeg", jpg_quality=quality)

    def _render_copy(self, ref, scale: float) -> RenderedPage:
        """Pages with notes: notes are page content, so draw on a scratch copy of the page (file untouched)."""
        tmp = pymupdf.open()
        try:
            if ref.blank:
                tmp.new_page(width=ref.size[0], height=ref.size[1])
            else:
                tmp.insert_pdf(self._docs[ref.source], from_page=ref.src, to_page=ref.src,
                               links=False, annots=True, widgets=False)
                forms.copy_fields(tmp, [(0, self._docs[ref.source], ref.src)])
            annotations.apply(tmp, [(0, ref.annots)])
            pix = tmp.load_page(0).get_pixmap(matrix=pymupdf.Matrix(scale, scale).prerotate(ref.rot),
                                              alpha=False)
            return RenderedPage(pix.width, pix.height, pix.stride, pix.samples)
        finally:
            tmp.close()

    def close(self) -> None:
        for d in self._docs:
            d.close()


_converted: dict[tuple, bytes] = {}   # (path, mtime, size) -> PDF bytes of a non-PDF file (few entries)
_converted_lock = threading.Lock()    # the UI, render and search threads all open documents


def _open_hwp(path: str) -> "pymupdf.Document":
    """A .hwp 5 file as a reflowable MuPDF document (core.hwp makes HTML of its text and tables)."""
    with open(path, "rb") as f:
        text = hwp.to_html(f.read())
    return pymupdf.open("html", text.encode("utf-8"))


def _as_pdf(path: str, doc) -> "pymupdf.Document":
    """A non-PDF document (hwpx, docx, images, ...) as an in-memory PDF, so editing, saving, annotations and
    conversion work unchanged. doc may be a function that opens it (only called when not cached). Images are scaled to fit A4 (_fit_a4). Reflowable files (hwpx: MuPDF lays out the text like HTML, no original layout)
    are laid out on A4 first instead of MuPDF's 400 x 600 default. The bytes are cached, so reopen() copies
    on other threads do not convert again."""
    st = os.stat(path)
    key = (os.path.normcase(path), st.st_mtime_ns, st.st_size)
    with _converted_lock:
        data = _converted.get(key)
    if data is None:
        if callable(doc):
            doc = doc()
        try:
            if doc.is_reflowable:
                doc.layout(width=595, height=842, fontsize=11)
            data = doc.convert_to_pdf()
            if os.path.splitext(path)[1].lower() in IMAGE_EXTS:
                data = _fit_a4(data)
        finally:
            doc.close()
        with _converted_lock:
            if key not in _converted and len(_converted) >= 4:
                _converted.pop(next(iter(_converted)))
            _converted[key] = data
    elif not callable(doc):
        doc.close()
    return pymupdf.open("pdf", data)


def _cached(path: str, tag, make) -> bytes | None:
    """make() -> bytes, cached per (file, tag) with the converted documents (reopen() copies reuse them)."""
    st = os.stat(path)
    ck = (os.path.normcase(path), st.st_mtime_ns, st.st_size, tag)
    with _converted_lock:
        if ck in _converted:
            return _converted[ck]
    data = make()
    with _converted_lock:
        if ck not in _converted and len(_converted) >= 4:
            _converted.pop(next(iter(_converted)))
        _converted[ck] = data
    return data


def _open_pubsec(path: str, key: pubsec.Key) -> "pymupdf.Document":
    """A file with certificate security, made readable for MuPDF with key (pubsec.decrypt). If MuPDF can't
    open the fast form (a variant not seen in testing), the file is decrypted the slow, plain way instead."""
    try:
        try:
            return pymupdf.open("pdf", _cached(path, key, lambda: pubsec.decrypt(path, key)))
        except (RuntimeError, pymupdf.FileDataError):
            return pymupdf.open("pdf", _cached(path, (key, "plain"), lambda: pubsec.decrypt(path, key, False)))
    except pubsec.CertError as e:
        raise CertificateRequired(str(e)) from None
    except Exception as e:
        raise DocumentError(str(e)) from e


def _open_locked(path: str):
    """A file whose attachments alone are encrypted for certificates, opened without a key (marked with
    _yolong_locked; see PdfDocument.attachments_locked), or None for any other certificate-protected file."""
    data = _cached(path, "locked", lambda: pubsec.open_locked_attachments(path))
    if data is None:
        return None
    doc = pymupdf.open("pdf", data)
    doc._yolong_locked = True
    return doc


def _encryption(password: str | pubsec.Key | None) -> dict:
    """save() keywords: AES-256 with password, or no encryption (also for a certificate key: save() encrypts
    the written file with pyHanko afterwards)."""
    if password and isinstance(password, str):
        return {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": password, "owner_pw": password}
    return {"encryption": pymupdf.PDF_ENCRYPT_NONE}


def _fit_a4(data: bytes) -> bytes:
    """Image pages scaled to fit A4 (portrait or landscape like the image), keeping the aspect ratio. MuPDF makes
    a page of the image's size at its dpi (a 4000 x 3000 photo at 72 dpi is 55 inches wide), which would dwarf
    A4 pages in the same tab or after inserting. show_pdf_page keeps the original image data (no re-encoding)."""
    src = pymupdf.open("pdf", data)
    out = pymupdf.open()
    try:
        for i, page in enumerate(src):
            w, h = page.rect.width, page.rect.height
            box_w, box_h = (595, 842) if h >= w else (842, 595)
            k = min(box_w / w, box_h / h)
            new = out.new_page(width=w * k, height=h * k)
            new.show_pdf_page(new.rect, src, i)
        return out.tobytes(garbage=3, deflate=True)
    finally:
        out.close()
        src.close()


def _open_retry(path: str, password: str | None, tries: int = 10, delay: float = 0.2):
    """PdfDocument._open, retried for a moment: right after a file is replaced, a virus scanner may hold it
    briefly, and failing here would leave the document with closed handles."""
    import time
    for k in range(tries):
        try:
            return PdfDocument._open(path, password)
        except DocumentError:
            if k == tries - 1:
                raise
            time.sleep(delay)


def _to_pdf(page) -> "pymupdf.Matrix":
    """Displayed page coordinates -> PDF coordinates (origin at the bottom left, without /Rotate). Not built from
    PyMuPDF's page matrices: those are off for rotated pages with a crop box."""
    crop = page.cropbox                                  # y counted down from the top of the media box
    left, top = crop.x0, page.mediabox.y1 - crop.y0
    right, bottom = left + crop.width, top - crop.height
    return pymupdf.Matrix(*{0: (1, 0, 0, -1, left, top), 90: (0, 1, 1, 0, left, bottom),
                            180: (-1, 0, 0, 1, right, bottom), 270: (0, -1, -1, 0, right, top)}[page.rotation])


def _page_no(link: dict) -> int:
    """Target page of a get_links() entry, -1 if it has none."""
    try:
        return int(link.get("page", -1))
    except (TypeError, ValueError):
        return -1


def _first_positions(refs) -> dict[int, int]:
    """Page of source 0 -> its first position in refs."""
    pos: dict[int, int] = {}
    for i, r in enumerate(refs):
        if r.source == 0:
            pos.setdefault(r.src, i)
    return pos


def _display_matrix(page, rot: int):
    """Unrotated source page coordinates -> display points (page rotation + extra rot, origin at (0, 0))."""
    return _rot_shift(page.rotation_matrix, page.rect, rot)


def _rot_shift(m, rect, rot: int):
    if rot:  # extra rotation from editing: after rotating, shift back to the (0,0) origin
        r = pymupdf.Matrix(rot)
        box = rect * r
        m = m * r * pymupdf.Matrix(1, 0, 0, 1, -box.x0, -box.y0)
    return m


def _add_annots(out, refs) -> None:
    annotations.apply(out, [(i, r.annots) for i, r in enumerate(refs) if r.annots])


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
