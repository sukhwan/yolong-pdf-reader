"""Filling in PDF forms (AcroForm, session 19.6) -- independent of Qt; PyMuPDF is imported lazily.

The source PDF is never touched: a value typed in is a FormFill(idx, value, on) in PageRef.annots of every page that
shows the field (idx = position among the page's widgets, the same in reopen() and insert_pdf() copies and after
select()), so undo, page moves, rotation, printing and saving work like for the other annotations. write() puts the
values into an output document (the saved file, or the scratch copy of a page for drawing).

Appearance: a viewer shows a field's appearance stream, not its value. MuPDF's own stream for Korean text refers to a
"Batang" font that is not in the file, so write() makes the streams itself: text set in the note fonts (NanumGothic,
else Noto Sans) on a scratch page, the fonts subset there, and the page's content and resources copied into the field's
appearance. Check boxes and radio buttons only switch between the appearances they have.

Not supported: JavaScript (calculated fields, number formats) and XFA. Signature fields, push buttons, file choosers
and read-only fields are left alone.
"""
from __future__ import annotations

import re
from typing import NamedTuple

from core.annotations import FormFill, PagesAnnotCmd, font, runs

TEXT, CHECK, RADIO, COMBO, LIST = "text", "check", "radio", "combo", "list"
BUTTONS = (CHECK, RADIO)
OFF = "Off"
MIN_SIZE, MAX_AUTO = 4.0, 12.0         # points: smallest text; automatic size of multi-line text and lists
LINE = 1.2                             # line height as a factor of the font size
PICKED = "0.6 0.757 0.855 rg"          # background of the selected rows of a list


class FormField(NamedTuple):
    """A field that can be filled in, as shown by one widget of a page."""
    idx: int                 # position among the widgets of the page
    field: int               # xref of the field: the same for every widget showing it
    kind: str
    rect: tuple              # source page as displayed (its own /Rotate applied), points
    value: "str | tuple"     # text, state of a button ("Off" or its `on`), export value(s) of a choice
    on: str = ""             # buttons: name of the checked state
    options: tuple = ()      # choices: (export value, label)
    shared: bool = False     # more than one widget shows the field (radio buttons, repeated fields)
    multiline: bool = False
    password: bool = False
    editable: bool = False   # combo box that takes other text too
    multi: bool = False      # list that takes several choices
    maxlen: int = 0
    size: float = 0.0        # font size, 0 = automatic
    align: int = 0           # 0 left, 1 center, 2 right

    @property
    def checked(self) -> bool:
        return self.value == self.on

    @property
    def shown(self) -> str:
        """The value of a text field or combo box as a reader sees it."""
        return dict(self.options).get(self.value, self.value)


# ---------------- Reading ----------------
def _pdf(doc):
    import pymupdf
    return pymupdf.mupdf.pdf_document_from_fz_document(doc)


def _widgets(page) -> list[int]:
    """xrefs of the page's widgets (0 for one that is no object of its own)."""
    import pymupdf
    return [x for x, kind, _ in page.annot_xrefs() if kind == pymupdf.PDF_ANNOT_WIDGET]


def _inherited(obj, key: str):
    """Value of key from a widget or the fields above it (None if nobody has it)."""
    for _ in range(32):
        v = obj.pdf_dict_gets(key)
        if not v.pdf_is_null():
            return v
        obj = obj.pdf_dict_gets("Parent")
        if not obj.pdf_is_dict():
            return None
    return None


def _field_of(obj):
    """The field a widget belongs to: itself, or the first one above it that has a name."""
    node = obj
    for _ in range(32):
        parent = node.pdf_dict_gets("Parent")
        if not node.pdf_dict_gets("T").pdf_is_null() or not parent.pdf_is_dict():
            return node
        node = parent
    return obj


def _int(v) -> int:
    return v.pdf_to_int() if v is not None else 0


def _str(v) -> str:
    return v.pdf_to_text_string().replace("\r\n", "\n").replace("\r", "\n") if v is not None else ""


def _name(v) -> str:
    return v.pdf_to_name() if v is not None else ""


