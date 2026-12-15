"""Highlighter (session 7) and text notes (session 8) -- independent of Qt; PyMuPDF is imported lazily.

Design: annotations ride on the page they belong to: PageRef.annots is an immutable tuple of Highlight.
Coordinates are in the *unrotated source page* space (the space of page.get_text("words") and of PDF annotation
quads), so rotating, moving, deleting or inserting pages needs no coordinate work at all, reopen() copies get
the annotations with the page list, and saving just adds real highlight annots to each output page.

Text notes (TextNote) are written as page *content* with an embedded subset of NanumGothic (OFL), not as
FreeText annots: MuPDF's FreeText appearance for Korean refers to a non-embedded "Batang" CID font and other
viewers regenerate it from /DA (Helvetica), so Korean would break. The text is written on a scratch page with
the same size and rotation, the scratch document gets subset_fonts() (only our font is touched, the user's own
fonts stay as they are), and the scratch page is placed with show_pdf_page() as a Form XObject.

Watermarks (session 14): Watermark in PageRef.annots, one per page, written like notes (page content on the
scratch page, same font subset) but with a TextWriter, which gives fill opacity and any angle (morph).

Annotations already in the file (session 8.5) are never touched in the source either: a FileEdit(idx, color) in
PageRef.annots deletes (color None) or recolors annotation number idx of the source page (its position in
page.annots(), which is the same in reopen() copies, after select() and after insert_pdf(annots=True)).
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import NamedTuple

from core.page_ops import Command

Rect = tuple[float, float, float, float]

# name -> RGB (0..1); the order is the order of the color menu
COLORS: dict[str, tuple[float, float, float]] = {
    "yellow": (1.0, 0.92, 0.23),
    "green": (0.49, 0.89, 0.37),
    "blue": (0.45, 0.76, 1.0),
    "pink": (1.0, 0.55, 0.78),
    "orange": (1.0, 0.68, 0.27),
}
DEFAULT_COLOR = "yellow"
CLICK_REACH = 4.0    # a click (no drag) highlights a word only if it is this close (points)


TEXT_COLORS: dict[str, tuple[float, float, float]] = {
    "black": (0.0, 0.0, 0.0),
    "red": (0.86, 0.1, 0.1),
    "blue": (0.1, 0.3, 0.85),
    "green": (0.1, 0.55, 0.2),
}
DEFAULT_TEXT_COLOR = "black"
DEFAULT_TEXT_SIZE = 14
LINE = 1.3            # line height as a factor of the font size
FONT_DIR = Path(__file__).resolve().parent.parent / "resources" / "fonts"
FONT_FILE = FONT_DIR / "NanumGothic-Regular.ttf"
FONT_NAME = "yolong-nanum"
# NanumGothic (Google Fonts build) has only Hangul and basic Latin; Noto Sans adds accented Latin, Greek and
# Cyrillic (session 12.7). CJK ideographs and kana are in neither (a CJK font would add 5-15 MB).
FALLBACK_FILE = FONT_DIR / "NotoSans-Regular.ttf"
FALLBACK_NAME = "yolong-noto"
_font = None
_fallback = False      # False = not loaded yet; None = file missing


def font():
    """The note font (pymupdf.Font), loaded on first use only (keeps startup fast)."""
    global _font
    if _font is None:
        import pymupdf
        _font = pymupdf.Font(fontfile=str(FONT_FILE))
    return _font


def fallback():
    """The fallback font for characters NanumGothic lacks, or None if its file is missing."""
    global _fallback
    if _fallback is False:
        import pymupdf
        _fallback = pymupdf.Font(fontfile=str(FALLBACK_FILE)) if FALLBACK_FILE.exists() else None
    return _fallback


def runs(line: str) -> list[tuple[str, object, str]]:
    """line split into (font name, pymupdf.Font, text) runs: NanumGothic where it has the glyph, else Noto Sans
    when that has it; characters in neither stay with NanumGothic (see missing_chars)."""
    main, extra = font(), fallback()
    out: list[tuple[str, object, str]] = []
    for ch in line:
        use_extra = (extra is not None and not ch.isspace() and not main.has_glyph(ord(ch))
                     and extra.has_glyph(ord(ch)))
        name, f = (FALLBACK_NAME, extra) if use_extra else (FONT_NAME, main)
        if out and out[-1][0] == name:
            out[-1] = (name, f, out[-1][2] + ch)
        else:
            out.append((name, f, ch))
    return out


def line_length(line: str, size: float) -> float:
    return sum(f.text_length(text, fontsize=size) for _, f, text in runs(line))


def missing_chars(text: str) -> str:
    """The distinct characters of text that no note font can draw (shown as gaps), in order of appearance."""
    main, extra = font(), fallback()
    seen = []
    for ch in text:
        if (not ch.isspace() and ch not in seen and not main.has_glyph(ord(ch))
                and not (extra is not None and extra.has_glyph(ord(ch)))):
            seen.append(ch)
    return "".join(seen)


HIGHLIGHT, UNDERLINE, STRIKEOUT = "highlight", "underline", "strikeout"
MARK_KINDS = (HIGHLIGHT, UNDERLINE, STRIKEOUT)
LINE_TYPES = {"Underline", "StrikeOut", "Squiggly", "Ink", "Line", "PolyLine"}   # file annotations drawn as thin lines


class Highlight(NamedTuple):
    """Marked text: a highlight, or (session 19) an underline or strikeout."""
    rects: tuple[Rect, ...]                 # one rectangle per line, unrotated source page coordinates
    color: tuple[float, float, float] = COLORS[DEFAULT_COLOR]
    kind: str = HIGHLIGHT
    turns: tuple[int, ...] = ()             # per rect: text direction (see line_turns), () = all left to right

    def quads(self) -> list:
        """Corners as seen by a reader of the text (the line is drawn along its lower edge / through its middle)."""
        import pymupdf
        out = []
        for i, (x0, y0, x1, y1) in enumerate(self.rects):
            c = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]        # clockwise from the top left
            t = self.turns[i] // 90 if i < len(self.turns) else 0
            ul, ur, lr, ll = c[t:] + c[:t]
            out.append(pymupdf.Quad(ul, ur, ll, lr))
        return out

    def contains(self, x: float, y: float) -> bool:
        return any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in self.rects)


PEN = "pen"
PEN_WIDTHS = {"thin": 1.0, "medium": 2.5, "thick": 5.0}      # points
DEFAULT_PEN_WIDTH = "medium"
INK_REACH = 4.0      # a click this close to a pen line hits it (points)


class Ink(NamedTuple):
    """One pen stroke (session 19), unrotated source page coordinates. A dot is two points next to each other."""
    points: tuple[tuple[float, float], ...]
    color: tuple[float, float, float]
    width: float
    kind: str = PEN

    def contains(self, x: float, y: float) -> bool:
        reach = max(INK_REACH, self.width / 2)
        return any(_distance((x, y), a, b) <= reach for a, b in zip(self.points, self.points[1:]))


def make_ink(points, color, width: float) -> Ink:
    """A pen stroke from the points of a mouse drag: corners of the polyline rounded off (Chaikin, twice), then
    points that add nothing to the shape dropped, so the file stays small."""
    pts = [(float(x), float(y)) for x, y in points]
    pts = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]
    if len(pts) == 1:
        pts.append((pts[0][0] + 0.01, pts[0][1]))
    else:
        for _ in range(2):
            cut = [pts[0]]
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                cut += [(0.75 * ax + 0.25 * bx, 0.75 * ay + 0.25 * by),
                        (0.25 * ax + 0.75 * bx, 0.25 * ay + 0.75 * by)]
            pts = cut + [pts[-1]]
        pts = _simplify(pts, 0.05)
    return Ink(tuple((round(x, 2), round(y, 2)) for x, y in pts), tuple(color), width)


def _distance(p, a, b) -> float:
    """From point p to the line segment a-b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n)) if n else 0.0
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _simplify(pts: list, tolerance: float) -> list:
    """Douglas-Peucker: drop points closer than tolerance to the line between the ones kept."""
    keep, todo = {0, len(pts) - 1}, [(0, len(pts) - 1)]
    while todo:
        i, j = todo.pop()
        if j - i < 2:
            continue
        far, k = max((_distance(pts[k], pts[i], pts[j]), k) for k in range(i + 1, j))
        if far > tolerance:
            keep.add(k)
            todo += [(i, k), (k, j)]
    return [pts[k] for k in sorted(keep)]


