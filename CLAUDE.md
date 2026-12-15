# Yolong PDF Reader — Working notes

A lightweight, ad-free PDF viewer for Windows. Distributed to family and friends; source published on GitHub under AGPL-3.0.
Talk with the user in **Korean**. **Everything that goes into git is in English**: code, comments, docstrings,
docs (this file, README) and commit messages. Korean and the other UI languages appear only in the translation
dictionaries (`KO` in `core/i18n.py`, `core/locales/*.py`) and in test data (e.g. Korean text search in `tests/test_search.py`).
The user is on Claude Pro → save tokens: **one step per session**, keep files small.

## Tech stack
- Python 3.14, venv `.venv` (run with `run.bat`, tests with `.venv\Scripts\python -m unittest`)
- UI: `PySide6-Essentials` (QtCore/QtGui/QtWidgets; QtPrintSupport only lazily in `app/printing.py` — no other Qt modules)
- PDF: `PyMuPDF==1.28.2` pinned (2.x pulls in heavy dependencies such as onnxruntime and numpy)
- Certificate security: `pyHanko==0.38.2` (MIT; brings cryptography, asn1crypto, certvalidator, aiohttp, tzlocal) — lazy, only for PubSec files
- Conversion: `pdf2docx==0.5.13` (MIT; brings opencv-headless, numpy, lxml, python-docx, fonttools) — lazy, optional
- Distribution: PyInstaller **one-folder** (LGPL Qt requirement) + Inno Setup 6. The user builds the exe.
  Repository: https://github.com/sukhwan/yolong-pdf-reader (modelled on `C:\ws\python\YolongViewer`). Session 14
  replaced the first repository (sukhwan/yolong-pdf) with this fresh one, starting from a single initial commit;
  the old history is kept locally in branch `old-history` and tag `old-v1.0.0`.

## Design principles
1. **Fast startup**: window within 1 second. `pymupdf` is imported only inside `core.document`; the UI imports it lazily when a file is opened.
2. Heavy libraries (conversion, OCR, ...) are **imported lazily inside functions** (pdf2docx only on the first Word conversion).
3. **No network access** (no ads, telemetry or auto-update).
4. Responsiveness first: render only visible pages + LRU cache; on zoom, scale the cached image for instant display, then debounce the real render.
5. `core/` stays **independent of the UI (Qt)** — keep it testable.
6. Font for Korean text annotations: Noto Sans KR or NanumGothic (OFL). **Do not redistribute Malgun Gothic**.
7. Ask the user before committing.

## Folder structure
```
main.py                 entry point (hands files to a running instance and exits, else shows the window first and opens files given on the command line)
app/single_instance.py  hand files to running windows: one named pipe per instance (stdlib multiprocessing.connection), JSON query/open messages
app/main_window.py      menus, toolbar, status bar, tabs (one PageView per document), open (multiple)/D&D/recent files/password
app/chrome.py           ChromeMixin for MainWindow: ☰ menu button + hidden menu bar (Alt shows it; View > Menu Bar keeps it shown), status bar off by default (messages as a notice), full screen (F11)
app/icons.py            drawn toolbar icons: view modes (`mode_icon`: continuous / single / two pages), zoom in/out (`zoom_icon`: magnifier +/-), fit width/page (`fit_icon`: page with ↔ / ↕), ☰ (`menu_icon`), slideshow / full screen (`slideshow_icon`, `fullscreen_icon`), recent files (`recent_icon`)
app/ask_ai.py           AiMixin for MainWindow (session 17): AI menu/toolbar button, copies a prompt and opens an AI web site
app/printing.py         printing (session 9): QPrintDialog, page range, renders pages to a QPrinter (lazy import)
app/annotate.py         AnnotateMixin for MainWindow: highlighter and text tools/colors, add/move/edit/delete, light refresh, page context menu
app/settings.py         QSettings wrapper (20 recent files, last page per file, window geometry, fit mode, language). Tests use Settings(ini_path)
core/document.py        PdfDocument: open, password, sources (merging), page sizes, outline, render (RGB buffer), reopen(), editing, save(), export_pages()
core/ai.py              Ask AI (session 17): default AI sites, tasks, prompt text, address check (no network)
core/links.py           links of a page (session 19): list, resolve targets, which addresses may be opened
core/stamps.py          stamp pictures (session 19): image file → upright PNG, background transparent, margin cut off
core/forms.py           form fields (session 19.6): list, fill, appearance streams, copying fields between documents; FormsMixin for PdfDocument
core/signatures.py      electronic signatures (session 19): is the file signed, so that saving would break it?
core/layout.py          row grouping and page rectangles per view mode (continuous/single/two pages)
core/page_ops.py        PageRef page list, edit commands (rotate/delete/move/insert), History (Undo/Redo, modified flag)
core/search.py          search (SearchJob thread, per-tab SearchState) and text extraction
core/hwp.py             .hwp 5 (OLE compound file) → HTML of text and tables, standard library only (session 14)
core/pubsec.py          certificate security (session 15): detect /Adobe.PubSec, load a .pfx key, decrypt/re-encrypt via pyHanko (lazy)
core/winstore.py        Windows certificate store via ctypes (session 15): certificates with a key, RSA decryption by Windows, import a .pfx
core/formats.py         IMAGE_EXTS / OPEN_EXTS (no imports, so the UI can filter drops without loading PyMuPDF)
core/i18n.py            UI string dictionaries (KO/EN) and tr("key", name=value) — Qt-free, also used by core messages
core/locales/           other UI languages (session 12.7): ja, zh_CN, zh_TW, de, fr, es, ru, mn — one STRINGS dict each, loaded lazily
core/annotations.py     Highlight, TextNote, FileEdit (in PageRef.annots), FileAnnot listing, text selection (select_rects), AnnotCmd, apply() (save/render), lazy note font
core/export/            conversion (session 10): convert() by extension; images.py (PNG/JPEG), ooxml.py (docx text, xlsx tables, zip helpers), pptx.py (page pictures), word.py (10.5: docx via pdf2docx)
ui/page_view.py         PageView: Layout → request only visible rows (+2 rows before/after) → LRU cache (192 MB)
ui/render_worker.py     background render thread (opens its own copy of the document, 'page' before 'thumb')
ui/thumbnail_panel.py   thumbnails (lazy render, max 300 loaded, multi-select, context menu, drag to reorder) / ui/outline_panel.py outline / ui/search_panel.py search tab of the side panel (Ctrl+F)
ui/attachment_panel.py  attachments tab of the side panel (session 15): list, double-click / context menu saves one
app/stamp.py            StampMixin for MainWindow (session 19): Page > Stamp or Signature Image, recent pictures
ui/stamp_tool.py        StampToolMixin for PageView: pick, move and resize a stamp with the mouse
app/forms.py            FormMixin for MainWindow (session 19.6): typed values → document, hint when a form is opened
ui/form_tool.py         FormToolMixin for PageView: tinted fields, click, Tab, editor widgets over the fields
app/capture.py          CaptureMixin for MainWindow (session 18): capture a rectangle of a page to the clipboard / a PNG
app/links.py            LinkMixin for MainWindow (session 19): follow a clicked link (page / web after a question)
app/auto_paste.py       Ask AI: sends Ctrl+V to the browser once the AI site is open (ctypes, safety checks)
ui/slideshow.py         slideshow (session 12.6): full-screen window, one fitted page at a time
ui/start_page.py        StartPage (`MainWindow.empty`, shown with no document): up to 20 recent files in a scrolling list with Clear List (click opens; missing ones grayed out) above the open/drop hint
ui/dialogs/             dialogs (password_dialog, note_dialog, protect_dialog: Save with Password, watermark_dialog,
                        cert_dialog: .pfx + password, recipients_dialog: Encrypt with Certificates,
                        identity_dialog: Create Certificate, ai_dialog: Ask AI and the list of AI sites)
resources/fonts/        NanumGothic-Regular.ttf (note font) + OFL.txt, NotoSans-Regular.ttf (fallback) + NotoSans-OFL.txt; bundle all
resources/yolong_pdf.ico app/window/installer icon, made by tools/make_icon.py: page + red "PDF" band + the bird's head cut out of resources/brand/yolong_icon_1024.png (below 48 px: compact layout, head on top, "PDF" band below)
resources/brand/       yolong_icon_1024.png: the Yolong character, also shown (128 px) in the About box (`MainWindow.about_box()`); bundled
tools/                  make_icon.py (icon), collect_licenses.py (dist-info licence files → dist licenses folder)
licenses/               GPL-3.0.txt, LGPL-3.0.txt (Qt/PySide6 LGPL texts, copied next to the exe)
build_exe.bat           PyInstaller one-folder build → "dist\Yolong PDF Reader" (+ LICENSE, notices, licenses); `ci` = no pause
build_installer.bat     Inno Setup → dist\Yolong-PDF-Reader-<APP_VERSION>-Setup.exe (installer/YolongPDF.iss)
.github/workflows/      build.yml: tests + exe + setup on every push; tag v* → GitHub Release with setup and zip
tests/                  unittest
```

### Distribution notes (session 11)
- Version = `APP_VERSION` in `app/main_window.py` (About box, setup name); the release tag `vX.Y.Z` should match it.
- `build_exe.bat` uses `.venv\Scripts\python` when it exists (`python` in CI), so PyInstaller goes into the venv
  (`pip install pyinstaller==6.22.3`, same pin as CI). Data: `resources\fonts`, `resources\yolong_pdf.ico`
  (code finds them relative to `__file__`, which is `_internal` in the frozen app). The lazy imports
  (pdf2docx, QtPrintSupport) are still found by PyInstaller's analysis. **`opencv_videoio_ffmpeg*.dll` is deleted
  after the build**: FFmpeg (LGPL, ~25 MB) is only for video I/O, never used by pdf2docx — fewer notices, smaller.
