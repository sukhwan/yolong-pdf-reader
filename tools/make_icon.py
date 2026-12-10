"""Make resources/yolong_pdf.ico: a white page with a red "PDF" band and the Yolong bird's head peeking over its
top-right corner (the head is cut out of the brand art from YolongViewer).

Usage: .venv\\Scripts\\python tools\\make_icon.py
Writes one PNG-compressed image per size (16-256 px) into a hand-made .ico container, because Qt's ico
writer stores only a single image. Below 48 px (taskbar, title bar) the page drops its fold and text lines: the
head fills the top half and "PDF" a taller band (no text at 16 px).
"""
import os
import struct
import sys

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "resources", "brand", "yolong_icon_1024.png")
TARGET = os.path.join(ROOT, "resources", "yolong_pdf.ico")
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
RED = QColor("#D93025")
DARK = QColor("#2B2B2B")
AFRO = QColor("#40A34C")


def bird_head(base: QImage) -> QImage:
    """The head (green afro, face, beak) of the 1024 px brand art with the sky background made transparent."""
    x0, y0, size = 225, 105, 530
    img = base.copy(x0, y0, size, size).convertToFormat(QImage.Format.Format_ARGB32)
    clear = QColor(0, 0, 0, 0)
    for y in range(size):
        sy = y + y0
        for x in range(size):
            sx = x + x0
            if ((sx - 487) / 262) ** 2 + ((sy - 362) / 262) ** 2 > 1:
                img.setPixelColor(x, y, clear)          # outside the afro
                continue
            neck = 428 < sx < 545
            if neck and sy >= 606:
                img.setPixelColor(x, y, clear)          # neck below the afro
                continue
            c = img.pixelColor(x, y)
            r, g, b = c.red(), c.green(), c.blue()
            face = (((sx - 477) / 105) ** 2 + ((sy - 395) / 125) ** 2 < 1
                    or ((sx - 505) / 58) ** 2 + ((sy - 465) / 58) ** 2 < 1)    # face or beak
            if face:
                continue
            if neck and sy > 480 and not (g > r + 40 and g > b + 40):
                img.setPixelColor(x, y, AFRO)           # neck inside the afro -> afro green
            elif r > 190 and g > 210 and b > 190:
                img.setPixelColor(x, y, clear)          # sky between the afro's scallops
    return img


def page_path(r: QRectF, fold: float) -> QPainterPath:
    p = QPainterPath()
    p.moveTo(r.left(), r.top())
    p.lineTo(r.right() - fold, r.top())
    p.lineTo(r.right(), r.top() + fold)
    p.lineTo(r.right(), r.bottom())
    p.lineTo(r.left(), r.bottom())
    p.closeSubpath()
    return p


def small_icon(head: QImage, size: int) -> QImage:
    """Taskbar and title-bar sizes: no fold, no text lines; the head fills the top of the page and "PDF" (from
    20 px) fills a taller band, so both stay recognisable."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    s = size / 1024
    page = QRectF(100 * s, 40 * s, 824 * s, 944 * s)
    p.fillRect(page, QColor("white"))
    band = QRectF(page.left(), 600 * s, page.width(), page.bottom() - 600 * s)
    p.fillRect(band, RED)
    if size >= 20:
        font = QFont("Arial", 1, QFont.Weight.Black)
        font.setPixelSize(max(6, round(band.height() * 0.82)))
        font.setStretch(QFont.Stretch.SemiCondensed)
        p.setFont(font)
        p.setPen(QColor("white"))
        p.drawText(band, Qt.AlignmentFlag.AlignCenter, "PDF")
    hs = round(600 * s)
    small = head.scaled(hs, hs, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    p.drawImage(QPointF((size - hs) / 2, 10 * s), small)
    p.setPen(QPen(DARK, max(1.0, 40 * s)))
    p.drawRect(page)
    p.end()
    return img


def icon(head: QImage, size: int) -> QImage:
    if size < 48:
        return small_icon(head, size)
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    s, detail = size / 1024, size >= 48
    page, fold = QRectF(150 * s, 90 * s, 640 * s, 850 * s), 190 * s
    path = page_path(page, fold)
    p.fillPath(path, QColor("white"))
    pen = QPen(DARK, max(1.2, 34 * s), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    band = QRectF(150 * s, 560 * s, 640 * s, 250 * s) if detail else QRectF(150 * s, 500 * s, 640 * s, 340 * s)
    p.fillRect(band.adjusted(17 * s, 0, -17 * s, 0), RED)
    p.setPen(pen)
    p.drawPath(path)
    corner = QPainterPath()
    corner.moveTo(page.right() - fold, page.top())
    corner.lineTo(page.right() - fold, page.top() + fold)
    corner.lineTo(page.right(), page.top() + fold)
    corner.closeSubpath()
    p.fillPath(corner, QColor("#E6E6E6"))
    p.drawPath(corner)
    if detail:
        font = QFont("Arial", 1, QFont.Weight.Black)
        font.setPixelSize(round(210 * s))
        p.setFont(font)
        p.setPen(QColor("white"))
        p.drawText(band, Qt.AlignmentFlag.AlignCenter, "PDF")
        p.setPen(QPen(QColor("#BDBDBD"), 34 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for y in (260, 360, 460):
            p.drawLine(QPointF(240 * s, y * s), QPointF(520 * s, y * s))
        p.drawImage(QRectF(560 * s, 40 * s, 440 * s, 440 * s), head)
    p.end()
    return img


def png_bytes(img: QImage) -> bytes:
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def write_ico(path: str, images: list[tuple[int, bytes]]) -> None:
    head = struct.pack("<HHH", 0, 1, len(images))
    offset = len(head) + 16 * len(images)
    entries, blobs = b"", b""
    for size, png in images:
        dim = 0 if size >= 256 else size  # 0 means 256 in the ico directory
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset + len(blobs))
        blobs += png
    with open(path, "wb") as f:
        f.write(head + entries + blobs)


def main() -> int:
    app = QGuiApplication(sys.argv)  # noqa: F841 - fonts need a GUI application
    base = QImage(SOURCE)
    if base.isNull():
        print("cannot read", SOURCE)
        return 1
    head = bird_head(base)
    images = [(n, png_bytes(icon(head, n))) for n in SIZES]
    write_ico(TARGET, images)
    print("written", TARGET)
    return 0


if __name__ == "__main__":
    sys.exit(main())