def _ink_boxes(strokes) -> tuple[Rect, ...]:
    """Small boxes along the lines of an Ink annotation, so a click inside a drawn circle doesn't hit it."""
    out = []
    for pts in strokes:
        for (ax, ay), (bx, by) in zip(pts, pts[1:] or pts):
            n = max(1, math.ceil(math.hypot(bx - ax, by - ay) / 8))
            for i in range(n):
                xs = [ax + (bx - ax) * t / n for t in (i, i + 1)]
                ys = [ay + (by - ay) * t / n for t in (i, i + 1)]
                out.append((min(xs) - INK_REACH, min(ys) - INK_REACH, max(xs) + INK_REACH, max(ys) + INK_REACH))
    return tuple(out)


def line_turns(page, rects) -> tuple[int, ...]:
    """Direction of the text in each rect, in degrees clockwise: 0 = left to right, 90 = downwards, ... The text
    of a page with /Rotate usually runs up or down in the unrotated coordinates used here."""
    import pymupdf
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    lines = [(pymupdf.Rect(l["bbox"]), l["dir"]) for b in page.get_text("dict", flags=flags)["blocks"]
             for l in b.get("lines", ())]
    out = []
    for r in rects:
        area, (dx, dy) = max(((abs(box & pymupdf.Rect(r)) if box.intersects(r) else 0.0, d) for box, d in lines),
                             key=lambda t: t[0], default=(0.0, (1, 0)))
        if not area:
            dx, dy = 1, 0
        out.append((0 if dx > 0 else 180) if abs(dx) >= abs(dy) else (90 if dy > 0 else 270))
    return tuple(out)