- Licences: `collect_licenses.py` copies every LICENSE/COPYING/NOTICE file of the bundled packages' dist-info as
  `<label>-<path below dist-info>` (numpy ships one per bundled library); PySide6 wheels only reference the
  commercial licence, so the LGPL/GPL texts come from `licenses/`. Python's LICENSE.txt and the OFL are copied too.
  `THIRD_PARTY_NOTICES.txt` names those files — update both when a dependency is added.
- Installer (`installer/YolongPDF.iss`, UTF-8 **with BOM** for the Korean messages, own AppId — never change it again):
  per-user or all-users without admin, Korean/English, the setup language is written to the QSettings key
  `HKCU\Software\Yolong PDF Reader\Yolong PDF Reader\language` (only if missing, and not when an earlier name's
  key already has a language: `NoPrevLanguage`), optional task "Open with" for .pdf (ProgID
  `YolongPDF.Document` + RegisteredApplications Capabilities; Windows lets only the user pick the default app).
  Uninstall removes only the Capabilities key, not `Software\Yolong PDF Reader\Yolong PDF Reader` (user settings).
  `[InstallDelete]` clears `{app}\_internal` so files dropped by a newer build don't linger.
- Name "Yolong PDF Reader" (session 13; before: "Yolong PDF"): title bar/About (`APP_NAME`), translations,
  exe `Yolong PDF Reader.exe`, folder `dist\Yolong PDF Reader` and `{autopf}\Yolong PDF Reader`, QSettings org/app
  (`main.py`, `app/settings.py`), Capabilities key, RegisteredApplications value. Setup/zip files are
  `Yolong-PDF-Reader-<ver>-…` (GitHub turns spaces in asset names into dots). Kept: the **AppId** (so it upgrades
  "Yolong PDF" in place of a second install), the ProgID (no spaces allowed), the repo and the .iss name.
  Upgrading from "Yolong PDF" (`PrevName`/`PrevExe`/`PrevCapKey` in the .iss): `UsePreviousAppDir=no` installs into
  the new folder; `[InstallDelete]` removes the old exe, the old default folder (only if it holds `Yolong PDF.exe`:
  `PrevDirIsOurs`) and the old Start menu/desktop shortcuts; `[Registry]` deletes the old Capabilities key,
  RegisteredApplications value and `Applications\Yolong PDF.exe`. Settings: `Settings()` runs `migrate()` for each
  of `OLD_NAMES` ("Yolong PDF", then "YolongPDF"; values already in the new key win, so the newest old key goes
  first), then `remove_old_key(software, name)` deletes `HKCU\Software\<name>` once nothing is left in it.
  The first, withdrawn 1.0.0 build ("YolongPDF") used AppId {11D75193-…}: setup refuses to run while that version
  is installed (`[Code]` checks its uninstall key, `OldVersion` message).

