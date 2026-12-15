# Yolong PDF Reader

A lightweight, ad-free PDF viewer for Windows.

- Fast startup, smooth zooming and page turning; continuous, single-page and two-page views
- **No network access**: no ads, no telemetry, no auto-update
- Views Hangul documents (HWP and HWPX) — no Hancom Office needed. Text and tables are shown on A4 pages
  and can be saved as PDF or converted like any PDF. (The original page layout and pictures in .hwp files are not
  reproduced; password-protected and distribution .hwp files can't be opened.)
- Several documents in tabs, thumbnails and outline (F4), search with a result list (Ctrl+F)
- Start page with recent files; pin the ones you use often. Files opened from Explorer go to the running window
  (or to a new one: View › Open Other Files In)
- Links: click to go to the linked page; web and mail addresses are shown before they open in your browser or mail program
- Slideshow (F5; the screen stays on), full screen reading (F11) and night mode
- Images (PNG, JPEG, BMP, GIF, TIFF) open as A4 pages and can be saved as PDF
- Electronically signed PDFs: a warning before saving would make the signature invalid
- Password-protected PDFs: open them, set a password or remove it
- Certificate security: open PDFs encrypted for your certificate (a .pfx file or the Windows certificate store),
  encrypt a PDF for other people's certificates, create your own certificate, save file attachments
- Page editing: rotate, delete, move, insert other PDFs or blank pages, extract pages, undo/redo
- Stamp and signature pictures (Page menu): click to place, drag to move or resize; the white background of a photo becomes transparent
- Fill in PDF forms: click a light blue field and type, Tab goes to the next one; check boxes, radio buttons and lists too. Saved fields can be changed again. Not supported: calculated fields (JavaScript) and Adobe XFA forms
- Annotations: highlighter, underline, strikeout, pen (free drawing), text notes (Korean, Latin and Cyrillic fonts included), delete or recolor existing annotations
- Text and image watermarks
- Capture: drag over part of a page to copy it as a sharp picture (300 dpi) or save it as a PNG file
- Print what you see, including unsaved edits (Ctrl+P)
- Convert to PNG/JPEG, Word (docx), Excel (tables) and PowerPoint (page images)
- Ask AI: summarize, translate, explain or ask about a document with your own ChatGPT, Gemini, Claude or Copilot
  account (free or paid), or any AI site you add. The app copies the prompt, opens the site in your browser and
  pastes it there (can be turned off); you check it and press Enter. The app itself makes no connection. No API key needed
- UI in Korean, English, Japanese, Simplified/Traditional Chinese, German, French, Spanish, Russian and Mongolian (follows the system language; change it in View › Language)

## Install

Download `Yolong-PDF-Reader-<version>-Setup.exe` from the
[Releases](https://github.com/sukhwan/yolong-pdf-reader/releases) page. No administrator rights are needed.
The setup can add Yolong PDF Reader to the "Open with" list for PDF files; choose it as the default PDF app in
Windows Settings › Apps › Default apps.

## Running (development)

```powershell
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
run.bat
```

You can also pass a file as an argument, e.g. `run.bat file.pdf`.
Tests: `.venv\Scripts\python -m unittest`.

## Building

```powershell
.venv\Scripts\python -m pip install pyinstaller==6.22.3
build_exe.bat
build_installer.bat
```

`build_exe.bat` makes `dist\Yolong PDF Reader\` (a folder build, so the Qt libraries stay replaceable) with the
license files; `build_installer.bat` packs it with [Inno Setup 6](https://jrsoftware.org/isinfo.php) into
`dist\Yolong-PDF-Reader-<version>-Setup.exe` (version = `APP_VERSION` in `app/main_window.py`).
On GitHub every push builds the program; pushing a tag such as `v1.0.0` creates a release with the setup
and a zip attached. The icon is made by `tools\make_icon.py`.

## Shortcuts

| Action | Keys |
|---|---|
| Open / Close tab / Next tab | Ctrl+O / Ctrl+W / Ctrl+Tab |
| Save / Save as / Print | Ctrl+S / Ctrl+Shift+S / Ctrl+P |
| Copy / Select all | Ctrl+C / Ctrl+A |
| Find / Next / Previous | Ctrl+F / F3 / Shift+F3 |
| Side panel (thumbnails, outline) | F4 |
| Slideshow / Full screen | F5 / F11 |
| Zoom in / out | Ctrl++ / Ctrl+-, Ctrl+Wheel |
| Actual size / Fit width / Fit page | Ctrl+1 / Ctrl+2 / Ctrl+0 |
| Previous / Next page | PgUp / PgDn, ← / →, Ctrl+PgUp / Ctrl+PgDn |
| First / Last / Go to page | Home / End / Ctrl+G |
| Rotate right / left, Delete pages | Ctrl+R / Ctrl+L, Delete |
| Move pages up / down | Ctrl+Shift+↑ / Ctrl+Shift+↓ |
| Undo / Redo | Ctrl+Z / Ctrl+Y |
| Highlighter / Underline / Text note / Capture | Ctrl+H / Ctrl+U / Ctrl+T / Ctrl+Shift+C |

## License

GNU AGPL v3 — [LICENSE](LICENSE). PDF engine [PyMuPDF](https://github.com/pymupdf/PyMuPDF) (AGPL),
UI [Qt for Python](https://www.qt.io/qt-for-python) (LGPL), Word conversion
[pdf2docx](https://github.com/ArtifexSoftware/pdf2docx) (MIT), certificate security
[pyHanko](https://github.com/MatthiasValvekens/pyHanko) (MIT), note fonts NanumGothic and Noto Sans (SIL OFL 1.1).
All bundled components: [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt).