RECOLOR_TYPES = {"Highlight", "Underline", "StrikeOut", "Squiggly", "Ink", "Square", "Circle", "Line",
                 "Polygon", "PolyLine"}   # file annotations whose stroke color can be changed


class FileEdit(NamedTuple):
    idx: int                                         # position in the source page's page.annots()
    color: tuple[float, float, float] | None = None  # None = delete


class FormFill(NamedTuple):
    """A value put into a form field (session 19.6, core.forms)."""
    idx: int                 # position among the widgets of the source page
    value: "str | tuple"     # text, state of a button, export value(s) of a choice
    on: str = ""             # buttons: name of the checked state

    def contains(self, x: float, y: float) -> bool:
        return False         # the page view asks the document for form fields


class FileAnnot(NamedTuple):
    """An annotation already in the file, as listed for hit testing (unrotated source coordinates)."""
    idx: int
    kind: str                       # PyMuPDF type name, e.g. "Highlight"
    rects: tuple[Rect, ...]         # quads for markup, boxes along pen lines, otherwise the annotation rect
    color: tuple | None

    @property
    def recolorable(self) -> bool:
        return self.kind in RECOLOR_TYPES

    def contains(self, x: float, y: float) -> bool:
        return any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in self.rects)


def list_file_annots(page) -> list[FileAnnot]:
    out = []
    for i, a in enumerate(page.annots()):
        kind = a.type[1]
        rects = ()
        v = a.vertices
        if kind in ("Highlight", "Underline", "StrikeOut", "Squiggly") and v and len(v) % 4 == 0:
            rects = tuple((min(x for x, _ in v[k:k + 4]), min(y for _, y in v[k:k + 4]),
                           max(x for x, _ in v[k:k + 4]), max(y for _, y in v[k:k + 4]))
                          for k in range(0, len(v), 4))
        elif kind == "Ink" and v:
            rects = _ink_boxes(v)
        if not rects:
            r = a.rect
            rects = ((r.x0, r.y0, r.x1, r.y1),)
        stroke = (a.colors or {}).get("stroke")
        out.append(FileAnnot(i, kind, rects, tuple(stroke) if stroke else None))
    return out