def _kind(obj) -> str:
    """"" for fields that are not filled in here."""
    ft = _name(_inherited(obj, "FT"))
    flags = _int(_inherited(obj, "Ff"))
    if flags & 1 or _int(obj.pdf_dict_gets("F")) & 64:       # read-only
        return ""
    if ft == "Tx":
        return "" if flags & (1 << 20) else TEXT             # file chooser
    if ft == "Btn":
        return "" if flags & (1 << 16) else RADIO if flags & (1 << 15) else CHECK
    return (COMBO if flags & (1 << 17) else LIST) if ft == "Ch" else ""


def _states(obj) -> list[str]:
    """Names of the appearances a button has."""
    n = obj.pdf_dict_gets("AP").pdf_dict_gets("N")
    if not n.pdf_is_dict() or n.pdf_is_stream():
        return []
    return [n.pdf_dict_get_key(i).pdf_to_name() for i in range(n.pdf_dict_len())]


def _on_state(obj, kind: str) -> str:
    on = next((s for s in _states(obj) if s != OFF), "") or _name(obj.pdf_dict_gets("AS"))
    if not on or on == OFF:
        on = f"Choice{obj.pdf_to_num()}" if kind == RADIO else "Yes"
    return on


def _options(obj) -> tuple:
    opt = _inherited(obj, "Opt")
    out = []
    for i in range(opt.pdf_array_len() if opt is not None else 0):
        o = opt.pdf_array_get(i)
        if o.pdf_is_array():
            out.append((_str(o.pdf_array_get(0)), _str(o.pdf_array_get(1))))
        else:
            out.append((_str(o), _str(o)))
    return tuple(out)


def _value(obj, kind: str):
    v = _inherited(obj, "V")
    if kind in BUTTONS:
        state = _name(obj.pdf_dict_gets("AS")) or _name(v)
        return state if state and state == _on_state(obj, kind) else OFF
    if kind == LIST:
        if v is None:
            return ()
        return tuple(_str(v.pdf_array_get(i)) for i in range(v.pdf_array_len())) if v.pdf_is_array() else (_str(v),)
    return _str(v)


def _da(doc, obj) -> tuple[float, tuple]:
    """Font size (0 = automatic) and color of a field's default appearance string."""
    v = _inherited(obj, "DA")
    text = _str(v) if v is not None else doc.xref_get_key(doc.pdf_catalog(), "AcroForm/DA")[1]
    num = r"([-+]?\d*\.?\d+)"
    size = re.search(num + r"\s+Tf\b", text)
    color = (0.0,)
    for op, n in (("g", 1), ("rg", 3), ("k", 4)):
        m = re.search(r"\s+".join([num] * n) + rf"\s+{op}\b", text)
        if m:
            color = tuple(min(1.0, max(0.0, float(x))) for x in m.groups())
    return abs(float(size[1])) if size else 0.0, color


def _box(v) -> tuple:
    x = [v.pdf_array_get(i).pdf_to_real() for i in range(4)]
    return min(x[0], x[2]), min(x[1], x[3]), max(x[0], x[2]), max(x[1], x[3])


def list_fields(doc, page, to_pdf) -> list[FormField]:
    """The fields of page that can be filled in. to_pdf: displayed page coordinates -> PDF coordinates."""
    import pymupdf
    if not doc.is_form_pdf:
        return []
    out, pdf = [], _pdf(doc)
    for idx, xref in enumerate(_widgets(page)):
        if not xref:
            continue
        obj = pymupdf.mupdf.pdf_load_object(pdf, xref)
        kind = _kind(obj)
        box = _box(obj.pdf_dict_gets("Rect"))
        if not kind or _int(obj.pdf_dict_gets("F")) & (2 | 32) or box[2] - box[0] < 1 or box[3] - box[1] < 1:
            continue                                         # hidden or without a place on the page
        flags = _int(_inherited(obj, "Ff"))
        field = _field_of(obj)
        out.append(FormField(
            idx, field.pdf_to_num() or xref, kind, tuple(pymupdf.Rect(box) * ~to_pdf), _value(obj, kind),
            on=_on_state(obj, kind) if kind in BUTTONS else "",
            options=_options(obj) if kind in (COMBO, LIST) else (),
            shared=field.pdf_dict_gets("Kids").pdf_array_len() > 1,
            multiline=kind == TEXT and bool(flags & (1 << 12)),
            password=kind == TEXT and bool(flags & (1 << 13)),
            editable=kind == COMBO and bool(flags & (1 << 18)),
            multi=kind == LIST and bool(flags & (1 << 21)),
            maxlen=max(0, _int(_inherited(obj, "MaxLen"))) if kind == TEXT else 0,
            size=_da(doc, obj)[0], align=_int(_inherited(obj, "Q"))))
    return out


