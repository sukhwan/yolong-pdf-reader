"""Stamp and signature pictures (session 19): an image file -> the PNG that is put on a page (Qt-free).

Photos and scans of a stamp have a white or grayish background that would cover the text below. prepare() makes
it transparent and cuts off the empty margin, once, when the file is chosen; annotations.ImageStamp then only holds
the finished PNG.
"""
from __future__ import annotations

from core.i18n import tr

MAX_PIXELS = 1000        # longer side; 3 cm at 800 dpi, so plenty for a stamp
PAPER = 25               # this much darker than the paper still counts as paper (0..255)
RAMP = 70                # from there, this much darker = fully opaque


def prepare(data: bytes, clear: bool = True) -> bytes:
    """PNG of the image in data, turned upright (EXIF of phone photos) and shrunk to MAX_PIXELS. clear: make its
    white background transparent, unless the image already has transparent parts. ValueError if unreadable."""
    import pymupdf
    try:
        pix = _load(data)
    except Exception:
        raise ValueError(tr("wm.bad_image")) from None
    w, h, samples = pix.width, pix.height, bytes(pix.samples)        # RGB or RGBA, no row padding
    alpha = samples[3::4] if pix.alpha else None
    if alpha is not None and min(alpha) == 255:
        samples = bytes(v for k, v in enumerate(samples) if k % 4 != 3) if clear else samples
        alpha = None if clear else alpha
    made = clear and alpha is None
    if made:
        alpha = _ink(samples)
    box = _content(alpha, w, h) if alpha is not None else None
    if box is None:                      # nothing transparent, or nothing left (a white image): as it is
        return pix.tobytes("png")
    x0, y0, x1, y1 = box
    n = len(samples) // (w * h)
    cut = b"".join(samples[(y * w + x0) * n:(y * w + x1) * n] for y in range(y0, y1))
    out = pymupdf.Pixmap(pymupdf.csRGB, x1 - x0, y1 - y0, cut, n == 4)
    if made:
        out = pymupdf.Pixmap(out, 1)
        out.set_alpha(b"".join(alpha[y * w + x0:y * w + x1] for y in range(y0, y1)))
    return out.tobytes("png")


def _load(data: bytes):
    import pymupdf
    pix = pymupdf.Pixmap(data)
    if data[:2] == b"\xff\xd8":          # JPEG: as a page, because only that applies the photo's orientation
        with pymupdf.open(stream=data, filetype="jpeg") as doc:
            page = doc[0]
            scale = min(MAX_PIXELS, max(pix.width, pix.height)) / max(page.rect.width, page.rect.height)
            return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB, alpha=False)
    if pix.colorspace is None or pix.colorspace.n != 3:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    while max(pix.width, pix.height) > MAX_PIXELS * 1.5:
        pix.shrink(1)
    return pix


def _ink(rgb: bytes) -> bytes:
    """Opacity of each pixel: 0 for paper, 255 for ink. The darkest channel tells them apart (red ink is dark in
    green and blue); the paper's brightness is the most frequent light value, so grayish photos work too."""
    dark = bytes(map(min, rgb[0::3], rgb[1::3], rgb[2::3]))
    paper = max(range(128, 256), key=lambda v: (dark.count(v), v))
    top = paper - PAPER
    return dark.translate(bytes(max(0, min(255, round((top - v) * 255 / RAMP))) for v in range(256)))


def _content(alpha: bytes, w: int, h: int):
    """(x0, y0, x1, y1) of the pixels that are not fully transparent, None if there are none."""
    rows = [(y, alpha[y * w:(y + 1) * w]) for y in range(h)]
    rows = [(y, r) for y, r in rows if r.strip(b"\0")]
    if not rows:
        return None
    return (min(w - len(r.lstrip(b"\0")) for _, r in rows), rows[0][0],
            max(len(r.rstrip(b"\0")) for _, r in rows), rows[-1][0] + 1)