def file_edits(annots) -> dict[int, FileEdit]:
    return {a.idx: a for a in annots if isinstance(a, FileEdit)}


class TextNote(NamedTuple):
    pos: tuple[float, float]       # baseline start of the first line, unrotated source page coordinates
    text: str                      # one or more lines
    size: float = DEFAULT_TEXT_SIZE
    color: tuple[float, float, float] = TEXT_COLORS[DEFAULT_TEXT_COLOR]
    rotate: int = 0                # text direction = total page rotation when written, so it reads upright

    def rect(self) -> Rect:
        """Bounding box in unrotated source page coordinates."""
        import pymupdf
        f, s = font(), self.size
        lines = self.text.splitlines() or [""]
        w = max(line_length(line, s) for line in lines)
        box = pymupdf.Rect(0, -f.ascender * s, w, (len(lines) - 1) * LINE * s - f.descender * s)
        box = box * pymupdf.Matrix(-self.rotate)     # upright text frame -> source page directions
        x, y = self.pos
        return (box.x0 + x, box.y0 + y, box.x1 + x, box.y1 + y)

    def contains(self, x: float, y: float) -> bool:
        x0, y0, x1, y1 = self.rect()
        return x0 - 2 <= x <= x1 + 2 and y0 - 2 <= y <= y1 + 2


# watermark colors: name -> RGB, in menu order (gray and red are the usual ones)
WM_COLORS: dict[str, tuple[float, float, float]] = {
    "gray": (0.5, 0.5, 0.5),
    "red": (0.86, 0.1, 0.1),
    "blue": (0.1, 0.3, 0.85),
    "black": (0.0, 0.0, 0.0),
}
WM_OPACITY = 0.3
WM_ANGLE = 45


class Watermark(NamedTuple):
    center: tuple[float, float]    # page center, unrotated source page coordinates
    text: str                      # one line
    size: float                    # font size (resolved when added; "auto" fits the page)
    color: tuple[float, float, float] = WM_COLORS["gray"]
    opacity: float = WM_OPACITY    # 0.1 .. 1.0
    angle: int = WM_ANGLE          # 45 = rising diagonal, 0 = horizontal, as seen on screen
    rotate: int = 0                # total page rotation when added, so it reads upright there

    def contains(self, x: float, y: float) -> bool:
        return False               # not clickable: removed with Page > Remove Watermark


class ImageWatermark(NamedTuple):
    center: tuple[float, float]    # page center, unrotated source page coordinates
    image: bytes                   # the image file's bytes (one object shared by every page it is on)
    size: tuple[float, float]      # width, height as seen on screen (points)
    opacity: float = WM_OPACITY
    rotate: int = 0                # total page rotation when added, so it stands upright there

    def contains(self, x: float, y: float) -> bool:
        return False


class ImageStamp(NamedTuple):
    """A stamp or signature picture (session 19), placed, moved and resized with the mouse."""
    center: tuple[float, float]    # unrotated source page coordinates
    image: bytes                   # finished PNG (core.stamps.prepare)
    size: tuple[float, float]      # width, height of the upright picture (points)
    rotate: int = 0                # total page rotation when added, so it stands upright there
    kind: str = "stamp"

    def rect(self) -> Rect:
        """Bounding box in unrotated source page coordinates."""
        return _picture_rect(self.center, self.size, self.rotate)

    def contains(self, x: float, y: float) -> bool:
        x0, y0, x1, y1 = self.rect()
        return x0 <= x <= x1 and y0 <= y <= y1