# ---------------- Layout of the text ----------------
_advance: dict[str, float] = {}


def _width(text: str) -> float:
    """Width of text at font size 1."""
    total = 0.0
    for ch in text:
        w = _advance.get(ch)
        if w is None:
            w = _advance[ch] = runs(ch)[0][1].text_length(ch, fontsize=1)
        total += w
    return total


def _wrap(text: str, width: float) -> list[str]:
    """Lines of text at most width wide (font size 1), broken at spaces, else (Korean, long words) anywhere."""
    out = []
    for para in text.split("\n"):
        start, space, used, i = 0, -1, 0.0, 0
        while i < len(para):
            used += _width(para[i])
            if para[i] == " ":
                space = i
            elif used > width and i > start:
                cut = space + 1 if space >= start else i
                out.append(para[start:cut].rstrip())
                start = i = cut
                space, used = -1, 0.0
                continue
            i += 1
        out.append(para[start:])
    return out


def fit_text(text: str, width: float, height: float, size: float, multiline: bool) -> tuple[float, list[str]]:
    """(font size, lines) for text in a box. size 0 = automatic. Text that doesn't fit is made smaller, so that
    nothing typed is hidden on paper."""
    width, height = max(1.0, width), max(1.0, height)
    if not multiline:
        line = text.replace("\n", " ")
        size = size or max(MIN_SIZE, height / LINE)
        return max(min(MIN_SIZE, size), min(size, width / (_width(line) or 1e-6))), [line]
    size = size or MAX_AUTO
    while True:
        lines = _wrap(text, width / size)
        if size <= MIN_SIZE or len(lines) * LINE * size <= height:
            return size, lines
        size = max(MIN_SIZE, size * 0.95)


# ---------------- Writing ----------------
def write(doc, items) -> None:
    """Put values into doc for good: items = [(page index, [FormFill, ...])]."""
    import pymupdf
    pdf, texts, done = _pdf(doc), [], set()

    def put(xref: int, value=None, on: str = "") -> None:
        """Set a field to value (None: only draw what it has)."""
        obj = pymupdf.mupdf.pdf_load_object(pdf, xref)
        kind = _kind(obj)
        if not kind and value is not None:
            return
        done.add(xref)
        if value is not None:
            _set_value(pdf, obj, kind, value)
        if kind in BUTTONS:
            _switch(doc, obj, kind, _value(obj, kind) if value is None else value, on or _on_state(obj, kind))
        elif _name(_inherited(obj, "FT")) in ("Tx", "Ch"):
            texts.append(obj)

    for i, fills in items:
        if not fills:
            continue
        xrefs = _widgets(doc.load_page(i))
        for f in fills:
            if 0 <= f.idx < len(xrefs) and xrefs[f.idx]:
                put(xrefs[f.idx], f.value, f.on)
    if not done:
        return
    # (not with xref_set_key: it writes a wrong value for a path through an indirect /AcroForm)
    root = pdf.pdf_trailer().pdf_dict_gets("Root")
    form, perms = root.pdf_dict_gets("AcroForm"), root.pdf_dict_gets("Perms")
    if form.pdf_dict_gets("NeedAppearances").pdf_to_bool():
        # "viewer, draw every field yourself" would replace our text with the viewer's: draw the missing ones here
        for page in doc:
            for xref in _widgets(page):
                if xref and xref not in done and doc.xref_get_key(xref, "AP/N")[0] == "null":
                    put(xref)
        form.pdf_dict_dels("NeedAppearances")
    if form.pdf_is_dict():
        form.pdf_dict_dels("XFA")                            # a second copy of the form with the old values
    if perms.pdf_is_dict():
        for key in ("UR3", "UR"):       # usage rights signed by Adobe: no longer valid in a changed file, and Acrobat
            perms.pdf_dict_dels(key)                         # would refuse to fill in the form
    if texts:
        _draw_texts(doc, pdf, texts)


