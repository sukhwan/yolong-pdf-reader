"""Old Hangul (.hwp 5.x) documents: text and tables as HTML, without Hancom Office -- Qt-free, standard library only.

A .hwp 5 file is an OLE compound file (CFB). Its "FileHeader" stream says whether the body is compressed
(raw deflate), password-protected or a distribution document (encrypted "ViewText"; both refused). The body is
"BodyText/Section0..n": a list of records (32-bit header: tag, level, size). Records nest by level: a paragraph
(PARA_HEADER) holds its text (PARA_TEXT) and controls (CTRL_HEADER); a table control holds TABLE and, per cell, a
LIST_HEADER (cell address and spans) followed by the cell's paragraphs. Format: Hancom's public "HWP 5.0" spec.
**Why HTML**: MuPDF lays it out on A4 exactly like the .hwpx files it opens natively (reflowed text and tables,
not the original page layout), and the result goes through the same in-memory PDF path (core.document._as_pdf).
Not read: pictures, text art, equations, charts, headers/footers, footnotes, character styles.
"""
from __future__ import annotations

import html
import struct
import zlib

from core.i18n import tr

CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
HWP_MAGIC = b"HWP Document File"
END = 0xFFFFFFFE
FREE = 0xFFFFFFFF
NOSTREAM = 0xFFFFFFFF

TAG_PARA_HEADER = 66
TAG_PARA_TEXT = 67
TAG_CTRL_HEADER = 71
TAG_LIST_HEADER = 72
TAG_TABLE = 77
SKIP_CTRLS = {"head", "foot", "fn  ", "en  "}     # headers/footers and notes would repeat or interrupt the text

PAGE_BREAK = '<div style="page-break-after: always"></div>'   # MuPDF ignores page-break-before
CSS = ("@page { margin: 54pt 50pt; } body { font-family: sans-serif; font-size: 10pt; line-height: 1.4; } "
       "p { margin: 0 0 2pt 0; } table { border-collapse: collapse; width: 100%; margin: 4pt 0 6pt 0; } "
       "td { border: 0.6pt solid #555; padding: 2pt 4pt; vertical-align: top; font-size: 9.5pt; } "
       "td p { margin: 0; }")


class HwpError(ValueError):
    """A .hwp file that can't be read; the message is translated and meant for the user."""