def _picture_rect(center, size, rotate: int) -> Rect:
    w, h = size[::-1] if rotate % 180 else size
    x, y = center
    return (x - w / 2, y - h / 2, x + w / 2, y + h / 2)


WATERMARKS = (Watermark, ImageWatermark)
CONTENT = (TextNote, ImageStamp) + WATERMARKS      # written as page content, in the order of PageRef.annots
WM_MAX_PIXELS = 2000               # longer image side is halved until it fits (keeps files small)
_wm_pix: dict = {}


def image_size(data: bytes) -> tuple[int, int]:
    """Pixel size of image data; ValueError (translated) if it can't be read."""
    import pymupdf
    try:
        pix = pymupdf.Pixmap(data)
    except Exception:
        from core.i18n import tr
        raise ValueError(tr("wm.bad_image")) from None
    return pix.width, pix.height


def wm_pixmap(data: bytes, opacity: float):
    """The image as an RGB(A) Pixmap with its alpha scaled by opacity (PDF images have no opacity of their own),
    shrunk to at most WM_MAX_PIXELS per side; the last few are cached."""
    import pymupdf
    key = (hash(data), len(data), round(opacity, 3))
    pix = _wm_pix.get(key)
    if pix is None:
        pix = pymupdf.Pixmap(data)
        if pix.colorspace is not None and pix.colorspace.n == 4:     # CMYK -> RGB
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        while max(pix.width, pix.height) > WM_MAX_PIXELS:
            pix.shrink(1)
        if not pix.alpha:
            pix = pymupdf.Pixmap(pix, 1)
        n = pix.n
        alpha = bytes(pix.samples)[n - 1::n]          # samples have no row padding
        pix.set_alpha(alpha.translate(bytes(round(i * opacity) for i in range(256))))
        if len(_wm_pix) >= 4:
            _wm_pix.clear()
        _wm_pix[key] = pix
    return pix


def _write_image_watermark(sp, w, xrefs: dict) -> None:
    """Image centered on w.center; the same image and opacity is stored once per scratch document."""
    r = _picture_rect(w.center, w.size, w.rotate)
    key = (hash(w.image), len(w.image), round(w.opacity, 3))
    # rotate turns the picture inside r so it stands upright on the rotated page
    if key in xrefs:
        sp.insert_image(r, xref=xrefs[key], rotate=w.rotate % 360)
    else:
        xrefs[key] = sp.insert_image(r, pixmap=wm_pixmap(w.image, w.opacity), rotate=w.rotate % 360)


def _write_stamp(sp, s, xrefs: dict) -> None:
    key = (hash(s.image), len(s.image))
    how = {"xref": xrefs[key]} if key in xrefs else {"stream": s.image}
    xrefs[key] = sp.insert_image(s.rect(), rotate=s.rotate % 360, **how)


def auto_size(text: str, width: float, height: float, angle: int) -> float:
    """Font size that makes text span about 80 % of the page (its diagonal for a slanted watermark)."""
    import math
    unit = line_length(text, 1.0) or 1.0
    if angle:
        a = math.radians(angle)
        # longest run along the angle that stays inside the page, from the center
        span = min(width / abs(math.cos(a)), height / abs(math.sin(a)))
    else:
        span = width
    return max(8.0, min(0.8 * span / unit, 0.25 * min(width, height)))


def _write_watermark(sp, w) -> None:
    import pymupdf
    s = w.size
    c = pymupdf.Point(w.center)
    tw = pymupdf.TextWriter(sp.rect, opacity=w.opacity, color=w.color)
    x = -line_length(w.text, s) / 2
    f0 = font()
    y = (f0.ascender + f0.descender) / 2 * s       # vertical middle of the glyphs on the center
    for _, f, text in runs(w.text):
        tw.append(c + (x, y), text, font=f, fontsize=s)
        x += f.text_length(text, fontsize=s)
    # morph turns around the center: upright frame at angle, then into source page directions
    tw.write_text(sp, morph=(c, pymupdf.Matrix(w.angle - w.rotate)))