def _set_value(pdf, obj, kind: str, value) -> None:
    import pymupdf
    mupdf = pymupdf.mupdf
    field = _field_of(obj)
    for node in (obj, field):
        for key in ("V", "RV", "I"):                         # RV: the value as rich text, I: selected rows
            node.pdf_dict_dels(key)
    if kind in BUTTONS:
        field.pdf_dict_puts("V", mupdf.pdf_new_name(value))
    elif kind == LIST and len(value) != 1:
        if value:
            array = mupdf.pdf_new_array(pdf, len(value))
            for v in value:
                array.pdf_array_push(mupdf.pdf_new_text_string(v))
            field.pdf_dict_puts("V", array)
    else:
        field.pdf_dict_puts("V", mupdf.pdf_new_text_string(value[0] if kind == LIST else value))


def _look(obj) -> tuple[float, float, int, float, bytes]:
    """(width, height, rotation, border width, background and border) of a field, upright as its reader sees it."""
    x0, y0, x1, y1 = _box(obj.pdf_dict_gets("Rect"))
    mk = obj.pdf_dict_gets("MK")
    turn = _int(mk.pdf_dict_gets("R")) % 360 // 90 * 90
    w, h = (y1 - y0, x1 - x0) if turn % 180 else (x1 - x0, y1 - y0)
    style = obj.pdf_dict_gets("BS")
    line = style.pdf_dict_gets("W")
    edge = line.pdf_to_real() if line.pdf_is_number() else 1.0

    def color(key: str, ops: tuple) -> str:
        c = mk.pdf_dict_gets(key)
        n = c.pdf_array_len()
        if n not in (1, 3, 4):
            return ""
        return " ".join(f"{c.pdf_array_get(i).pdf_to_real():g}" for i in range(n)) + f" {ops[n]}"

    fill = color("BG", ("", "g", "", "rg", "k"))
    stroke = color("BC", ("", "G", "", "RG", "K")) if edge > 0 else ""
    look = f"q {fill} 0 0 {w:g} {h:g} re f Q\n" if fill else ""
    if stroke and _name(style.pdf_dict_gets("S")) == "U":
        look += f"q {stroke} {edge:g} w 0 {edge / 2:g} m {w:g} {edge / 2:g} l S Q\n"
    elif stroke:
        look += f"q {stroke} {edge:g} w {edge / 2:g} {edge / 2:g} {w - edge:g} {h - edge:g} re S Q\n"
    return w, h, turn, edge if stroke else 0.0, look.encode()


def _new_form(doc, w: float, h: float, turn: int, stream: bytes) -> int:
    """An appearance stream drawn upright (w x h) for a field turned by turn degrees."""
    matrix = {0: "[1 0 0 1 0 0]", 90: f"[0 1 -1 0 {h:g} 0]", 180: f"[-1 0 0 -1 {w:g} {h:g}]",
              270: f"[0 -1 1 0 0 {w:g}]"}[turn]
    xref = doc.get_new_xref()
    doc.update_object(xref, f"<</Type/XObject/Subtype/Form/BBox[0 0 {w:g} {h:g}]/Matrix{matrix}/Resources<<>>>>")
    doc.update_stream(xref, stream, new=True)
    return xref


