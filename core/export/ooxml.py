"""Minimal OOXML writers with zipfile (session 10): docx (text) and xlsx (tables). No third-party packages.

docx: one paragraph per PyMuPDF text block (reading order, the block's lines joined with spaces), a page break
between pages. Layout, fonts and pictures are not kept (pdf2docx is the planned upgrade, session 10.5).
xlsx: every table found by page.find_tables() becomes a sheet "P<page>-<n>"; numbers are written as numbers.
If no page has a table, one sheet "Text" gets the text lines instead, so the file is never empty by surprise.
Input is the in-memory PDF from PdfDocument.build() (edits applied).
"""
from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape

from core.export import Cancelled
from core.i18n import tr

_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_NUM = re.compile(r"-?(0|[1-9]\d{0,14})(\.\d+)?")
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def x(text: str) -> str:
    """XML-escaped text without the control characters XML 1.0 forbids."""
    return escape(_BAD.sub("", text))


def zip_parts(parts: dict[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(parts, key=lambda n: n != "[Content_Types].xml"):  # content types first
            data = parts[name]
            z.writestr(name, HEAD + data if isinstance(data, str) else data)
    return buf.getvalue()


def content_types(defaults: dict[str, str], overrides: dict[str, str]) -> str:
    items = "".join(f'<Default Extension="{e}" ContentType="{t}"/>' for e, t in defaults.items())
    items += "".join(f'<Override PartName="/{p}" ContentType="{t}"/>' for p, t in overrides.items())
    return f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{items}</Types>'


def rels(items) -> str:
    """items: (id, type suffix, target) -- the type is DOC_REL + "/" + suffix."""
    body = "".join(f'<Relationship Id="{i}" Type="{DOC_REL}/{t}" Target="{target}"/>' for i, t, target in items)
    return f'<Relationships xmlns="{PKG_REL}">{body}</Relationships>'


BASE_DEFAULTS = {"rels": "application/vnd.openxmlformats-package.relationships+xml", "xml": "application/xml"}


# ---------------- docx ----------------
def page_paragraphs(page) -> list[str]:
    out = []
    for b in page.get_text("blocks", sort=True):
        if b[6] == 0:
            text = " ".join(line.strip() for line in b[4].splitlines() if line.strip())
            if text:
                out.append(text)
    return out


def write_docx(pdf, step) -> bytes:
    from core.document import DocumentError
    body, found = [], False
    for i, page in enumerate(pdf):
        if not step(i):
            raise Cancelled
        if i:
            body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        for text in page_paragraphs(page):
            found = True
            body.append(f'<w:p><w:r><w:t xml:space="preserve">{x(text)}</w:t></w:r></w:p>')
    if not found:
        raise DocumentError(tr("err.no_text"))
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    main = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
    return zip_parts({
        "[Content_Types].xml": content_types(BASE_DEFAULTS, {"word/document.xml": main}),
        "_rels/.rels": rels([("rId1", "officeDocument", "word/document.xml")]),
        "word/document.xml": f'<w:document xmlns:w="{w}"><w:body>{"".join(body)}</w:body></w:document>',
    })


# ---------------- xlsx ----------------
def col_name(n: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def sheet_xml(rows) -> str:
    out = []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, value in enumerate(row):
            v = "" if value is None else str(value).strip()
            if not v:
                continue
            ref = f"{col_name(c)}{r}"
            if _NUM.fullmatch(v):
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{x(v)}</t></is></c>')
        out.append(f'<row r="{r}">{"".join(cells)}</row>')
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    return f'<worksheet xmlns="{ns}"><sheetData>{"".join(out)}</sheetData></worksheet>'


def collect_tables(pdf, step) -> list[tuple[str, list]]:
    sheets, lines = [], []
    for i, page in enumerate(pdf):
        if not step(i):
            raise Cancelled
        for n, table in enumerate(page.find_tables().tables, 1):
            rows = table.extract()
            if any(any(c for c in row) for row in rows):
                sheets.append((f"P{i + 1}-{n}", rows))
        if not sheets:  # only needed as the fallback
            lines += [[line] for line in page.get_text().splitlines() if line.strip()]
    if not sheets and lines:
        sheets = [("Text", lines)]
    return sheets


def write_xlsx(pdf, step) -> bytes:
    from core.document import DocumentError
    sheets = collect_tables(pdf, step)
    if not sheets:
        raise DocumentError(tr("err.no_text"))
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ct = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    overrides = {"xl/workbook.xml": f"{ct}.sheet.main+xml"}
    parts = {}
    entries = []
    for k, (name, rows) in enumerate(sheets, 1):
        part = f"xl/worksheets/sheet{k}.xml"
        overrides[part] = f"{ct}.worksheet+xml"
        parts[part] = sheet_xml(rows)
        entries.append(f'<sheet name="{x(name)}" sheetId="{k}" r:id="rId{k}"/>')
    parts.update({
        "[Content_Types].xml": content_types(BASE_DEFAULTS, overrides),
        "_rels/.rels": rels([("rId1", "officeDocument", "xl/workbook.xml")]),
        "xl/workbook.xml": f'<workbook xmlns="{ns}" xmlns:r="{DOC_REL}"><sheets>{"".join(entries)}</sheets></workbook>',
        "xl/_rels/workbook.xml.rels": rels([(f"rId{k}", "worksheet", f"worksheets/sheet{k}.xml")
                                            for k in range(1, len(sheets) + 1)]),
    })
    return zip_parts(parts)
