""".hwp 5 documents: text and tables read without Hancom Office (core.hwp), opened like .hwpx (in-memory PDF).
make_hwp() writes a minimal compound file with the same record layout Hangul writes."""
import os
import struct
import tempfile
import unittest
import zlib

import pymupdf

from core import hwp
from core.document import DocumentError, PdfDocument
from core.i18n import set_language, tr

END, FREE, FATSECT = 0xFFFFFFFE, 0xFFFFFFFF, 0xFFFFFFFD


def rec(tag: int, level: int, data: bytes = b"") -> bytes:
    if len(data) >= 0xFFF:
        return struct.pack("<II", tag | level << 10 | 0xFFF << 20, len(data)) + data
    return struct.pack("<I", tag | level << 10 | len(data) << 20) + data


def para(text: str, level: int = 0, page_break: bool = False, extra: bytes = b"") -> bytes:
    """A paragraph; extra = control records (level + 1) that follow its text."""
    head = struct.pack("<IIHBB", len(text), 0, 0, 0, 0x04 if page_break else 0)
    return rec(hwp.TAG_PARA_HEADER, level, head) + rec(hwp.TAG_PARA_TEXT, level + 1,
                                                       (text + "\r").encode("utf-16-le")) + extra


def table(rows, level: int = 0) -> bytes:
    """rows = [[(text, colspan), ...], ...]; a paragraph holding one table control."""
    ext = struct.pack("<8H", 11, 0x6274, 0x206C, 0, 0, 0, 0, 11)   # extended control char (8 units)
    head = struct.pack("<IIHBB", 9, 0, 0, 0, 0)
    out = rec(hwp.TAG_PARA_HEADER, level, head) + rec(hwp.TAG_PARA_TEXT, level + 1, ext + "\r".encode("utf-16-le"))
    cols = max(sum(cs for _, cs in r) for r in rows)
    body = rec(hwp.TAG_TABLE, level + 2, struct.pack("<IHH", 0, len(rows), cols))
    for r, cells in enumerate(rows):
        c = 0
        for text, cs in cells:
            body += rec(hwp.TAG_LIST_HEADER, level + 2, struct.pack("<HHI4HII", 1, 0, 0, c, r, cs, 1, 1000, 500))
            body += para(text, level + 2)
            c += cs
    return out + rec(hwp.TAG_CTRL_HEADER, level + 1, b" lbt" + bytes(8)) + body