def _switch(doc, obj, kind: str, value: str, on: str) -> None:
    """Show a button checked (value is its own state) or not. One without appearances gets a plain pair."""
    import pymupdf
    mupdf = pymupdf.mupdf
    if not any(s != OFF for s in _states(obj)):
        pdf = _pdf(doc)
        w, h, turn, edge, look = _look(obj)
        s = min(w, h)
        x, y = (w - s) / 2, (h - s) / 2
        if kind == RADIO:
            mark = f"q 0 G 1 J {s * 0.5:g} w {w / 2:g} {h / 2:g} m {w / 2:g} {h / 2:g} l S Q\n"
        else:
            pts = [(x + s * a, y + s * b) for a, b in ((0.2, 0.5), (0.42, 0.24), (0.8, 0.78))]
            mark = "q 0 G 1 J 1 j %g w %g %g m %g %g l %g %g l S Q\n" % (max(0.8, s * 0.11), *sum(pts, ()))
        states = mupdf.pdf_new_dict(pdf, 2)
        for name, stream in ((on, look + mark.encode()), (OFF, look)):
            states.pdf_dict_put(mupdf.pdf_new_name(name),
                                mupdf.pdf_new_indirect(pdf, _new_form(doc, w, h, turn, stream), 0))
        ap = mupdf.pdf_new_dict(pdf, 1)
        ap.pdf_dict_puts("N", states)
        obj.pdf_dict_puts("AP", ap)
    obj.pdf_dict_puts("AS", mupdf.pdf_new_name(value if value in _states(obj) else OFF))


def _draw_texts(doc, pdf, objs) -> None:
    """New appearance streams for text fields and choices, all from one scratch document (fonts stored once)."""
    import pymupdf
    mupdf = pymupdf.mupdf
    scratch = pymupdf.open()
    try:
        parts = [_draw_text(doc, scratch, obj) for obj in objs]
        scratch.subset_fonts()
        graft = mupdf.pdf_new_graft_map(pdf)
        for k, (obj, (w, h, turn, before)) in enumerate(zip(objs, parts)):
            page = scratch.load_page(k)
            xref = _new_form(doc, w, h, turn, before + page.read_contents() + b"\nQ\nEMC\n")
            res = mupdf.pdf_load_object(_pdf(scratch), page.xref).pdf_dict_gets("Resources")
            mupdf.pdf_load_object(pdf, xref).pdf_dict_puts("Resources", graft.pdf_graft_mapped_object(res))
            ap = mupdf.pdf_new_dict(pdf, 1)
            ap.pdf_dict_puts("N", mupdf.pdf_new_indirect(pdf, xref, 0))
            obj.pdf_dict_puts("AP", ap)
    finally:
        scratch.close()


