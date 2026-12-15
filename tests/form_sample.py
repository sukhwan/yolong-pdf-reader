"""Writes a PDF with every kind of form field for the form tests (raw objects, like other programs write them).

python -m tests.form_sample <file.pdf> writes it for manual checks."""
from __future__ import annotations

import sys

import pymupdf

PAGE_H = 842
ON = b"q 0 0 1 rg 2 2 10 10 re f Q"


def _obj(doc, text: str, stream: bytes | None = None) -> int:
    xref = doc.get_new_xref()
    doc.update_object(xref, text)
    if stream is not None:
        doc.update_stream(xref, stream, new=True)
    return xref


def _rect(x: float, y: float, w: float, h: float) -> str:
    """Page coordinates from the top left -> /Rect"""
    return f"/Rect[{x} {PAGE_H - y - h} {x + w} {PAGE_H - y}]"


def _form(doc, stream: bytes) -> int:
    return _obj(doc, "<</Type/XObject/Subtype/Form/BBox[0 0 14 14]>>", stream)


def make_form(path: str, extra: str = "") -> None:
    """Page 1 (from the top): name (text), memo (multi-line), code (comb of 6), agree (check box), color (three
    radio buttons: red, green and, on page 2, blue), city (combo), fruit (list, several), locked (read-only), sign
    (signature), twice (also on page 2). Page 2 also has other.name (nested, centered, no text color) and a check
    box without an appearance (bare); it has /Rotate 90 and its fields stand upright there (/MK /R 90). Page 3 is
    empty. extra = more keys for /AcroForm."""
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page(width=595, height=PAGE_H)
    for k, label in ((60, "Name"), (100, "Memo"), (176, "Code"), (300, "Color"), (336, "City, fruit")):
        doc.load_page(0).insert_text((72, k), label, fontsize=9)
    doc.load_page(1).set_rotation(90)
    pages: dict[int, list[int]] = {0: [], 1: []}
    fields: list[int] = []

    def widget(page: int, keys: str, top: bool = True) -> int:
        x = _obj(doc, f"<</Type/Annot/Subtype/Widget/F 4/P {doc.page_xref(page)} 0 R{keys}>>")
        pages[page].append(x)
        if top:
            fields.append(x)
        return x

    def text(name: str, rect: str, more: str = "") -> int:
        return widget(0, f"/FT/Tx/T({name}){rect}/DA(/Helv 12 Tf 0 0 1 rg)/MK<</BC[0 0 0]>>{more}")

    text("name", _rect(72, 70, 200, 20))
    text("memo", _rect(72, 110, 200, 60), "/Ff 4096")
    text("code", _rect(72, 180, 120, 20), f"/Ff {1 << 24}/MaxLen 6")
    on, off = _form(doc, ON), _form(doc, b"")
    widget(0, f"/FT/Btn/T(agree){_rect(72, 210, 14, 14)}/V/Off/AS/Off/AP<</N<</Yes {on} 0 R/Off {off} 0 R>>>>")
    group = _obj(doc, "<<>>")
    kids = [widget(p, f"/Parent {group} 0 R{_rect(x, 310, 14, 14)}/AS/Off/AP<</N<</{n} {on} 0 R/Off {off} 0 R>>>>",
                   False) for n, p, x in (("red", 0, 72), ("green", 0, 102), ("blue", 1, 72))]
    doc.update_object(group, f"<</FT/Btn/Ff {(1 << 15) | (1 << 14)}/T(color)/V/Off"
                             f"/Kids[{' '.join(f'{k} 0 R' for k in kids)}]>>")
    fields.append(group)
    widget(0, f"/FT/Ch/Ff {1 << 17}/T(city){_rect(72, 340, 120, 20)}/DA(/Helv 0 Tf 0 g)"
              f"/Opt[[(s) {pymupdf.get_pdf_str('서울')}][(b) {pymupdf.get_pdf_str('부산')}](Other)]")
    widget(0, f"/FT/Ch/Ff {1 << 21}/T(fruit){_rect(72, 370, 120, 60)}/DA(/Helv 10 Tf 0 g)/Opt[(Apple)(Pear)(Plum)]")
    text("locked", _rect(72, 440, 120, 20), "/Ff 1/V(fixed)")
    widget(0, f"/FT/Sig/T(sign){_rect(72, 470, 120, 40)}")
    twice = _obj(doc, "<<>>")
    kids = [widget(p, f"/Parent {twice} 0 R{rect}{mk}", False)
            for p, rect, mk in ((0, _rect(72, 520, 150, 20), ""), (1, _rect(72, 520, 20, 150), "/MK<</R 90>>"))]
    doc.update_object(twice, "<</FT/Tx/T(twice)/DA(/Helv 12 Tf 0 g)/Kids[%d 0 R %d 0 R]>>" % tuple(kids))
    fields.append(twice)
    other = _obj(doc, "<<>>")
    kid = widget(1, f"/FT/Tx/T(name)/Q 1/Parent {other} 0 R{_rect(200, 300, 24, 200)}/DA(/Helv 12 Tf)"
                    f"/MK<</R 90/BC[1 0 0]/BG[1 1 0.8]>>", False)
    doc.update_object(other, f"<</T(other)/Kids[{kid} 0 R]>>")
    fields.append(other)
    widget(1, f"/FT/Btn/T(bare){_rect(300, 300, 14, 14)}/MK<</R 90/BC[0 0 0]>>")
    for p, xrefs in pages.items():
        doc.xref_set_key(doc.page_xref(p), "Annots", f"[{' '.join(f'{x} 0 R' for x in xrefs)}]")
    helv = _obj(doc, "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>")
    acro = _obj(doc, f"<</Fields[{' '.join(f'{x} 0 R' for x in fields)}]/DA(/Helv 0 Tf 0 g)"
                     f"/DR<</Font<</Helv {helv} 0 R>>>>{extra}>>")
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm", f"{acro} 0 R")
    doc.save(path)
    doc.close()


if __name__ == "__main__":
    make_form(sys.argv[1])
