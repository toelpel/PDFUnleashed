"""Signatures as pictures: a photo or scan of a signature on paper, or a typed name.

The result is always ink of one colour on a transparent background, cropped to the ink.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QImage, QPainter

INK = QColor("#10306e")
MAX_WIDTH = 1400  # pixels; enough for print at the usual signature size
# Handwriting fonts that come with Windows 11, best first.
HANDWRITING = ("Segoe Script", "Ink Free", "Segoe Print", "Gabriola")


def handwriting_fonts() -> list[str]:
    present = set(QFontDatabase.families())
    return [f for f in HANDWRITING if f in present]


def _otsu(histogram: list[int]) -> int:
    """The grey level that best separates dark ink from light paper."""
    total = sum(histogram)
    weighted = sum(i * n for i, n in enumerate(histogram))
    best, best_t, below, below_sum = -1.0, 128, 0, 0
    for t, n in enumerate(histogram):
        below += n
        if not below or below == total:
            continue
        below_sum += t * n
        m0, m1 = below_sum / below, (weighted - below_sum) / (total - below)
        between = below * (total - below) * (m0 - m1) ** 2
        if between > best:
            best, best_t = between, t
    return best_t


def _crop(alpha: bytes, w: int, h: int, margin: int) -> QRect | None:
    rows = [y for y in range(h) if alpha[y * w : (y + 1) * w].strip(b"\0")]
    if not rows:
        return None
    left, right = w, 0
    for y in rows:
        row = alpha[y * w : (y + 1) * w]
        left = min(left, w - len(row.lstrip(b"\0")))
        right = max(right, len(row.rstrip(b"\0")))
    return (
        QRect(left, rows[0], right - left, rows[-1] - rows[0] + 1)
        .adjusted(-margin, -margin, margin, margin)
        .intersected(QRect(0, 0, w, h))
    )


def _coloured(alpha: bytes, w: int, h: int, colour: QColor) -> QImage:
    mask = QImage(alpha, w, h, w, QImage.Format.Format_Alpha8).copy()
    out = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(colour)
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    p.drawImage(0, 0, mask)
    p.end()
    return out


def from_photo(image: QImage, colour: QColor = INK) -> QImage | None:
    """The ink of a photographed or scanned signature; None if there is no clear ink."""
    if image.isNull():
        return None
    if image.width() > 2 * MAX_WIDTH:
        image = image.scaledToWidth(2 * MAX_WIDTH, Qt.TransformationMode.SmoothTransformation)
    grey = image.convertToFormat(QImage.Format.Format_Grayscale8)
    w, h = grey.width(), grey.height()
    # Uneven light from a phone photo: divide by a very blurred copy, the paper alone.
    small = grey.scaled(max(1, w // 24), max(1, h // 24), Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)  # fmt: skip
    paper = small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)  # fmt: skip
    paper.invertPixels()
    flat = grey.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(flat)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_ColorDodge)  # grey / paper
    p.drawImage(0, 0, paper.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied))
    p.end()
    flat = flat.convertToFormat(QImage.Format.Format_Grayscale8)
    data = bytes(flat.constBits())[: flat.bytesPerLine() * h]
    stride = flat.bytesPerLine()
    pixels = b"".join(data[y * stride : y * stride + w] for y in range(h))
    histogram = [pixels.count(bytes((i,))) for i in range(256)]
    t = _otsu(histogram)
    dark = sum(histogram[: t + 1]) / len(pixels)
    if t > 235 or not 0.0005 < dark < 0.4:  # blank paper, or no paper at all
        return None
    soft = max(4, t // 3)  # anti-aliased edges instead of a hard cut
    table = bytes(
        255 if g <= t - soft else 0 if g >= t else round(255 * (t - g) / soft) for g in range(256)
    )
    alpha = pixels.translate(table)
    box = _crop(alpha, w, h, margin=max(2, w // 200))
    if box is None:
        return None
    out = _coloured(alpha, w, h, colour).copy(box)
    if out.width() > MAX_WIDTH:
        out = out.scaledToWidth(MAX_WIDTH, Qt.TransformationMode.SmoothTransformation)
    return out


def from_name(name: str, family: str, colour: QColor = INK) -> QImage | None:
    """A typed name in a handwriting font."""
    name = name.strip()
    if not name:
        return None
    font = QFont(family)
    font.setPixelSize(160)
    if family not in QFontDatabase.families():
        font.setItalic(True)
    metrics = QFontMetricsF(font)
    pad = 24
    w = int(metrics.horizontalAdvance(name) + 2 * pad + metrics.height() * 0.3)
    h = int(metrics.height() + 2 * pad)
    out = QImage(min(w, 4000), h, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.setFont(font)
    p.setPen(colour)
    p.drawText(QRectF(pad, pad, w - 2 * pad, h - 2 * pad), Qt.AlignmentFlag.AlignLeft, name)
    p.end()
    alpha = out.convertToFormat(QImage.Format.Format_Alpha8)
    stride = alpha.bytesPerLine()
    raw = bytes(alpha.constBits())
    data = b"".join(raw[y * stride : y * stride + out.width()] for y in range(out.height()))
    box = _crop(data, out.width(), out.height(), margin=8)
    return out.copy(box) if box else None