def _draw_text(doc, scratch, obj) -> tuple[float, float, int, bytes]:
    """Set the text of a field on a new scratch page of its (upright) size. Returns width, height, rotation and the
    start of the stream: background, border, clip, selected rows."""
    flags = _int(_inherited(obj, "Ff"))
    kind = TEXT
    if _name(_inherited(obj, "FT")) == "Ch":
        kind = COMBO if flags & (1 << 17) else LIST
    w, h, turn, edge, look = _look(obj)
    size, color = _da(doc, obj)
    align = _int(_inherited(obj, "Q"))
    pad = edge + 2
    page = scratch.new_page(width=max(w, 1), height=max(h, 1))
    middle = (font().ascender + font().descender) / 2        # baseline below the middle of a line, at size 1
    used: set = set()
    rows = ""

    def put(text: str, mid: float, x0: float = pad, room: float = w - 2 * pad, q: int = align) -> None:
        """One line with its middle at mid, counted from the top."""
        x = x0 + max(0.0, room - _width(text) * size) * {1: 0.5, 2: 1.0}.get(q, 0.0)
        for name, f, part in runs(text):
            if name not in used:
                page.insert_font(fontname=name, fontbuffer=f.buffer)
                used.add(name)
            page.insert_text((x, mid + middle * size), part, fontsize=size, fontname=name, color=color)
            x += _width(part) * size

    value = _value(obj, kind)
    if kind == LIST:
        size = size or MAX_AUTO
        step, options = size * LINE, _options(obj)
        picked = [i for i, (export, _) in enumerate(options) if export in value]
        fit = max(1, int((h - 2 * edge) / step))
        top = max(0, min(_int(_inherited(obj, "TI")), len(options) - fit))
        if picked and not top <= picked[0] < top + fit:      # scroll to the first choice
            top = max(0, min(picked[0], len(options) - fit))
        for k, (_, label) in enumerate(options[top:top + fit + 1]):
            y = edge + k * step
            if top + k in picked:
                rows += f"q {PICKED} {edge:g} {h - y - step:g} {w - 2 * edge:g} {step:g} re f Q\n"
            put(label, y + step / 2)
    else:
        text = dict(_options(obj)).get(value, value) if kind == COMBO else value
        text = "".join(ch if ch == "\n" or ch >= " " else " " for ch in text)
        maxlen = _int(_inherited(obj, "MaxLen"))
        multiline = kind == TEXT and bool(flags & (1 << 12))
        password = kind == TEXT and bool(flags & (1 << 13))
        if password:
            text = "*" * len(text)
        if kind == TEXT and flags & (1 << 24) and maxlen > 0 and not multiline and not password:
            cell = w / maxlen                                # comb: one cell per character
            text = text[:maxlen]
            size = min(size or h / LINE, h / LINE, cell / max([0.5] + [_width(ch) for ch in text]))
            first = {1: (maxlen - len(text)) // 2, 2: maxlen - len(text)}.get(align, 0)
            for i, ch in enumerate(text):
                put(ch, h / 2, (first + i) * cell, cell, 1)
            if edge:                                         # lines between the cells, in the color of the border
                color_op = re.search(rb"q ([^q]* (?:G|RG|K)) ", look)[1].decode()
                rows += f"q {color_op} {edge:g} w " + " ".join(
                    f"{i * cell:g} 0 m {i * cell:g} {h:g} l" for i in range(1, maxlen)) + " S Q\n"
        else:
            size, lines = fit_text(text, w - 2 * pad, h - 2 * (pad if multiline else edge), size, multiline)
            for i, line in enumerate(lines):
                put(line, pad + (i + 0.5) * LINE * size if multiline else h / 2)
    clip = f"/Tx BMC\nq {edge:g} {edge:g} {w - 2 * edge:g} {h - 2 * edge:g} re W n\n"
    return w, h, turn, look + (clip + rows).encode()


def select_pages(doc, order) -> None:
    """doc.select(order) that keeps the form: MuPDF drops /AcroForm, and without it the fields are dead."""
    import pymupdf
    kind, acro = doc.xref_get_key(doc.pdf_catalog(), "AcroForm") if doc.is_form_pdf else ("null", "")
    if kind == "xref":
        acro = doc.xref_object(int(acro.split()[0]), compressed=True)
    doc.select(order)
    if kind not in ("xref", "dict"):
        return
    pdf, tops = _pdf(doc), []
    for page in doc:
        for xref in _widgets(page):
            if not xref:
                continue
            obj = pymupdf.mupdf.pdf_load_object(pdf, xref)
            while obj.pdf_dict_gets("Parent").pdf_is_dict():
                obj = obj.pdf_dict_gets("Parent")
                xref = obj.pdf_to_num() or xref
            if xref not in tops:
                tops.append(xref)
    if tops:
        new = doc.get_new_xref()
        doc.update_object(new, acro)
        doc.xref_set_key(new, "Fields", f"[{' '.join(f'{x} 0 R' for x in tops)}]")
        doc.xref_set_key(new, "CO", "null")                  # order of calculations: may name deleted fields
        doc.xref_set_key(doc.pdf_catalog(), "AcroForm", f"{new} 0 R")


def copy_fields(out, items) -> None:
    """Copy the form fields of pages put into out with insert_pdf(widgets=False): items = [(page of out, source
    document, page of the source)]. Not left to insert_pdf: it empties the field list of the source (so the next
    call finds no fields at all), gives a field on two pages to only one of them, and copies every page its other
    widgets are on into the file."""
    import pymupdf
    mupdf, pdf = pymupdf.mupdf, _pdf(out)
    sources = []
    for _, doc, _ in items:
        if doc.is_form_pdf and not any(doc is d for d in sources):
            sources.append(doc)
    if not sources:
        return
    tops = mupdf.pdf_new_array(pdf, 8)
    acro = mupdf.pdf_add_object(pdf, mupdf.pdf_new_dict(pdf, 4))
    names: set = set()

    def ref(obj):
        return mupdf.pdf_new_indirect(pdf, obj.pdf_to_num(), 0)

    def add_kid(parent, obj) -> None:
        kids = parent.pdf_dict_gets("Kids") if parent is not None else tops
        if not kids.pdf_is_array():
            parent.pdf_dict_puts("Kids", mupdf.pdf_new_array(pdf, 2))
            kids = parent.pdf_dict_gets("Kids")
        kids.pdf_array_push(ref(obj))
        if parent is not None:
            obj.pdf_dict_puts("Parent", ref(parent))

    for doc in sources:
        src, graft = _pdf(doc), mupdf.pdf_new_graft_map(pdf)
        form = src.pdf_trailer().pdf_dict_gets("Root").pdf_dict_gets("AcroForm")
        made: dict = {}                          # xref of a field in the source -> its copy

        def copy(obj):
            new = mupdf.pdf_new_dict(pdf, 12)
            signature = _name(_inherited(obj, "FT")) == "Sig"
            for i in range(obj.pdf_dict_len()):
                key = obj.pdf_dict_get_key(i)
                value, name = obj.pdf_dict_get_val(i), key.pdf_to_name()
                if name in ("P", "Parent", "Kids", "StructParent") or (signature and name == "V") or (
                        name == "A" and _name(value.pdf_dict_gets("S")) == "GoTo"):
                    continue                     # refer to pages (a signature is broken by the copy anyway)
                new.pdf_dict_put(key, graft.pdf_graft_mapped_object(value))
            return mupdf.pdf_add_object(pdf, new)

        def add(obj):
            """Copy a widget and the fields above it, and hang it into the tree. (A loop: a function calling itself
            would keep the source file open until the next garbage collection.)"""
            widget = new = copy(obj)
            while (parent := obj.pdf_dict_gets("Parent")).pdf_is_dict():
                no = parent.pdf_to_num()
                if no in made:
                    add_kid(made[no], new)
                    return widget
                made[no] = copy(parent)
                add_kid(made[no], new)
                obj, new = parent, made[no]
            name = _str(new.pdf_dict_gets("T"))
            if name in names:                    # the same name in two files: other fields
                name += f" [{new.pdf_to_num()}]"
                new.pdf_dict_puts("T", mupdf.pdf_new_text_string(name))
            names.add(name)
            for key in ("DA", "Q"):              # defaults of this file's form
                value = form.pdf_dict_gets(key)
                if not value.pdf_is_null() and new.pdf_dict_gets(key).pdf_is_null():
                    new.pdf_dict_puts(key, graft.pdf_graft_mapped_object(value))
            add_kid(None, new)
            return widget

        for k, d, no in items:
            xrefs = _widgets(doc.load_page(no)) if d is doc else ()
            if not xrefs:
                continue
            page = mupdf.pdf_load_object(pdf, out.page_xref(k))
            if not page.pdf_dict_gets("Annots").pdf_is_array():
                page.pdf_dict_puts("Annots", mupdf.pdf_new_array(pdf, len(xrefs)))
            for xref in xrefs:
                obj = mupdf.pdf_load_object(src, xref) if xref else mupdf.pdf_new_dict(src, 1)
                new = add(obj)
                new.pdf_dict_puts("P", ref(page))
                page.pdf_dict_gets("Annots").pdf_array_push(ref(new))
        for key in ("DA", "DR", "Q", "NeedAppearances"):
            value = form.pdf_dict_gets(key)
            have = acro.pdf_dict_gets(key)
            if not value.pdf_is_null() and (have.pdf_is_null() or (key[0] == "N" and value.pdf_to_bool())):
                acro.pdf_dict_puts(key, graft.pdf_graft_mapped_object(value))
            elif key == "DR" and have.pdf_is_dict():
                mine, other = have.pdf_dict_gets("Font"), value.pdf_dict_gets("Font")
                for i in range(other.pdf_dict_len() if mine.pdf_is_dict() else 0):
                    if mine.pdf_dict_get(other.pdf_dict_get_key(i)).pdf_is_null():
                        mine.pdf_dict_put(other.pdf_dict_get_key(i),
                                          graft.pdf_graft_mapped_object(other.pdf_dict_get_val(i)))
    if tops.pdf_array_len():
        acro.pdf_dict_puts("Fields", tops)
        out.xref_set_key(out.pdf_catalog(), "AcroForm", f"{acro.pdf_to_num()} 0 R")


# ---------------- PdfDocument ----------------
class FormsMixin:
    """The form side of PdfDocument (fields by page index, display coordinates)."""

    def _source_fields(self, ref) -> list[FormField]:
        """Fields of a source page as they are in the file (cached)."""
        if ref.blank or not self._docs[ref.source].is_form_pdf:
            return []
        key = (ref.source, ref.src)
        found = self._forms.get(key)
        if found is None:
            page = self._docs[ref.source].load_page(ref.src)
            found = self._forms[key] = list_fields(self._docs[ref.source], page, self._page_to_pdf(page))
        return found

    def form_fields(self, index: int) -> list[FormField]:
        """The fields of page index that can be filled in, with the values typed so far."""
        ref = self.pages[index]
        found = self._source_fields(ref)
        fills = {a.idx: a for a in ref.annots if isinstance(a, FormFill)}
        if not found or not fills:
            return found
        out = []
        for f in found:
            value = fills[f.idx].value if f.idx in fills else f.value
            out.append(f._replace(value=OFF if f.kind in BUTTONS and value != f.on else value))
        return out

    def form_field(self, index: int, idx: int) -> FormField | None:
        if not 0 <= index < len(self.pages):
            return None
        return next((f for f in self.form_fields(index) if f.idx == idx), None)

    def form_rect(self, index: int, field: FormField) -> tuple:
        """Display rectangle of a field of page index."""
        import pymupdf
        return tuple(pymupdf.Rect(field.rect) * self._turned(self.pages[index]))

    def form_field_at(self, index: int, pt) -> FormField | None:
        """The topmost field under pt (display points), or None."""
        found = self.form_fields(index)
        if not found:
            return None
        import pymupdf
        x, y = pymupdf.Point(pt) * ~self._turned(self.pages[index])
        return next((f for f in reversed(found) if f.rect[0] <= x <= f.rect[2] and f.rect[1] <= y <= f.rect[3]), None)

    def has_form(self) -> bool:
        """True if any page has a field to fill in."""
        return any(self.form_fields(i) for i in range(len(self.pages)))

    def xfa_only(self) -> bool:
        """True for a form in Adobe's XFA format without ordinary fields: it can't be shown or filled in here."""
        doc = self._doc
        return (not self.converted and doc.xref_get_key(doc.pdf_catalog(), "AcroForm/XFA")[0] != "null"
                and not self.has_form())

    def fill_field(self, index: int, idx: int, value) -> list[int] | None:
        """Set a field (undoable), on every page that shows it. None if it has that value already."""
        field = self.form_field(index, idx)
        if field is None or field.value == value:
            return None
        source, new = self.pages[index].source, {}
        for i, ref in enumerate(self.pages):
            if i != index and (ref.source != source or not field.shared):
                continue
            mine = [f for f in self._source_fields(ref) if f.field == field.field]
            if mine:
                gone = {f.idx for f in mine}
                kept = tuple(a for a in ref.annots if not (isinstance(a, FormFill) and a.idx in gone))
                new[i] = kept + tuple(FormFill(f.idx, value, f.on) for f in mine)
        return self.execute(PagesAnnotCmd(new, "cmd.fill_form"))