### PageView notes
- On open, `page_sizes()` reads every page size (1000 pages ≈ 30 ms). If thousands of pages get slow, estimate and correct lazily.
- Continuous/two-page: the current page comes from the scroll position (40% down the viewport). Single page: one more wheel notch at the edge → turn the page.
- Single page: one page is laid out, but the vertical scroll bar covers the whole document (`core.layout.SingleScroll`:
  bar value ↔ page + offset; each page counts at its own fitted zoom, so the range doesn't change while dragging).
  **Use `_voffset()`/`_set_voffset()`, never the bar's value, as the content offset.** Arrow/page steps and the wheel
  stop at the page's edge first; dragging between two pages shows the nearer one.
- Fit is based on the current page (row). Zoom changes keep the page under the anchor in place.
- Tabs: one PageView per tab (holds document, page, zoom, fit, view mode). One render worker per window →
  on tab switch `worker.set_document()` bumps the generation and only the current tab gets `set_active(gen)`. Inactive tabs
  stop requesting and shrink their cache to 16 MB. Toolbar/status bar react only to signals from the current tab. Thumbnails and
  outline are refilled on switch. A new tab's fit and view mode default to the last used settings.
- Search: `PdfDocument.search_page()` (rotation-aware coordinates) → `SearchJob` searches on a thread with a reopened document;
  results reach the UI via signal + job_id (stale results dropped). State lives in `PageView.search_state`, highlights in paintEvent.
  Closing the search with Esc clears the current tab's search. Text export runs synchronously on the UI thread (wait cursor).
- Search panel (session 14, like a word processor's navigation pane): the find bar above the page became the
  third side-panel tab, `ui/search_panel.py` `SearchPanel` (same API as the old bar: open/close_bar/step/set_view/
  release...). Ctrl+F → `MainWindow._show_search_panel()` shows the dock on that tab (widened to `SEARCH_WIDTH`
  280) and remembers (dock visible, tab); Esc / ✕ → `_hide_search_panel()` puts both back. The search tab is
  never saved as `side_tab`. Every hit is listed (`MAX_LIST` 1000; F3 and the page highlights still use all
  hits) as one rich-text row: page label, ≤18 characters before, the hit in bold, the rest of the line
  (`snippet()`); choosing a row (click / arrow keys) sets `SearchState.index`, F3 moves the list selection.
  `Match` carries `before/hit/after` from `PdfDocument.search_page_context()`: the word list (`extractWORDS`, C)
  of the hit's line, with a word the hit cuts through split at evenly spaced character positions.
  **Keep the UI responsive** (the big-document test caught all three): rawdict and `get_textbox()` loop over
  characters in Python on the search thread and starved the UI of the interpreter lock; PyMuPDF also keeps the
  lock during its C calls, so `SearchJob` sleeps 2 ms after every 20 ms of work (`YIELD_EVERY`; sleep(0) is
  not enough); and the list uses uniform row heights (`MAX_LINES` 2, clipped), because every Python
  `sizeHint()` call from Qt waits for that lock.
- Editing (session 5): the source PDF is never modified; only `PdfDocument.pages` (immutable tuple of PageRef(src, rot)) changes.
  Rendering uses `Matrix.prerotate(rot)`; sizes swap width/height for rot 90/270; outline and search coordinates follow the list.
  **Why**: Undo is exact (deleted pages remain in the source), and the file on disk is unchanged until saving, so
  the render worker and search thread just `reopen()` the file and receive the list (no byte serialization).
  After an edit `MainWindow._after_edit` bumps the generation with `worker.set_document(doc)` and rebuilds
  PageView `reload_document()`, thumbnails, outline and search (searches again).
- Saving: reopen the source, `select()` + `set_rotation` → write to a temp file in the same folder (keep encryption with
  `PDF_ENCRYPT_KEEP`; select cleans up the outline) → because of Windows file locking, close the copies' handles with
  `search_bar.release()` and `worker.release()`, then `os.replace`. On failure, reopen the untouched original and keep the edit state.
  After saving the undo history is cleared (page numbers now refer to the new file). The saved result matches the on-screen layout,
  so the view cache is kept.
- Merging / blank / extract (session 6): `PageRef(src, rot, source=0, size=None)`. `source` = index into
  `PdfDocument._sources` (immutable tuple of (path, password), 0 = the file itself; `_docs` holds the handles).
  Inserted files are opened with `MainWindow._open_document` (same password dialog as opening) and adopted by
  `add_source()` (same path → same id). Ids are never dropped before saving, so `InsertCmd` Undo/Redo is exact;
  `reopen()` copies open every source. Blank page = `source == BLANK (-1)` with `size` (w, h before rot) in the
  PageRef. **Why**: no content means no file is needed; keeping the size in the immutable ref means reopen copies
  and saving need no extra state (render = white buffer, text/search empty). Outline comes from source 0 only.
  Save: only source-0 pages → old `select()` path (encryption kept); otherwise `_build()` makes a new PDF
  (`insert_pdf` per run of consecutive pages, `new_page` for blanks, rotation, metadata, source-0 outline remapped)
  and, if the original was encrypted, re-encrypts with AES-256 using the entered password. Same temp file +
  `os.replace` + `release()` flow. `export_pages()` uses `_build()` on the selection (not encrypted, refuses open
  source files). Insert position: after the thumbnail selection, otherwise the end; blank page: after the target
  pages, same size as the last one. PDFs dropped on the thumbnails emit `insertFiles(paths, pos)`.
  Dialogs replaced in tests: `ask_insert_paths()`, `ask_extract_path()`.
- Highlighter (session 7): `PageRef.annots` = immutable tuple of `Highlight(rects, color)`, one rect per text line,
  in **unrotated source page coordinates** (the space of `get_text("words")` and of PDF annotation quads).
  **Why on the PageRef, not a separate map**: rotate/move/delete/insert carry the annotations for free with no
  index remapping, Undo of page edits stays exact, and `reopen()` copies receive them with the page list. **Why
  unrotated coordinates**: rotation never needs a coordinate change, and saving adds them as-is to the output page.
  Display <-> source uses `_display_matrix(page, rot)` (page rotation + extra rot, shifted to origin; also used by search).
  Selection: drag start/end → nearest words → every word in between (reading order), merged per line; a click on
  empty space selects nothing. Rendering adds the highlights as real annots to the in-memory page, renders, and
  deletes them again (preview = exact saved look; the file is untouched). Saving: `_add_annots()` after the
  rotations in both the `select()` path and `_build()` (so `export_pages()` too). After saving they are ordinary
  annots of the file (not editable by us yet). `AnnotCmd(page, annots)` replaces one page's tuple (add/delete).
  UI: Annotate menu + toolbar button (Ctrl+H, color drop-down, color saved in settings, choosing a color turns the
  tool on); the tool is window-wide. Right-click on a highlight → delete. Annotation edits and their Undo/Redo use
  the light refresh `_after_annot` (new worker generation, `PageView.invalidate_pages()` keeps the old image until
  the new render arrives, `ThumbnailPanel.refresh_pages()`), so the scroll position does not jump.
- Text notes (session 8): `TextNote(pos, text, size, color, rotate)` in `PageRef.annots` next to highlights.
  `pos` = baseline start of the first line in unrotated source coordinates; `rotate` = total display rotation
  (page /Rotate + rot) when written, so the text reads upright there and turns with the page afterwards (like any
  content). `rect()` comes from the font metrics (`Font.text_length`, ascender/descender, line height 1.3 x size).
  **Written as page content, not FreeText annots** (tested in 1.28.2): MuPDF's FreeText appearance for Korean uses a
  non-embedded "Batang" CID font (other viewers regenerate it from /DA = Helvetica → broken Korean) and ignores our
  font file. `insert_text(fontfile=...)` works, but embeds the whole 2 MB font, and `doc.subset_fonts()` on the
  output would also rewrite the user's own fonts; a subset font extracted back loses its cmap. So `_write_notes()`
  writes all notes on scratch pages of the same (crop box) size, subsets only the scratch document, then places each
  page with `show_pdf_page()` (≈ 25 KB per file). show_pdf_page clips to the *rotated* rect of a rotated page, so
  both pages are placed unrotated and the target's rotation is restored afterwards. Downside: once saved the text
  is ordinary content (not editable/removable, like saved highlights). Render: pages with notes are drawn from a
  scratch copy (`insert_pdf` of the one page, or `new_page` for blanks) + `annotations.apply()` — exactly the saved
  look, ~50 ms, source untouched; pages without notes keep the old fast path. Blank pages accept notes
  (`PdfDocument._matrix(ref)` handles blanks). The font loads on first use (`annotations.font()`).
  UI: Annotate menu/toolbar "Text" (Ctrl+T, color drop-down: black/red/blue/green, color and last size saved in
  settings); exclusive with the highlighter. Click on empty space → `ask_note_text()` (multi-line + size dialog,
  replaced in tests) → `add_note` (top-left at the click); click on a note → edit; drag from a note → move (dashed
  preview); right-click → edit/delete. All via `AnnotCmd` + `_after_annot`. Missing font file → `notify()`.
  **Licence (for THIRD_PARTY_NOTICES, session 11)**: NanumGothic, © 2010 NHN Corporation, SIL Open Font License 1.1
  (from Google Fonts; full text in `resources/fonts/OFL.txt`, which must ship with the app). The font may not be
  sold alone; Reserved Font Names: Nanum, NanumGothic and the other Nanum family names.
- Annotations already in the file (session 8.5): the source is still never modified. `FileEdit(idx, color)` in
  `PageRef.annots` deletes (color None) or recolors annotation `idx` of the source page, where idx = position in
  `page.annots()`. **Why the position, not the xref**: it is the same in reopen() copies, after `select()` and after
  `insert_pdf(annots=True)` (render copy and `_build()`), while xrefs change on copy. Annot rects/quads are in
  unrotated coordinates like everything else. `PdfDocument.file_annots(index)` (cached per (source, page), cleared on
  save) lists `FileAnnot(idx, kind, rects, color)` with edits applied; `file_annot_at()` hit-tests (quads for
  markup); `edit_file_annot()` replaces any earlier FileEdit of the same idx (one AnnotCmd, undoable). Render:
  pages with FileEdits use the scratch-copy path like notes (`needs_copy`); `annotations.apply()` performs the
  edits first (snapshot of `page.annots()` so deletions don't shift positions), then adds new highlights/notes.
  UI: right-click on a file annotation (when no unsaved one is hit) → delete, and for markup/shape types
  (`RECOLOR_TYPES`) a color submenu with the highlighter colors. Recoloring calls `annot.update()`, so MuPDF
  regenerates that annotation's appearance. Not done: moving or editing text of file annotations.
- Printing (session 9): **QtPrintSupport, which ships in PySide6-Essentials 6.12** (`QtPrintSupport.pyd` +
  `Qt6PrintSupport.dll`; on Windows the printer backend is built in, no plugin folder needed — it lists real printers
  and "Microsoft Print to PDF"). **Why not `os.startfile(pdf, "print")`**: depends on whatever PDF program is the
  default (may be missing or print with its own scaling), no range/copies dialog, and a temp file whose lifetime we
  can't know. **Why not raw GDI**: more code for the same result. `app.printing` is imported only inside
  `MainWindow.print_document()` (startup unchanged). Each page goes through `PdfDocument.render()` — the screen path —
  at min(printer dpi, 300), so the page list, rotation, blank pages and all unsaved annotation edits print exactly as
  shown; the image is fitted and centered on the printable area, and a page whose orientation differs from the paper
  is turned 90°. Raster (not vector) keeps it to one code path; 300 dpi is plenty for text. Rendering runs on the UI
  thread with a window-modal QProgressDialog (cancel → `printer.abort()`). Range: QPrintDialog's all / current page /
  page range (`pages_to_print()`); copies and collation are left to the driver. File › Print (Ctrl+P, StandardKey.Print).
  Tests replace `ask_print(printer, view)` and set the QPrinter to PdfFormat with an output file, so the real print
  path runs without a printer.
- Conversion (session 10): no new packages (pdf2docx would add opencv + numpy, so it moved to session 10.5).
  `core.export.convert(doc, path, pages=None, progress=None)` picks the format from the extension and returns the
  written paths ([] when cancelled). Images and pptx pictures use `PdfDocument.page_image()` (the screen render);
  docx/xlsx read text from `PdfDocument.build(pages)`, so unsaved notes are included but highlights are not.
  OOXML is written by hand with zipfile: docx = one paragraph per text block + page breaks; xlsx = one sheet per
  `find_tables()` table, or one "Text" sheet if there are none; pptx = minimal master/layout/theme, one JPEG per
  slide. Several images are named `name_001.png` by page number. UI: File › Convert, whole tab,
  `ask_convert_path(view, fmt)` (replaced in tests), progress via `MainWindow._progress()` (shared with printing).
- docx via pdf2docx (session 10.5): `core/export/word.py`, used when `pdf2docx` imports (`export.USE_PDF2DOCX`,
  tests set it False to check the text-only writer). pdf2docx 0.5.13 is **MIT** (no longer GPL), needs
  PyMuPDF>=1.26.7 (works with 1.28.2; install with `"PyMuPDF==1.28.2"` so pip keeps the pin) and adds opencv-headless
  (126 MB), numpy (56 MB), fontTools, lxml, python-docx, fire, termcolor to the venv; imported only on the first Word
  conversion (0.4 s), so startup is unchanged. Input = `build()` bytes via `Converter(stream=...)`, no temp file.
  **Runs on a worker thread**: pdf2docx's `parse_document()` analyses the whole file with no progress hook, so on
  the UI thread the window froze (hourglass). `export.prepare()` returns a `Job`; for pdf2docx the bytes are made in
  prepare() on the UI thread, so `Job.run()` touches no PdfDocument (MuPDF handles are never shared between threads)
  and `job.threaded` is True. `MainWindow._run_threaded()` starts a `threading.Thread`, the step callback only
  writes the page index / reads a cancel flag, and a `processEvents` loop moves them to and from the progress dialog
  (no Qt calls from the thread; cancel takes effect at the next page). Other formats render page by page and stay
  on the UI thread (the progress dialog keeps the window alive between pages).
  **Progress during the analysis too**: on a 280-page file the analysis alone took 3–4 minutes at 0%, which looked
  like a hang. `write_docx` calls `cv.pages.parse(_Steps(cv.fitz_doc, step))` itself (= `parse_document()`):
  `_Steps` proxies the PyMuPDF document and reports `step(i)` (or raises Cancelled) in `__getitem__`, which
  pdf2docx uses to fetch each page there; iteration/other attributes go to the real document. So a pdf2docx Job has
  `steps` = 2 x pages (`word.STEPS_PER_PAGE`; analysis 0..n-1, parsing n..2n-1) and cancel works in both phases.
  `Job.steps` is the progress maximum for every format.
  `Converter.convert()` has no progress/cancel hook, so `write_docx` runs `load_pages().parse_document()`, then each
  page's `parse()` after `step(i)` (the `parse_pages()` loop; a failing page is skipped like `ignore_page_error`),
  then `make_docx(BytesIO)`. **pdf2docx drops the text of pages with /Rotate 90 or 180**, so `upright()` redraws
  rotated pages on an upright page of the displayed size with `show_pdf_page` (unrotated pages copied unchanged).
  pdf2docx calls `logging.basicConfig(INFO)` on import → root level set to WARNING after import. Scanned pages come
  out as pictures (no `err.no_text`). Packaging and licences: see "Distribution notes (session 11)".
- Full check (session 12): scripted edge cases (crop-box offsets, /Rotate 90 sources, saving onto an inserted
  source, huge pages, encrypted files) passed; three findings. (1) Images of several pages: the save dialog only
  confirms `name.png`, so `convert_document()` asks `confirm_overwrite(paths)` (replaced in tests) when any
  `name_001.png`, ... exists, and `write_images()` renders every page to a temp file and moves them all only at the
  end (`export.write_temp()`), so a cancel or error never deletes or half-replaces existing files. (2) Saving or
  extracting onto a file that **another tab** uses as an inserted source (source id > 0) is refused up front by
  `MainWindow._warn_used_elsewhere()`. **Why refuse, not release the handle**: that tab's PageRefs point at page
  numbers of the old file, so replacing it would silently change its pages (Windows refused the replace anyway with
  a bare "WinError 5"). (3) Known limit, not fixed: a PDF with only an owner password (permission restrictions,
  opens without asking) loses its restrictions when saved through `_build()` (merged/blank pages), because the
  owner password is unknown; the `select()` path keeps them with `PDF_ENCRYPT_KEEP`.
  Closing the window during a threaded Word conversion is safe: Qt drops close events for a window blocked by
  the window-modal progress dialog, and closing that dialog cancels.
- Hangul documents (session 12.5): MuPDF 1.28 opens **.hwpx** natively, but only as reflowable text (like HTML:
  paragraphs and tables, not the original page layout; drawing-only files show blank pages). `PdfDocument._open()`
  turns every non-PDF into an in-memory PDF (`_as_pdf`: `layout()` on A4 for reflowable files, then
  `convert_to_pdf()`, bytes cached per (path, mtime, size) so reopen() copies don't convert again). **Why**: page
  editing, `select()`/`insert_pdf()` saving, annotations, notes and `build()` (docx/xlsx conversion) all require a
  PDF; before this, docx conversion of a .hwpx raised a bare RuntimeError that escaped `convert_document()`
  silently (`build()` now wraps errors in DocumentError). `PdfDocument.converted` (extension is not .pdf): Save
  becomes Save As, and the Save As name defaults to `<name>.pdf`, so the original is never overwritten with a PDF.
  **.hwp**: MuPDF detects it but returns broken page rects and cannot render it, so since session 14 `core/hwp.py`
  reads it (see ".hwp documents" below). Open/insert dialogs use `filter.open`; thumbnails accept every OPEN_EXTS.
- Select and hand tools (session 12.5): `TOOL_SELECT` (default; replaces the old "no tool") and `TOOL_HAND` join
  highlighter and text as four exclusive tools (`AnnotateMixin._set_tool`; unchecking any button falls back to
  select). Select: the drag preview of the highlighter, kept as `PageView._selection` (page, start, end, display
  rects) until the next click, tool change or `reload_document()`; `PdfDocument.selected_text()` =
  `annotations.span_text(select_span(...))` (words of a line joined by spaces, lines by newlines). Edit > Copy
  (Ctrl+C) -> `copy_selection()`; a focused QLineEdit still gets its own Ctrl+C (it overrides standard shortcuts).
  **Per character** (highlighter too): `PdfDocument._page_words()` now caches `annotations.page_chars(page)`
  (rawdict characters as (x0, y0, x1, y1, char, block, line, n), same tuple shape as get_text("words")) instead
  of words. **Why**: a line without spaces (common in Korean) is one "word", so a highlight could only take the
  whole line. `span_text()` joins characters directly (spaces are characters); `select_rects()` skips spaces so
  highlights don't cover them.
  Hand: press/move sets the scroll bars from the press position. Toolbar icons are drawn in app/annotate.py
  (`select_icon`, `hand_icon`), not taken from another product.
- Slideshow (session 12.6): View > Slideshow (F5) opens `ui.slideshow.Slideshow`, a frameless full-screen window
  on the main window's screen, from the current page. Pages go through `PdfDocument.render()` on the UI thread at
  the screen size (edits and unsaved annotations show); the next page is rendered ahead after each paint, at most
  three images kept. **Why not a PageView in single-page mode**: no toolbar/scroll/cache machinery is needed, and
  the shared render worker stays with the window's tab. Next: Right/Down/PageDown/Space/Enter, click, wheel down;
  previous: Left/Up/PageUp/Backspace, right-click, wheel up; Home/End; Esc or going past the last page ends it.
  The cursor hides after 2 s without moving. `finished(page)` -> the tab goes to the last page shown.
  The screen stays on during the show (`keep_screen_on()`, `SetThreadExecutionState`; released in `closeEvent`).
- Target pages: the thumbnail selection if the thumbnail panel is visible, otherwise the current page. Modified tabs show ` *` in
  the title; closing asks via `confirm_save()` (tests replace this method and `ask_save_path()`); its box
  (`save_question()`) relabels Qt's Save/Discard/Cancel as Windows' usual Save / Don't Save / Cancel (`btn.*` keys).
- Select All (session 15, Edit menu, Ctrl+A, `AnnotateMixin.select_all`): after a click in the thumbnail panel it selects
  every page (a thumbnail click hands the focus to the page view so arrow keys keep scrolling, so focus alone
  can't tell: `_thumbs_last` is set by `_go_from_panel(thumbs=True)` and cleared by `PageView.pressed`); otherwise it switches to the select tool and `PageView.select_all()` sets `_all` (page -> display
  rects from `PdfDocument.all_text_rects()`, filled lazily while painting the pages in view); Copy then takes
  `page_text()` of every page. A click, drag, tool change or document change clears it.
- Shortcuts: Ctrl+A select all, F5 slideshow, F11 full screen, Ctrl+P print, Ctrl+H highlighter, Ctrl+U underline, Ctrl+T text, Ctrl+Shift+C capture, Ctrl+R/Ctrl+L rotate, Delete delete, Ctrl+Shift+↑/↓ move, Ctrl+Z/Ctrl+Y, Ctrl+S/Ctrl+Shift+S.
- i18n: **every UI string goes through `tr("key")`** (`core/i18n.py`). Add new strings to both `KO` and `EN` with the same key
  (`tests/test_i18n.py` checks keys and {placeholders} match). **Why not .ts/.qm**: it needs build tools such as lrelease,
  and core's (Qt-free) ValueError messages must be translated the same way — which is also why the module lives in core.
  The language is decided once in `MainWindow.__init__`: `Settings.language()` ("" = auto) → `system_language()`
  (ko if the QLocale is Korean, otherwise en). Changing it in View › Language saves it and shows a "applies after restart"
  notice (`notify()`, replaced in tests) — no live re-translation. For Korean, `qtbase_ko.qm` (bundled with PySide6) is installed
  so Qt's standard buttons and file dialogs are Korean too. Tests that assert UI strings pin the language with `set_language(...)`
  (`test_search.py` uses English).
- More languages (session 12.7): ja, zh_CN, zh_TW, de, fr, es, ru, mn live in `core/locales/<code>.py` (`STRINGS`,
  same keys as EN; `test_i18n` checks keys and placeholders for every language) and are imported only by
  `i18n.table()` for the chosen language, so startup and memory stay as before. Lookup: language → EN → KO → key.
  `match_locale()` maps the system locale (zh TW/HK/MO/Hant → zh_TW, other zh → zh_CN, unsupported → en).
  PyInstaller cannot see the dynamic import → `--collect-submodules core.locales` in build_exe.bat. Qt's own dialogs
  use `qtbase_<lang>.qm` (shipped for all but mn). Installer: official Inno Setup languages ja/de/fr/es/ru get their
  setup language and LangCode; Chinese/Mongolian users get the English setup, whose LangCode is empty, so the app
  follows Windows. **Note fonts**: NanumGothic (Google Fonts build) has only Hangul + basic Latin, so accented
  Latin and Cyrillic (incl. Mongolian өү) were blank. `annotations.runs()` splits each line into per-font runs
  (NanumGothic first, else Noto Sans, 0.6 MB, OFL) and `_write_note()` writes run by run, line by line along
  `Matrix(-rotate)`; both fonts are subset like before. **CJK is not covered** (a CJK font adds 5–15 MB): after
  adding/editing a note, `missing_chars()` → `notify(msg.note_missing_glyphs)`; the note is still added.

- Start page (session 14): `ui/start_page.py` replaces the plain hint label. It takes `Settings.recent_files`
  (a callable) and rebuilds its rows in `showEvent` and `refresh()`; `refresh()` is also called after
  Clear List (`MainWindow._clear_recent`) and after a failed open (a missing file leaves the list while the page
  is visible). Rows are flat buttons (`RecentRow`, painted: a push button's text has one font) with the name in
  bold white above the folder in a 1 pt smaller gray (elided in the middle; full path as tooltip; missing files
  both grayed). The rows widget is rebuilt on every refresh and gets an explicit minimum height (the scroll area
  otherwise squeezed rows rebuilt in showEvent).
  Session 15: `MAX_RECENT` 20 (the File menu keeps the first `MENU_RECENT` 10, access keys &1..&0); the rows sit in
  a QScrollArea whose maximum height is the rows' height, so it takes only what it needs and scrolls (thin dark
  scroll bar, as needed) when the window is lower; a "Clear List" button right of the title emits
  `clearRequested` → `_clear_recent()` (no confirmation, like the menu item).
  Pinned files: `Settings.pinned_files()` (key `pinned_files`, its own ordered list, no limit) come first, above a
  line; opening one doesn't move it, Clear List keeps them, and they are not repeated below (the File menu list is
  unchanged). `FileRow` = `RecentRow` + grip (pinned only) + pin button; order by dragging the row or its grip
  (`_DragButton`, live reordering in `_drag`, saved in `_drop`) or Move Up/Down in the context menu. The buttons
  are siblings of the RecentRow, so a missing (disabled) file can still be unpinned. `unpin()` puts a file that
  had left the recent list back on top of it. `refresh()` deletes the old rows later (it runs inside their clicks)
  and keeps the scroll position.

- Home button (session 15, app/chrome.py): corner widget at the right end of the tab bar; shows the start page
  while documents are open. `home` is a second `StartPage` covering the tab widget's page area (`_Cover` keeps its
  size), so the tabs stay visible. **Why not a real tab**: every tab is a PageView (`views()`, `tabs.count()`,
  indexes). While `_home` is set, `MainWindow.view` is None and the window acts as with no document (tools off,
  side panel empty, no tab active for the worker). Left by a click on any tab (`tabBarClicked` for the current
  one), opening a file, Ctrl+Tab, Esc or the button again. **Switch tabs from code with `show_tab(i)`**, not
  `tabs.setCurrentIndex()`, which does nothing when i is already current. Closing a tab on Home stays there.

- Single instance (session 14): a file opened from Explorer that is already open in a running window is never
  opened again: that window switches to its tab and comes to the front. Other files go to the most recently
  active window (default) or to a new window: View > Open Other Files In > Current Window / New Window
  (`Settings.open_new_window()`). Every instance listens on its own pipe `\\.\pipe\YolongPDFReader-<user>-<pid>`;
  `main.py` calls `single_instance.claim(files, new_window)` before QApplication: under a per-user named mutex
  (files selected together in Explorer start one process each) it lists the pipes (`os.listdir(r"\\.\pipe\")`),
  sends each a "query" (reply: which files it has open + `last_active`), then "open" to the most recent one, or
  keeps the rest for its own window (returns (server, files) or None = exit). A start without files brings the
  most recent window forward (same window mode). `Server` holds messages until `ready(handler)` (the window
  exists); `_Relay` in main.py runs `MainWindow.handover(msg)` on the UI thread (queued signal + Event, 10 s
  timeout) and returns its reply (None on timeout: the server then closes without replying, so the
  new start opens the files itself — before, an empty reply counted as handed over and the files were lost while
  a window was busy or hung); `changeEvent` stamps `last_active`. The sender calls
  `AllowSetForegroundWindow(ASFW_ANY)` so Windows lets that window come forward. **Why stdlib, not QLocalServer**:
  QtNetwork would add a Qt module and DLLs to the bundle. **Why JSON, not pickle**: nothing received is executed.
  Local only (no network). **Testing**: Explorer opens the *installed* exe, so a run.bat build is only reached by
  starting `run.bat file.pdf` (or a new exe build).

- Last position per file (session 14), **off by default** (View > Remember Last Page, `Settings.remember_page()`;
  while off nothing is read or stored, so no list of read files is kept): `Settings.position()/set_position()` keep `[path, page, zoom]` for the
  last 100 files as one JSON string (key `positions`; path compared with normcase). zoom is stored only when the
  tab was zoomed by hand (fit none), otherwise 0 and the tab keeps the usual default fit. Written by
  `MainWindow._remember_position()` in `close_tab()` and `closeEvent()`; `open_path()` calls `_restore_position()`
  after `_add_tab()` (set_zoom, then go_to; page clamped if the file has fewer pages now). View mode stays global.

- Full screen reading mode (session 14): View > Full Screen (F11, checkable `a_fullscreen`). Unlike the slideshow
  it keeps the current tab's PageView (scrolling, view mode, zoom, tools): `set_full_screen()` (app/chrome.py) hides the
  toolbar, status bar, tab bar and side panel and calls `showFullScreen()`; leaving restores them and
  maximized/normal (`_full_state`). F11 again or Esc (`ChromeMixin.keyPressEvent`; Esc the page view doesn't
  use reaches the window, the find bar keeps its own Esc) returns; `closeEvent` leaves it first so the normal
  geometry is saved. Hiding the side panel here is not saved to settings. **Why `addActions(_menu_actions())`**:
  shortcuts of actions that live only in a hidden menu bar stop working, so the window owns every menu action.
- Compact window (session 14, app/chrome.py): a PDF viewer should give the pages as much height as possible
  (about 80 px more than before at the same window size). (1) The menu bar is hidden by default (View > Menu Bar,
  `Settings.menu_bar()`, shows it permanently and hides the ☰ button and its separator; full screen still hides it); `main_menu` behind the
  ☰ button (first in the toolbar, `menu_button`, InstantPopup without the indicator arrow) holds the same QMenu
  objects. Alt alone (`keyReleaseEvent`, only if no other key came between) or Alt + a menu's access key
  (`_menu_for_key`) shows the menu bar with that menu open, and `aboutToHide` of a top menu hides the bar again
  once no top menu is open (QTimer 0, so arrow keys moving to the next menu keep it). Shortcuts work because the
  window owns all menu actions. (2) The tab bar was auto-hidden for a single document; session 15 shows it always (the user found
  the file name tab more useful than the ~25 px). (3) Status bar off by default (View > Status Bar, `Settings.status_bar()`); page and zoom are in
  the toolbar anyway, and while it is hidden `QStatusBar.messageChanged` shows its messages in `toast` (a QLabel
  over the bottom left of the page area), so no call site changed. **Why not a custom title bar** (menu/toolbar in
  the title bar, about 30 px more): window dragging, edge resizing, double-click maximize and Windows 11 snap
  layouts would have to be reimplemented with native messages — more code and per-Windows-version risk.
- Images → PDF (session 14): png/jpg/bmp/gif/tif open and insert like .hwpx (`core.formats.IMAGE_EXTS`, open
  filter, thumbnail drops): `_as_pdf()` converts, then `_fit_a4()` places each image page on a page that fits A4
  (portrait or landscape like the image) with `show_pdf_page` (original image data kept, no re-encoding).
  **Why scale**: MuPDF makes a page of the image's size at its dpi (a 4000 x 3000 photo at 72 dpi is 55 inches
  wide), which dwarfs A4 pages in continuous view and after inserting. Several images → one PDF: open the first,
  then Page > Insert (or drop on the thumbnails) the rest; Save goes to a new .pdf (`converted`).
- Night mode (session 14): View > Night Mode (`Settings.night()`, every tab, new tabs follow). PageView paints each
  page, then fills its rect with `NIGHT` (#e0e0e0) in Difference composition: paper → #1f1f1f, text → #e0e0e0.
  **Why at paint time**: one fill per visible page, no change to the render cache, worker, printing or saving;
  overlays (search hits, selection, drag preview) are drawn afterwards in their normal colors. Thumbnails and the
  slideshow keep the real colors.
- Save with Password (session 14): File > Save with Password asks `ask_doc_password()` (ProtectDialog: new
  password twice, or "save without a password" when the file has one; replaced in tests), then the Save As path,
  then `save(view, path, password)` → `PdfDocument.save(path, password)`: None keeps the protection (plain
  Save/Save As, as before), "" writes `PDF_ENCRYPT_NONE`, other text AES-256 with that text as user and owner
  password (`_encryption()`; whoever can open it may do everything — permission flags are left out because other
  viewers often ignore them). Both save paths (select() and `_build()`) take it; afterwards the document's source
  0 password is the new one, so reopen() copies (render, search) and later saves keep working.
  `PdfDocument.has_password` = the file needed a password to open.
- Thumbnail border (session 14): `_Framed` delegate draws a gray frame around each page image (sized to the
  image, so landscape pages fit) and a 2 px accent-blue one (#0078d7) under the mouse instead of the style's hover
  background (mouse tracking on). Selected thumbnails get a 4 px blue border outside the image on a light blue
  cell (`SELECTED_BG`) instead of the style's selection color, which turned a faint gray once the list lost focus.
- Thumbnail size (session 14): Ctrl+wheel on the thumbnails or their context menu (Thumbnail Size › Larger /
  Smaller / Default) steps through `THUMB_SIZES` (heights 90–330, width 110/150 of it). **Not saved**: every start
  uses the default 150 (the user's choice). `set_thumb_size()` keeps rendered icons until the visible ones are
  rendered again at the new size, scales the loaded-thumbnail cap by area (same memory), and emits `widthWanted`
  so the window widens/narrows the dock (`resizeDocks`). Still one column (no grid when the panel is wide).
  Smooth zoom (session 15): `set_thumb_size()` replaces the images of the visible pages ±10 at once with copies
  scaled to the new size (the rest become placeholders), so nothing shrinks or blanks until the new render
  arrives (before: the old, smaller image or a blank page showed for a moment at every Ctrl+wheel notch).
  Thumbnail requests carry the height as the worker `key`: a render for an earlier size is ignored by
  `_on_rendered`, and the worker doesn't mistake the new request for the page it is still rendering.
  Ctrl+wheel adds up `angleDelta` (`_wheel`) and takes one step per 120 units: high-resolution wheels and
  touchpads send many small deltas, and each was a whole step (one notch jumped to the smallest size).
  `widthWanted` is emitted 150 ms after the last step (`_width_timer`), so a burst resizes the dock (and so
  re-lays out the whole window) once.
  Centered (session 15): `_Framed.sizeHint` makes each item as wide as the viewport, and a viewport width change
  (also a scroll bar showing/hiding) lays the items out again.

- Watermark (session 14): Page > Watermark... / Remove Watermark. `Watermark(center, text, size, color, opacity,
  angle, rotate)` in `PageRef.annots`, at most one per page (adding replaces the unsaved one), so it follows page
  moves/deletes like notes. center = page center in unrotated source coordinates, `rotate` = total display rotation
  when added, `angle` 45 (rising diagonal) or 0 as seen on screen; size 0 in the dialog = `auto_size()` (80 % of
  the page width or of the longest centered diagonal, capped at a quarter of the shorter side), resolved when
  added. Written as page content on the notes' scratch page (`_write_notes`, same font subset) but with a
  **TextWriter**: it gives fill opacity and any angle (`morph=(center, Matrix(angle - rotate))`), which
  `insert_text` can't (90° steps only). Render via the scratch-copy path (`needs_copy`). `PagesAnnotCmd({page:
  annots})` = one undo step for all target pages; `AnnotCmd.pages` lets `_history_step` give it the light refresh
  (`_after_annot` takes a list). Not clickable (`contains()` False); once saved it is ordinary content. Dialog
  (`WatermarkDialog`, Qt only; gets `preview(spec) -> QImage` and `parse(text)` callbacks): text, size (auto or
  8–300), color (`WM_COLORS` gray/red/blue/black + Other color... → QColorDialog), opacity 10–100 % (slider +
  spin box, default 30 %), angle, pages (all / current / selected thumbnails when 2+ / range via
  `page_ops.parse_range("2-5, 7")`, red error text), preview of the current page (`preview_watermark()`,
  debounced 150 ms). Last settings in `Settings.watermark()` (JSON). Tests replace `ask_watermark(view)`.
  Image watermark (dialog "Type: Text / Image", Browse... → `ask_image_path()`, size 10–100 % of the page width,
  also capped by the height): `ImageWatermark(center, image, size, opacity, rotate)`, size = display w x h,
  `image` = the file's bytes, read by `MainWindow._watermark_data()` (dialog/settings keep the path) and reused
  as one bytes object for every page, so PageRefs stay light and Undo is exact even if the file is moved later.
  Horizontal only. PDF images have no opacity of their own, so `wm_pixmap()` multiplies the alpha channel by the
  opacity (`bytes.translate`, fast; no alpha → added; CMYK → RGB; halved until ≤ 2000 px; small cache) and
  `insert_image(pixmap=..., rotate=page rotation)` stands it upright on rotated pages; the scratch document
  inserts each (image, opacity) once and reuses its xref, so a saved file holds the image once.
  `WATERMARKS = (Watermark, ImageWatermark)`; `add_watermark(pages, **spec)` → `make_any_watermark()` by `kind`.

- .hwp documents (session 14; goal: read them on PCs without Hancom Office): `core/hwp.py` (standard library
  only; no olefile) reads the OLE compound file itself (`Cfb`: FAT/DIFAT, directory tree, mini stream), the
  `FileHeader` flags (bit 0 compressed = raw deflate, bit 1 password → `err.hwp_password`, bit 2 distribution
  document → `err.hwp_distribution`; pre-5.0 or damaged files → `err.hwp_unsupported`, every parse error is
  wrapped) and `BodyText/Section*` records (header: tag 10 bits, level 10 bits, size 12 bits, 0xFFF = 32-bit size
  follows), nested into a tree by level. PARA_TEXT is UTF-16LE with control characters (0/10/13/24–31 one unit,
  10 = line break; the others 8 units, 9 = tab). A table is a CTRL_HEADER with id "tbl " (stored reversed)
  holding TABLE, then per cell a LIST_HEADER (col, row, colspan, rowspan at offset 8) followed by the cell's
  paragraphs → HTML colspan/rowspan; nested tables and text boxes ("gso ") recurse; headers/footers and notes
  are skipped. PARA_HEADER byte 11 bit 0x04/0x08 (page/column break) → `PAGE_BREAK`
  (`<div style="page-break-after">`; **MuPDF ignores page-break-before**). The HTML goes to
  `pymupdf.open("html", ...)` and through `_as_pdf()` like .hwpx (A4 layout, cached bytes; `_as_pdf` takes an
  opener function, so a cached file is not parsed again). Measured on real files: ~10 ms parse, ~180 ms to PDF.
  Not read: pictures (BinData), character styles (bold/size), equations, charts, original page layout. Tests
  build .hwp files with their own minimal compound-file writer (`tests/test_hwp.py`).

- Certificate security (session 15, step 1 = open): PDFs encrypted for recipients' certificates
  (`/Filter /Adobe.PubSec`, SubFilter adbe.pkcs7.s4/s5). **MuPDF can't open them** (FileDataError), so
  `PdfDocument._open()` checks `pubsec.is_pubsec()` (byte scan for "Adobe.PubSec": the /Encrypt dict is never
  in an encrypted object stream) on failure or needs_pass (first open only: reopen() copies of password files are not scanned) and raises `CertificateRequired` (a DocumentError).
  `PdfDocument(path, key)` with a `pubsec.Key` (from `load_key(pfx, password)`, cryptography's pkcs12 →
  asn1crypto objects; **not** pyHanko's `load_pkcs12`, which logs and returns None) decrypts with pyHanko
  and opens the bytes in memory. **Fast path** (`as_standard`, the old full decryption took 2.2 s for 400 pages on
  the UI thread): for AES-256 (V5) files pyHanko only recovers the file key (`decrypt_pubkey`); an incremental
  update appends a Standard R6 /Encrypt (algorithms 2.B/8/9/10) wrapping that same key under an empty password,
  so MuPDF decrypts natively (V5 has no per-object keys; 0.3 s incl. the pyHanko import). /ID entries go through
  `original_bytes` (pyHanko may decode one as text). Other files (AES-128/RC4 V4, AES-GCM) fall back to
  `copy_into_new_writer` (pure Python, slow). Cached in
  `_converted` per (path, mtime, size, key). **The Key is the source's "password"** in `_sources`, so reopen()
  copies, inserted PubSec sources and `_open_retry` work unchanged; `cert_key` returns it. Saving policy
  (proposed to the user): Save / Save As **keep the certificate security** — the plain temp file is encrypted
  again with the original's authenticated security handler (`pubsec.encrypt_like`: same file key and
  /Recipients, so every original recipient can still open it; the temp file is written unencrypted, and
  `save(run=)` lets `MainWindow._run_busy` run this pure-Python step on a thread behind a busy dialog); Save with Password replaces it with a password
  or removes it; Extract and Convert write unencrypted files (like password files). UI: `_open_document` →
  `_open_with_certificate()`: keys already loaded in this window (`_cert_keys`) are tried first, then
  `ask_certificate(filename, pfx, error)` (ui/dialogs/cert_dialog.py; replaced in tests) until it opens; the
  last .pfx path (never the password) is `Settings.cert_path()`. Errors: wrong password / not a pfx
  (`cert.err_password`), .cer without key, not a recipient (CN named). **Packaging**: pyHanko's
  `copy_into_new_writer` imports `pyhanko.sign` (→ timestamps → aiohttp), so aiohttp & co. are bundled (never
  used: no network); oscrypto is excluded in build_exe.bat (not imported at runtime). The DSA deprecation
  warning pyHanko's import triggers is filtered. Adds about 20–25 MB to the folder (cryptography's Rust
  module ~10 MB), roughly +8 MB to the setup. `python -m tests.test_pubsec <folder>` writes sample files
  (alice/bob/carol .pfx with password "test", .cer, locked.pdf for Alice and Bob, attachment_locked.pdf whose
  attachment is for Alice) for manual checks.
- Attachments and attachments-only encryption (session 15, step 2): a PubSec file whose StmF/StrF are Identity
  and only EFF encrypts (Acrobat's "encrypt only file attachments"; `pubsec.eff_only`) opens **without a key**:
  `_open_locked()` → `pubsec.open_locked_attachments()` = `as_standard()` with a random file key (the pages are
  plain); the MuPDF document is marked `_yolong_locked` → `PdfDocument.attachments_locked`. Its attachments are
  read with pyHanko and a key (`pubsec.attachment()`: decrypt_pubkey + EmbeddedFiles name tree → /EF /F data);
  `attachment_data(name, key)` raises CertificateRequired without a fitting key. **Such files can't be saved**
  (`err.save_locked_attach`: re-encrypting only the attachments is not supported; Extract/Convert work, the
  pages being plain). Other files: `attachment_data()` uses MuPDF's `embfile_get`, falling back to pyHanko with
  `cert_key` (MuPDF accepts only StdCF/Identity as crypt filter names, so a stream with pyHanko's
  `/Crypt /DefEmbeddedFile` filter fails there). `_open_pubsec` falls back to the plain pyHanko copy
  (`decrypt(fast=False)`) if MuPDF can't open the fast form. UI: `ui/attachment_panel.py` = fourth side-panel tab,
  **visible only when the document has attachments** (four tabs crowd the narrow panel); refilled on tab change;
  the note "attachments are encrypted" for locked ones; `MainWindow.save_attachment(name)` →
  `ask_attachment_path()` (replaced in tests) → `_with_certificate(filename, attempt, prompt="cert.prompt_attach")`
  (the loop shared with opening: window keys first, then `ask_certificate`). Opening a locked file shows
  `status.attach_locked`. Not done: opening an attachment directly (it would need a decrypted temp file).
- Encrypt with Certificates (session 15, step 3): File > Encrypt with Certificates... writes a **new** file
  (`PdfDocument.export_encrypted(path, certs, own, run, printing/copying/editing)`: `build()` of every page →
  unencrypted temp file → `pubsec.encrypt_for` on `_run_busy` → os.replace; open files refused like Extract).
  **Why a new file, not Save**: the author may not be a recipient, so the tab could not reopen the result; the
  tab keeps the original. `encrypt_for`: AES-256 (adbe.pkcs7.s5, V5), **no PDF MAC** (`pdf_mac=False`: ISO 32004
  is unknown to many readers), the recipients in one CMS group with the chosen permissions, the author's own
  certificate in a second group with every permission (duplicates dropped). `pubsec.load_cert()` reads
  .cer/.crt/.der (DER) and .pem; `check_cert()` refuses key types other than RSA/EC and certificates whose
  KeyUsage lacks keyEncipherment (RSA) / keyAgreement (EC): signing-only certificates (`cert.err_cert_usage`).
  Own certificate: a key already loaded in the window (no password), a .pfx/.p12 (password; the key is then kept
  in `_cert_keys`, so opening the result asks nothing) or a .cer. Dialog (`RecipientsDialog`): recipient list
  (name + expiry, expired ones red; bad files are refused when added), own certificate (default: the last
  .pfx), print/copy/edit checkboxes; errors from loading reopen it with the red text (loop like opening).
  Last choices in `Settings.recipients()` (paths and permissions, never the password). Tests replace
  `ask_recipients(spec, error)` and `ask_encrypted_path(view)`. **Our viewer ignores the permission flags** when
  opening (like password files: the R6 copy has P -4); Acrobat honors them.
- Create Certificate (session 15, step 4): File > Create Certificate... and the "Create..." button next to the own
  certificate in the recipients dialog (`create` callback). `IdentityDialog`: name, optional e-mail (subject
  emailAddress + SAN), password twice (≥ 6 characters), validity 1–20 years (default 5); then
  `ask_identity_path(name)` (default folder: the last .pfx's, else Documents) → `pubsec.create_identity()`:
  self-signed RSA 3072, SHA-256, KeyUsage digitalSignature/nonRepudiation/keyEncipherment/dataEncipherment
  (like an Acrobat digital ID), CA false; `<name>.pfx` (AES-256 PKCS#12) and `<name>.cer` (DER) next to it
  (an existing .cer asks `confirm_overwrite`). The new key goes into `_cert_keys` and becomes `cert_path`, so
  it works at once without the password; `notify(ident.done)` says which file to keep and which to give away.
  No new dependency (cryptography is already bundled with pyHanko). Tests replace `ask_identity()`,
  `ask_identity_path(name)`.
- Windows certificate store (session 15, step 5): files encrypted for a certificate open **without asking**
  when its key is in CurrentUser\My (the store Acrobat uses; also where a double-clicked .pfx goes).
  `core/winstore.py` (ctypes, stdlib only): `certificates()` lists store certificates with a private key;
  `StoreCert.decrypt()` lets Windows RSA-decrypt the CMS envelope key (CNG `NCryptDecrypt`, PKCS#1 v1.5 or
  OAEP; old CryptoAPI keys via `CryptDecrypt`, byte order reversed), always **silent** (a key that would show a
  Windows prompt or smart card PIN fails instead); `import_pfx()` adds a .pfx (CNG KSP, not exportable;
  re-encoded as 3DES/SHA-1 under a random password if Windows refuses cryptography's AES encoding).
  `pubsec.Key` has `store` (then `private_key` is None, `path` ""); `Key.credential(pubkey)` gives pyHanko a
  `SimpleEnvelopeKeyDecrypter` or `StoreDecrypter` (an `EnvelopeKeyDecrypter` calling Windows). **Why the
  key never leaves Windows**: no exportable copy is needed, and smart-card style keys keep working the same way
  later. Only RSA store keys are used (EC key agreement is not implemented for them). `_with_certificate`
  tries window keys, then `pubsec.store_keys()` (read once per window, `_store_keys`), then the dialog, whose
  checkbox "Add this certificate to Windows" (default on, `Settings.cert_remember()`) calls
  `remember_certificate()` → `pubsec.remember_key()` after a successful open. Tests patch
  `pubsec.store_keys` (module setUp) and replace `remember_certificate`, so the user's store is never read or
  written; `winstore.memory_certificates()` imports a .pfx into an in-memory store (`PKCS12_NO_PERSIST_KEY`;
  needs `CRYPT_ACQUIRE_CACHE_FLAG` to reach the key) to test the real Windows decryption.

- Ask AI (session 17): AI menu, toolbar button (drop-down = the same QMenu) and, with selected text, the page context
  menu: summarize, ask, translate, explain, key facts. The app **sends nothing**: `ask_ai()` copies a prompt plus the
  document text to the clipboard and opens the chosen site in the default browser (`QDesktopServices`); the user
  pastes it (Ctrl+V, Enter) with their own free or paid account. **Why not an API**: consumer subscriptions can't
  be used from other programs, and family users won't create and pay for API keys (a possible later step, off by
  default). **Why not `?q=` in the address**: only some sites take it, some send at once, long text doesn't fit and
  it would stay in the browser history. Sites: ChatGPT, Gemini, Claude, Copilot (`ai.SERVICES`); the user's edited
  list replaces them (`Settings.ai_services()`, ServicesDialog; only http(s) addresses, `clean_url`).
  `AiDialog`: task, question, answer language (translation remembers its own), site, what to send (selection / all /
  current / selected thumbnails / range / the file itself). Characters are counted in 20 ms steps by a 0 ms timer;
  above `ai.LONG` a warning. "The file itself" (scans) copies only the instructions and shows the file in Explorer
  to drag into the chat. Text comes from `page_text()` with `[p.N]` markers so answers can name pages; unsaved notes
  are not included. Selected text skips the dialog once its task was confirmed there before (`done` in
  `Settings.ai()`); "Choose Options..." always shows it. Questions and text are never stored. The prompt is in
  the UI language (`prompt.*` strings; the user reads it before sending), the answer in the language chosen. **Paste Automatically** (AI menu, default on, the user's choice):
  `app/auto_paste.py` sends Ctrl+A, then Ctrl+V (`SendInput`; Ctrl+A because
  the sites restore an unsent draft and the new prompt was added to it), never Enter, only while the window in front is a known browser
  (`BROWSERS`) whose title names the service or its site, unchanged for `SETTLE_S` 3 s, with no key/button held and
  the clipboard still ours; after `TIMEOUT_S` 25 s (or a login page) the status bar notice asks for Ctrl+V
  instead. No message otherwise (a topmost notice over the browser was tried and removed at the user's request). Not used with "the file itself". A custom site needs a name that appears in its page title.
  Tests replace `run_ai_dialog`, `ask_ai_services`, `open_ai_site`, `reveal_file`.

- Capture (session 18): toolbar button after the text tool and Edit > Capture; `TOOL_CAPTURE` is a fifth exclusive
  page tool and stays on after a capture (the user's choice); Esc or the button again returns to the tool used before. `PageView.captureRequested(page, a, b)` →
  `CaptureMixin.capture()`: `PdfDocument.render()` at 300 dpi or the screen zoom, whichever is finer, cropped. **Why not
  a screen shot**: sharp at any zoom, real colors in night mode, no search marks. Within one page only. Then a menu at the
  mouse (`ask_capture_target()`, replaced in tests) asks: copy to the clipboard or save a PNG; closing it keeps nothing.
  The frame stays meanwhile (`PageView._captured`). File: `ask_capture_path()` (replaced in tests; `<document>_p3.png`, `_p3_2.png`, ...).

- Links (session 19): with the select and hand tools a link shows a pointing hand and a tooltip (page number or
  address); press and release within `CLICK_MOVE` pixels emits `PageView.linkClicked`, a drag selects or pans as
  before. `PdfDocument.link_at()` lists a source page's links once (`_links` cache, cleared on save),
  `link_target()` finds the target in the current page list (moved, inserted files; deleted → notice) and
  `PageView.show_point()` puts it at the top. **Why `first_link` + `doc.resolve_link()`, not `page.get_links()`**:
  that one returns named targets in PDF coordinates and wrong values for missing ones on rotated pages. Web and
  mail links always show the full address and the real host (`ask_open_link`, replaced in tests with `open_link`);
  links that start a program or open another file are never followed (`links.web_address()`: http, https, mailto).

- Signed PDFs (session 19): every save rewrites the file, so it breaks an electronic signature. `MainWindow.save()` asks
  first (`confirm_signed()`, replaced in tests): Save as New File (default) / Save Anyway / Cancel, or only Save Anyway /
  Cancel when it goes to another file. `PdfDocument.signed()` → `core/signatures.py`: a form field with `/V /ByteRange`
  whose gap is still `<...>` in the file on disk. **Why that test**: empty signature fields and signatures already broken
  by an earlier save don't count (no repeated warning). Nothing is verified. Save As suggests `<name>_edited.pdf`.
  Extract, Convert and Encrypt with Certificates write new files and don't warn.
- Underline and strikeout (session 19): other kinds of the highlighter, not new tools: `Highlight.kind` + `mark_kind`
  (the page tool stays `TOOL_HIGHLIGHT`). The toolbar button `a_highlight` shows and repeats the last kind;
  `mark_actions` (kinds) are in its drop-down `mark_menu`, the Annotate and the context menu. `color_menu` holds both color
  sets and shows the one that fits: `COLORS` for highlights, `LINE_COLORS` for lines (own setting). `Highlight.turns` = the
  text's direction per rect (`line_turns()`), because the line must run along the text's lower edge, which on a page with
  /Rotate is another side of the rect in unrotated coordinates.
- Pen (session 19): `TOOL_PEN`, toolbar button after the highlighter (4 colors, 3 widths, remembered). One drag = one
  `Ink(points, color, width)` in `PageRef.annots` = one undo step, saved as a real Ink annotation; a click makes a dot.
  PageView keeps a point every `PEN_STEP` pixels and `make_ink()` rounds the corners (Chaikin) and drops needless points.
  `PageView._fresh` draws finished strokes over the old page image until the new render arrives: no flicker while
  writing. Hit tests follow the line (`Ink.contains`, `_ink_boxes` for Ink annotations of the file), so a click inside a
  drawn circle doesn't hit it.
- Stamp and signature pictures (session 19): `ImageStamp(center, image, size, rotate)` in `PageRef.annots`, written as page
  content like notes (`CONTENT`), so fixed once saved. Not an electronic signature. `stamps.prepare()` runs once, when the
  picture is chosen: EXIF orientation, at most ~1000 px, background → transparent (paper brightness = most frequent light
  value; pictures that already have transparency are left alone), margin cut off; the annotation holds only that PNG.
  Only in the Page menu (`stamp_menu`), not in the toolbar (the user's choice: rarely used); Esc leaves the tool.
  `TOOL_STAMP`: a click on a free place adds one and picks it (frame with handles); a click beside a picked stamp only
  lets go. Delete is taken with ShortcutOverride, else the window's "delete pages" shortcut would run. `Settings.stamps()`:
  paths and last sizes of 6 pictures, no image data. Tests replace `ask_stamp_path()`.
- `_render_copy()` copies form fields too (session 19; since 19.6 with `forms.copy_fields()`): before, the fields of a page with a note, watermark,
  stamp or edited annotation vanished on screen and in print (never in the saved file).

- Form fields (session 19.6, AcroForm): `FormFill(idx, value, on)` in `PageRef.annots` of every page that shows the field
  (idx = position among the page's widgets), so undo, page edits, drawing (scratch copy, `needs_copy`) and saving work like
  for other annotations. `fill_field()` finds the other widgets of the same field (radio buttons, repeated fields) by the
  field's xref: one `PagesAnnotCmd`. `forms.write()` sets /V and /AS and makes the appearance.
  **Appearance**: viewers show the field's appearance stream, not its value, and MuPDF's own one for Korean refers to a
  "Batang" font that is not embedded. So text is set in the note fonts on a scratch page, subset there, and the page's
  content and /Resources become the /AP stream (checked with Windows' own PDF renderer). Text that doesn't fit is made
  smaller. /NeedAppearances, /XFA (a second copy with the old values) and Adobe usage rights are removed when values are
  written; fields without an appearance get one first. /DA is left alone (Acrobat uses it when the field is edited there).
  **PyMuPDF traps**: `insert_pdf(widgets=True)` empties /AcroForm/Fields of the *source* (the next call finds no fields),
  splits fields that are on two pages and copies whole other pages into the file through /Parent → /Kids → /P; so always
  `widgets=False` + `forms.copy_fields()`. `select()` drops /AcroForm: use `forms.select_pages()`. `xref_set_key()` with a
  path through an indirect object writes a wrong value.
  UI (`ui/form_tool.py`): select and hand tools, no tool, button or menu item (the user's choice). Tint at paint time only.
  Text and choices open a real Qt widget over the field; **`_act()` connects `_finish_input()` before every slot**, so a value
  still in the editor is kept by any command (also `_maybe_save()`, tab change, focus loss). `_ghost`: the closed editor
  stays until the new render arrives (no flash of the old value). Opening shows `status.form_hint` / `status.form_xfa`.
  Not done: JavaScript (calculated fields, formats), XFA, signature fields, file choosers, push buttons.
  `python -m tests.form_sample <file.pdf>` writes a sample with every kind of field.

## Known bugs / fixes (session 13)
- Render worker: `set_document()` clears `_current`; otherwise a page being rendered for the old generation
  made `request()` skip the same page for the new one (a new highlight/note stayed invisible until scrolling).
- PageView: a drag whose page left the layout (single-page view turned the page, or pages edited mid-drag)
  raised on every mouse move and never ended; now `_cancel_drag()` (also on `set_document`/`reload_document`).
- Save: `SearchBar` keeps cancelled jobs and `release()`/`wait_cancelled()` joins them, and the render worker
  gets 30 s, so no thread still holds the file at `os.replace` (WinError 5).
- Save: the saved file is reopened with `_open_retry()` (virus scanners may hold a new file briefly) before the
  other handles are closed, so a failure no longer leaves closed handles behind.
- `_as_pdf` cache (.hwpx) guarded by a lock (UI, render and search threads).

## Code review fixes (session 19)
- Certificate security: `pubsec.Key.handlers` keeps one security handler **per file**. Before, the key held only the
  last one, so with two files open under one key Save encrypted the first for the second file's recipients.
- PageView cache: pages are rendered ahead only as far as they fit the cache together with the pages on screen
  (`_prefetch`), and `_Cache.reserve()` lets the pages on screen exceed the budget. Before, large zooms pushed pages
  out and rendered them again forever (a CPU core busy while idle).
- `handover("open")` replies before it opens the files (a password dialog took longer than `REPLY_TIMEOUT`, so the
  new process opened the file too); a message that timed out (`expired`) is not handled later.
- `_build()` → `_restore_links()`: insert_pdf drops links between pages copied by different calls. Written in raw PDF
  coordinates (`_to_pdf`), because `insert_link()` and PyMuPDF's matrices are wrong for rotated / cropped pages.
- Editing with the search open searches again without moving the view (`start_search(jump=False)`).
- `export_pages()` removes its temp file when the target can't be replaced.

## Roadmap / progress
| Session | Content | Status |
|---|---|---|
| 1 | Basic viewer: skeleton, main window, open (dialog, D&D, arguments), recent files, password PDFs, zoom/fit, page navigation | ✅ Done |
| 2 | Continuous scroll, view modes (continuous/single/two pages + cover), background rendering, thumbnail and outline panels (F4) | ✅ Done |
| 3 | Multiple documents in tabs (open several files, same file reuses its tab, Ctrl+W/Ctrl+Tab) | ✅ Done |
| 4 | Search (find bar, highlights, per-tab state), save as text | ✅ Done |
| 5 | Rotate, delete, move pages (thumbnail multi-select, context menu, drag), Undo/Redo, Save/Save As, save prompt on close | ✅ Done |
| 5.5 | i18n (Korean/English): `core/i18n.py` dictionaries and `tr()`, View › Language (applies after restart), system locale default; English-only source | ✅ Done |
| 6 | Merge (insert PDFs via Page menu or drop on thumbnails, source ids in PageRef, insert_pdf on save), extract pages (selection → new PDF), insert blank page, all undoable | ✅ Done |
| 7 | Highlighter: drag to select text, 5 colors, delete via right-click, undoable, follows page edits, saved as real highlight annots (also export) | ✅ Done |
| 8 | Text notes: click to add (NanumGothic, size/color), click to edit, drag to move, delete via right-click, undoable, saved as content with a font subset (rotation-aware, also export/blank pages) | ✅ Done |
| 8.5 | Annotations already in the file: delete any (right-click), recolor markup/shapes, undoable, saved/exported | ✅ Done |
| 9 | Printing: File › Print (Ctrl+P), all/current/range, prints the edited view (rotation, blank pages, unsaved annotations) via QtPrintSupport | ✅ Done |
| 10 | Conversion, no new dependencies: File › Convert → PNG/JPEG (one file per page), docx (text), xlsx (tables via find_tables), pptx (page images); edits included | ✅ Done |
| 10.5 | docx via pdf2docx 0.5.13 (layout, fonts, tables, pictures; MIT), per-page progress/cancel, rotated pages redrawn upright, text-only fallback when not installed | ✅ Done |
| 11 | Release prep: icon, build_exe/build_installer, Inno Setup (.pdf "Open with"), THIRD_PARTY_NOTICES + licence collection, GitHub Actions release on tags, README | ✅ Done (exe build by the user) |
| 12 | Full check and bug fixes: image conversion asks before overwriting numbered files and keeps them on cancel; clear refusal when saving/extracting onto a file inserted in another tab | ✅ Done |
| 12.5 | Hangul documents: open .hwpx (in-memory A4 PDF copy; save as new PDF, conversion works), clear message for .hwp; new app icon; highlighter/text toolbar buttons show a drawn icon (marker / "T" in the current color, `marker_icon`/`text_icon` in app/annotate.py) (icon only; the name and shortcut are in the tooltip); select tool (default: drag to select text, Edit > Copy / Ctrl+C) and hand tool (drag to scroll) before the highlighter; text selection and highlights per character, not per word | ✅ Done |
| 12.6 | Slideshow: View > Slideshow (F5), full screen from the current page, keys/click/wheel to move, Esc ends and returns to the last page shown | ✅ Done |
| 12.7 | UI in 8 more languages (ja, zh_CN, zh_TW, de, fr, es, ru, mn; lazy `core/locales`), installer languages, Noto Sans fallback for note text (accented Latin, Cyrillic), warning for characters no note font has (CJK) | ✅ Done |
| 13 | Bug fixes from real use and a code review (see "Known bugs / fixes"); renamed to "Yolong PDF Reader"; v1.0.0 released | ✅ Done |
| 14 | Thumbnail size (Ctrl+wheel / context menu, not saved); Save with Password (AES-256, or remove a password); images → PDF (open/insert png, jpg, ... fitted to A4); night mode; option (off by default) to reopen a file at its last page (and hand-set zoom), remembered for 100 files; toolbar buttons for continuous / single / two pages (drawn icons, same actions as View menu); zoom in/out buttons show a magnifier +/- icon, fit width/page a page with ↔ / ↕; checked toolbar buttons light gray (`TOOLBAR_STYLE` in app/main_window.py); full screen reading mode (F11); slideshow, full screen and recent files (drop-down after Open) toolbar buttons; text and image watermark (color, opacity, angle, pages, live preview); open .hwp 5 documents (text and tables, no Hancom Office needed); search in the side panel with a result list (page + context, click to go); files opened from Explorer: an open file goes to its window, others to the current window or a new one (View menu); start page lists up to 10 recent files above the open/drop hint; compact window: ☰ Menu button with hidden menu bar (Alt shows it, View > Menu Bar to keep it), tab bar only for 2+ documents (shown always since session 15), status bar off by default | ✅ Done |
| 15 | Certificate security (pyHanko, lazy): ① open PubSec files with a .pfx + password (keys reused per window, clear errors), Save keeps the recipients; ② encrypted attachments only; ③ encrypt for recipients' certificates; ④ create a self-signed certificate | ① done; ② done (attachments panel, attachments-only encryption: read and save attachments, document not savable); ③ done (File > Encrypt with Certificates: recipients + own certificate, print/copy/edit permissions); ④ done (File > Create Certificate: self-signed .pfx + .cer); ⑤ done (keys in the Windows certificate store open files without a password; dialog option adds a .pfx there) |
| 17 | Ask AI through web sites (clipboard + browser, no API, no network access by the app): summarize, ask, translate, explain, key facts; ChatGPT, Gemini, Claude, Copilot and the user's own sites | ✅ Done |
| 18 | Release v1.1.0 (everything since v1.0.0; 1.0.1 and 1.0.2 were never released): version, README; tag `v1.1.0` → GitHub Release | ✅ Done |
| 18.5 | Capture part of a page (clipboard, optional PNG file); included in v1.1.0 (released again) | ✅ Done |
| 19 | Code review of the whole program: six bug fixes (see "Code review fixes") | ✅ Done |
| 19.1 | Links on a page: click to go to the target, web/mail addresses after a question | ✅ Done |
| 19.2 | Warning before saving an electronically signed PDF | ✅ Done |
| 19.3 | Underline and strikeout (next to the highlighter) | ✅ Done |
| 19.4 | Pen: free drawing with color and width | ✅ Done |
| 19.5 | Stamp and signature pictures: place, move, resize; form fields no longer vanish next to notes | ✅ Done |
| 19.6 | Fill in forms (text, check boxes, radio buttons, lists) with embedded Korean text; form fields survive page moves and merging | ✅ Done |