def _dist(rect, x: float, y: float) -> float:
    dx = max(rect[0] - x, 0.0, x - rect[2])
    dy = max(rect[1] - y, 0.0, y - rect[3])
    return (dx * dx + dy * dy) ** 0.5


def _nearest(words, x: float, y: float) -> tuple[int, float]:
    best, best_d = -1, float("inf")
    for i, w in enumerate(words):
        d = _dist(w, x, y)
        if d < best_d:
            best, best_d = i, d
    return best, best_d


def page_chars(page) -> list[tuple]:
    """Every character of page in reading order as (x0, y0, x1, y1, char, block, line, n), unrotated coordinates.
    Selection works on characters, not words: a line without spaces (common in Korean text) is one "word", so word
    selection could only take the whole line (session 12.5)."""
    import pymupdf
    out = []
    data = page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_WORDS)
    for b, block in enumerate(data["blocks"]):
        for l, line in enumerate(block.get("lines", ())):
            for span in line["spans"]:
                for ch in span["chars"]:
                    out.append((*ch["bbox"], ch["c"], b, l, len(out)))
    return out


def select_span(words, a: tuple[float, float], b: tuple[float, float]) -> list:
    """The characters from the one nearest a to the one nearest b (reading order, like text selection); [] for a
    click on empty space. words: page_chars() tuples (x0, y0, x1, y1, text, block, line, n) -- get_text("words")
    tuples work the same way; a, b in the same space."""
    if not words:
        return []
    i, di = _nearest(words, *a)
    j, dj = _nearest(words, *b)
    if _dist((*a, *a), *b) < 1.0 and di > CLICK_REACH:
        return []          # a click on empty space
    if i > j:
        i, j = j, i
    return list(words[i:j + 1])


def span_text(span) -> str:
    """Text of select_span() characters: a line break between lines (spaces are characters of their own)."""
    lines: list[list[str]] = []
    key = None
    for w in span:
        k = (w[5], w[6])
        if k != key:
            lines.append([])
            key = k
        lines[-1].append(w[4])
    return "\n".join("".join(line).strip() for line in lines)


def select_rects(words, a: tuple[float, float], b: tuple[float, float]) -> tuple[Rect, ...]:
    """Line rectangles of select_span(words, a, b)."""
    out: list[list[float]] = []
    key = None
    for w in select_span(words, a, b):
        if w[4].isspace():
            continue           # no highlight over the spaces at the ends of a line
        k = (w[5], w[6])
        if k == key:
            r = out[-1]
            r[0], r[1], r[2], r[3] = min(r[0], w[0]), min(r[1], w[1]), max(r[2], w[2]), max(r[3], w[3])
        else:
            out.append([w[0], w[1], w[2], w[3]])
            key = k
    return tuple(tuple(r) for r in out)


class AnnotCmd(Command):
    """Replace the annotations of one page (add or delete a highlight). page is kept for the UI's light refresh."""

    def __init__(self, page: int, annots, text_key: str):
        self.page = page
        self.pages = [page]
        self.annots = tuple(annots)
        self.text_key = text_key
        self._old: tuple = ()

    def apply(self, refs):
        r = refs[self.page]
        self._old = r.annots
        refs[self.page] = r._replace(annots=self.annots)
        return [self.page]

    def undo(self, refs):
        refs[self.page] = refs[self.page]._replace(annots=self._old)
        return [self.page]


class PagesAnnotCmd(AnnotCmd):
    """Replace the annotations of several pages at once (watermarks): {page: annots}, one undo step."""

    def __init__(self, new: dict, text_key: str):
        self.pages = sorted(new)
        self.page = self.pages[0]
        self.new = {i: tuple(a) for i, a in new.items()}
        self.text_key = text_key
        self._olds: dict = {}

    def apply(self, refs):
        for i, a in self.new.items():
            self._olds[i] = refs[i].annots
            refs[i] = refs[i]._replace(annots=a)
        return self.pages

    def undo(self, refs):
        for i, a in self._olds.items():
            refs[i] = refs[i]._replace(annots=a)
        return self.pages