def cfb(streams: dict[str, bytes]) -> bytes:
    """Minimal compound file (512-byte sectors, no mini stream): root, FileHeader, BodyText/<name>..."""
    names = [n for n in streams if "/" not in n]
    body = [n for n in streams if n.startswith("BodyText/")]
    entries = [("Root Entry", 5)] + [(n, 2) for n in names] + [("BodyText", 1)] + [(n[9:], 2) for n in body]
    data_order = names + body
    sectors, fat = [], [FATSECT]
    n_dir = (len(entries) * 128 + 511) // 512
    dir_start = 1
    fat += [dir_start + i + 1 for i in range(n_dir - 1)] + [END]
    starts = {}
    nxt = 1 + n_dir
    for n in data_order:
        d = streams[n]
        k = max(1, (len(d) + 511) // 512)
        starts[n] = nxt
        fat += [nxt + i + 1 for i in range(k - 1)] + [END]
        sectors.append(d + bytes(k * 512 - len(d)))
        nxt += k
    assert len(fat) <= 128
    fat_sector = struct.pack("<128I", *(fat + [FREE] * (128 - len(fat))))

    def entry(name, kind, child=FREE, right=FREE, start=END, size=0):
        raw = name.encode("utf-16-le") + b"\0\0"
        return (raw + bytes(64 - len(raw)) + struct.pack("<HBB", len(raw), kind, 1)
                + struct.pack("<III", FREE, right, child) + bytes(36) + struct.pack("<III", start, size, 0))

    ids = {name: i for i, (name, _) in enumerate(entries)}
    top = names + ["BodyText"]
    sub = [n[9:] for n in body]
    dirs = b""
    for i, (name, kind) in enumerate(entries):
        if kind == 5:
            dirs += entry(name, 5, child=ids[top[0]], start=END)
        elif name == "BodyText":
            k = top.index(name)
            dirs += entry(name, 1, child=ids[sub[0]], right=ids[top[k + 1]] if k + 1 < len(top) else FREE)
        else:
            full = name if name in names else "BodyText/" + name
            group = top if name in names else sub
            k = group.index(name)
            right = ids[group[k + 1]] if k + 1 < len(group) else FREE
            dirs += entry(name, 2, right=right, start=starts[full], size=len(streams[full]))
    dirs += bytes(n_dir * 512 - len(dirs))
    header = (hwp.CFB_MAGIC + bytes(16) + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + bytes(6)
              + struct.pack("<IIIIIIIII", 0, 1, dir_start, 0, 0, END, 0, END, 0)
              + struct.pack("<109I", 0, *([FREE] * 108)))
    return header + fat_sector + dirs + b"".join(sectors)


def make_hwp(path: str, sections, flags: int = 1) -> None:
    """sections = record bytes per section; flags bit 0 = compressed, 1 = password, 2 = distribution."""
    header = hwp.HWP_MAGIC + bytes(32 - len(hwp.HWP_MAGIC)) + struct.pack("<II", 0x05010000, flags) + bytes(216)
    streams = {"FileHeader": header}
    for i, s in enumerate(sections):
        if flags & 1:
            c = zlib.compressobj(wbits=-15)
            s = c.compress(s) + c.flush()
        streams[f"BodyText/Section{i}"] = s
    with open(path, "wb") as f:
        f.write(cfb(streams))


SAMPLE = [para("첫 문단 hwp marker") + para("둘째 줄\n바뀐 줄\t탭")
          + table([[("항목", 1), ("내용", 1)], [("합친 칸", 2)]]),
          para("새 쪽", page_break=True)]


class HwpTest(unittest.TestCase):
    def setUp(self):
        set_language("ko")
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "doc.hwp")

    def tearDown(self):
        self.tmp.cleanup()

    def test_text_and_tables(self):
        make_hwp(self.path, SAMPLE)
        with open(self.path, "rb") as f:
            out = hwp.to_html(f.read())
        self.assertIn("<p>첫 문단 hwp marker</p>", out)
        self.assertIn("둘째 줄<br/>바뀐 줄", out)
        self.assertIn("<td><p>항목</p></td><td><p>내용</p></td>", out)
        self.assertIn('<td colspan="2"><p>합친 칸</p></td>', out)
        self.assertIn(hwp.PAGE_BREAK + "<p>새 쪽</p>", out)       # section 2 starts with a page break
        self.assertNotIn("\r", out)

    def test_uncompressed_and_refused(self):
        make_hwp(self.path, SAMPLE, flags=0)
        with open(self.path, "rb") as f:
            self.assertIn("hwp marker", hwp.to_html(f.read()))
        for flags, key in ((1 | 2, "err.hwp_password"), (1 | 4, "err.hwp_distribution")):
            make_hwp(self.path, SAMPLE, flags=flags)
            with self.assertRaises(DocumentError) as cm:
                PdfDocument(self.path)
            self.assertEqual(str(cm.exception), tr(key))
        with open(self.path, "r+b") as f:                         # damaged body
            data = bytearray(f.read())
            data[-300:] = bytes(300)
        with open(self.path, "wb") as f:
            f.write(data[:700])
        with self.assertRaises(DocumentError) as cm:
            PdfDocument(self.path)
        self.assertEqual(str(cm.exception), tr("err.hwp_unsupported"))

    def test_opens_as_pdf(self):
        make_hwp(self.path, SAMPLE)
        doc = PdfDocument(self.path)
        try:
            self.assertTrue(doc.converted)                       # Save goes to a new .pdf
            self.assertEqual(doc.page_count, 2)
            copy = doc.reopen()                                  # render/search threads
            self.assertEqual(copy.page_count, 2)
            copy.close()
            out = os.path.join(self.tmp.name, "doc.pdf")
            doc.save(out)
        finally:
            doc.close()
        with pymupdf.open(out) as d:
            self.assertIn("hwp marker", d[0].get_text())
            self.assertIn("합친 칸", d[0].get_text())
            self.assertIn("새 쪽", d[1].get_text())


if __name__ == "__main__":
    unittest.main()