# ---------------- OLE compound file ----------------
class Cfb:
    """Just enough of the compound file format to read streams by path ("BodyText/Section0")."""

    def __init__(self, data: bytes):
        if data[:8] != CFB_MAGIC or len(data) < 512:
            raise HwpError(tr("err.hwp_unsupported"))
        self.data = data
        self.ssize = 1 << struct.unpack_from("<H", data, 0x1E)[0]
        self.msize = 1 << struct.unpack_from("<H", data, 0x20)[0]
        n_fat, first_dir = struct.unpack_from("<II", data, 0x2C)
        self.cutoff, first_mini, n_mini, first_difat, n_difat = struct.unpack_from("<IIIII", data, 0x38)
        difat = list(struct.unpack_from("<109I", data, 0x4C))
        sid, per = first_difat, self.ssize // 4 - 1
        for _ in range(n_difat):
            if sid >= END:
                break
            vals = struct.unpack_from(f"<{per + 1}I", self._sector(sid))
            difat += vals[:per]
            sid = vals[per]
        self.fat: list[int] = []
        for s in difat[:n_fat]:
            if s < END:
                self.fat += struct.unpack_from(f"<{self.ssize // 4}I", self._sector(s))
        dirs = self._chain(first_dir)
        self.entries = [self._entry(dirs, i * 128) for i in range(len(dirs) // 128)]
        root = self.entries[0]
        self.ministream = self._chain(root[3])[:root[4]] if root[3] < END else b""
        mf = self._chain(first_mini) if first_mini < END else b""
        self.minifat = list(struct.unpack(f"<{len(mf) // 4}I", mf[:len(mf) // 4 * 4]))
        self.paths: dict[str, int] = {}
        self._walk(root[5], "")

    def _sector(self, sid: int) -> bytes:
        off = (sid + 1) * self.ssize
        return self.data[off:off + self.ssize]

    def _chain(self, sid: int, fat=None, get=None) -> bytes:
        fat = self.fat if fat is None else fat
        get = get or self._sector
        out, seen = [], set()
        while sid < len(fat) and sid not in seen:
            seen.add(sid)
            out.append(get(sid))
            sid = fat[sid]
        return b"".join(out)

    @staticmethod
    def _entry(buf: bytes, off: int):
        name_len = struct.unpack_from("<H", buf, off + 64)[0]
        name = buf[off:off + max(0, name_len - 2)].decode("utf-16-le", "replace")
        kind = buf[off + 66]
        left, right, child = struct.unpack_from("<III", buf, off + 68)
        start, size = struct.unpack_from("<II", buf, off + 116)
        return name, kind, (left, right), start, size, child

    def _walk(self, sid: int, prefix: str, depth: int = 0) -> None:
        """In-order walk of a storage's red-black tree of children."""
        stack, seen = [sid], set()
        while stack:
            sid = stack.pop()
            if sid == NOSTREAM or sid in seen or sid >= len(self.entries) or depth > 32:
                continue
            seen.add(sid)
            name, kind, (left, right), _, _, child = self.entries[sid]
            stack += [left, right]
            path = prefix + name
            if kind == 2:
                self.paths[path] = sid
            elif kind == 1:
                self._walk(child, path + "/", depth + 1)

    def read(self, path: str) -> bytes | None:
        sid = self.paths.get(path)
        if sid is None:
            return None
        _, _, _, start, size, _ = self.entries[sid]
        if size < self.cutoff:
            ms = self.msize
            data = self._chain(start, self.minifat,
                               get=lambda s: self.ministream[s * ms:(s + 1) * ms])
        else:
            data = self._chain(start)
        return data[:size]


# ---------------- HWP records ----------------
class Node:
    __slots__ = ("tag", "data", "children")

    def __init__(self, tag: int, data: bytes):
        self.tag, self.data, self.children = tag, data, []


def records(data: bytes) -> list[Node]:
    """The record tree of one section (top-level nodes; children by level)."""
    top: list[Node] = []
    stack: list[tuple[int, Node]] = []
    i, n = 0, len(data)
    while i + 4 <= n:
        head = struct.unpack_from("<I", data, i)[0]
        i += 4
        tag, level, size = head & 0x3FF, (head >> 10) & 0x3FF, head >> 20
        if size == 0xFFF:
            if i + 4 > n:
                break
            size = struct.unpack_from("<I", data, i)[0]
            i += 4
        node = Node(tag, data[i:i + size])
        i += size
        while stack and stack[-1][0] >= level:
            stack.pop()
        (stack[-1][1].children if stack else top).append(node)
        stack.append((level, node))
    return top


def para_text(data: bytes) -> str:
    """PARA_TEXT (UTF-16LE) without its control characters; 10 = line break, 9 = tab."""
    units = struct.unpack(f"<{len(data) // 2}H", data[:len(data) // 2 * 2])
    out: list[int] = []
    i = 0
    while i < len(units):
        c = units[i]
        if c >= 32:
            out.append(c)
            i += 1
        elif c in (0, 10, 13) or 24 <= c <= 31:          # one-unit controls
            if c == 10:
                out.append(10)
            elif c in (30, 31):                           # non-breaking hyphen / fixed-width space
                out.append(0x2D if c == 30 else 0x20)
            i += 1
        else:                                            # inline / extended controls take 8 units
            if c == 9:
                out.append(9)
            i += 8
    return struct.pack(f"<{len(out)}H", *out).decode("utf-16-le", "replace")


def ctrl_id(node: Node) -> str:
    return node.data[:4][::-1].decode("latin-1") if len(node.data) >= 4 else ""


def _paragraph(node: Node, out: list[str]) -> None:
    text = "".join(para_text(c.data) for c in node.children if c.tag == TAG_PARA_TEXT)
    ctrls = [c for c in node.children if c.tag == TAG_CTRL_HEADER]
    # PARA_HEADER byte 11 = break type: 0x04 page break, 0x08 column break (one column here: also a new page)
    brk = len(node.data) > 11 and node.data[11] & 0x0C
    if text.strip() or not ctrls or brk:
        lines = html.escape(text.rstrip()).replace("\t", "&#160;&#160;&#160;&#160;").split("\n")
        if brk and out:
            out.append(PAGE_BREAK)
        out.append("<p>" + ("<br/>".join(lines) or "&#160;") + "</p>")
    for c in ctrls:
        cid = ctrl_id(c)
        if cid == "tbl ":
            out.append(_table(c))
        elif cid not in SKIP_CTRLS:
            _blocks(c.children, out)                      # text boxes and other controls with paragraphs


def _blocks(nodes: list[Node], out: list[str]) -> None:
    for n in nodes:
        if n.tag == TAG_PARA_HEADER:
            _paragraph(n, out)
        elif n.tag != TAG_TABLE:
            _blocks(n.children, out)


def _table(ctrl: Node) -> str:
    cells: list[tuple[int, int, int, int, list[str]]] = []
    cur: list[str] | None = None
    for n in ctrl.children:
        if n.tag == TAG_LIST_HEADER and len(n.data) >= 16:
            col, row, cspan, rspan = struct.unpack_from("<4H", n.data, 8)
            cur = []
            cells.append((row, col, max(1, cspan), max(1, rspan), cur))
        elif n.tag == TAG_PARA_HEADER and cur is not None:
            _paragraph(n, cur)
    if not cells:
        return ""
    rows: dict[int, list] = {}
    for c in cells:
        rows.setdefault(c[0], []).append(c)
    out = ["<table>"]
    for r in sorted(rows):
        out.append("<tr>")
        for _, _, cs, rs, body in sorted(rows[r], key=lambda c: c[1]):
            span = (f' colspan="{cs}"' if cs > 1 else "") + (f' rowspan="{rs}"' if rs > 1 else "")
            out.append(f"<td{span}>{''.join(body)}</td>")
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)


def to_html(data: bytes) -> str:
    """The body of a .hwp 5 file as an HTML document. Raises HwpError with a message for the user."""
    try:
        return _to_html(data)
    except HwpError:
        raise
    except Exception:                                    # damaged file: struct/index/zlib errors
        raise HwpError(tr("err.hwp_unsupported")) from None


def _to_html(data: bytes) -> str:
    cfb = Cfb(data)
    header = cfb.read("FileHeader") or b""
    if not header.startswith(HWP_MAGIC) or len(header) < 40:
        raise HwpError(tr("err.hwp_unsupported"))
    flags = struct.unpack_from("<I", header, 36)[0]
    if flags & 2:
        raise HwpError(tr("err.hwp_password"))
    if flags & 4:
        raise HwpError(tr("err.hwp_distribution"))
    names = sorted((p for p in cfb.paths if p.startswith("BodyText/Section")),
                   key=lambda p: int(p[16:]) if p[16:].isdigit() else 0)
    out: list[str] = []
    for name in names:
        raw = cfb.read(name) or b""
        if flags & 1:
            raw = zlib.decompress(raw, -15)
        _blocks(records(raw), out)
    return ('<!DOCTYPE html><html><head><meta charset="utf-8"/><style>' + CSS + "</style></head><body>"
            + "".join(out) + "</body></html>")