def add_to_page(page, annots) -> list:
    """Add highlights, underlines, strikeouts and pen strokes as real PDF annotations to a PyMuPDF page; returns
    the created annots (notes are skipped)."""
    made = []
    for h in annots:
        if isinstance(h, Ink):
            a = page.add_ink_annot([h.points])
            a.set_border(width=h.width)
            a.set_colors(stroke=h.color)
            a.update()
            made.append(a)
            continue
        if not isinstance(h, Highlight):
            continue
        add = {UNDERLINE: page.add_underline_annot, STRIKEOUT: page.add_strikeout_annot}.get(
            h.kind, page.add_highlight_annot)
        a = add(quads=h.quads())
        a.set_colors(stroke=h.color)
        a.update()
        made.append(a)
    return made


def needs_copy(annots) -> bool:
    """Notes, file edits and form values can't be undone on the in-memory page: draw such pages from a scratch copy."""
    return any(isinstance(a, (FileEdit, FormFill) + CONTENT) for a in annots)


def _edit_file_annots(page, edits) -> None:
    targets = list(page.annots())        # snapshot first: deleting shifts the positions
    for e in edits.values():
        if not 0 <= e.idx < len(targets):
            continue
        a = targets[e.idx]
        if e.color is None:
            page.delete_annot(a)
        else:
            a.set_colors(stroke=e.color)
            a.update()


def apply(doc, items) -> None:
    """Write annots into doc for good: items = [(page index, annots)]. Highlights become annots, notes content."""
    notes = []
    fills = [(i, [a for a in annots if isinstance(a, FormFill)]) for i, annots in items]
    if any(f for _, f in fills):
        from core import forms
        forms.write(doc, fills)
    for i, annots in items:
        if annots:
            edits = file_edits(annots)
            if edits:
                _edit_file_annots(doc.load_page(i), edits)
            add_to_page(doc.load_page(i), annots)
            ns = [a for a in annots if isinstance(a, CONTENT)]
            if ns:
                notes.append((i, ns))
    if notes:
        _write_notes(doc, notes)


def _write_note(sp, n, used: set) -> None:
    """One note on scratch page sp, run by run (a run per font), line by line along its rotation."""
    import pymupdf
    m = pymupdf.Matrix(-n.rotate)            # upright text frame -> page directions (as in TextNote.rect)
    for li, line in enumerate(n.text.splitlines()):
        x = 0.0
        for name, f, text in runs(line):
            if name not in used:
                sp.insert_font(fontname=name, fontbuffer=f.buffer)
                used.add(name)
            p = pymupdf.Point(n.pos) + pymupdf.Point(x, li * LINE * n.size) * m
            sp.insert_text(p, text, fontsize=n.size, fontname=name, color=n.color, rotate=n.rotate)
            x += f.text_length(text, fontsize=n.size)


def _write_notes(doc, items) -> None:
    import pymupdf
    scratch = pymupdf.open()
    xrefs: dict = {}
    try:
        for i, notes in items:
            page = doc.load_page(i)
            # same size (page coordinates are relative to the crop box), both unrotated -> 1:1 placement
            sp = scratch.new_page(width=page.cropbox.width, height=page.cropbox.height)
            used: set = set()
            for n in notes:
                if isinstance(n, Watermark):
                    _write_watermark(sp, n)
                elif isinstance(n, ImageWatermark):
                    _write_image_watermark(sp, n, xrefs)
                elif isinstance(n, ImageStamp):
                    _write_stamp(sp, n, xrefs)
                else:
                    _write_note(sp, n, used)
        scratch.subset_fonts()
        for k, (i, _) in enumerate(items):
            page = doc.load_page(i)
            # show_pdf_page clips to the rotated rect of a rotated source page: place it unrotated
            rot = page.rotation
            if rot:
                page.set_rotation(0)
            page.show_pdf_page(page.rect, scratch, k)
            if rot:
                page.set_rotation(rot)
    finally:
        scratch.close()
