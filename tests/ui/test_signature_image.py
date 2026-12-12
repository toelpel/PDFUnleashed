"""Signatures from a photo of paper or from a typed name."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen

from pdfunleashed.ui import signature_image


def photo(width=1600, height=900, ink=True):
    """Paper photographed in uneven light, with a scribbled signature and some noise."""
    img = QImage(width, height, QImage.Format.Format_RGB32)
    p = QPainter(img)
    shade = QLinearGradient(0, 0, width, height)
    shade.setColorAt(0, QColor(250, 248, 240))
    shade.setColorAt(1, QColor(150, 145, 135))  # the shadow of the phone
    p.fillRect(img.rect(), shade)
    if ink:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(30, 30, 60), 9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        path = QPainterPath(QPointF(400, 500))
        path.cubicTo(500, 250, 650, 700, 800, 420)
        path.cubicTo(900, 300, 1000, 650, 1200, 450)
        p.drawPath(path)
    p.end()
    return img


def alpha(img, x, y):
    return img.pixelColor(x, y).alpha()


def test_ink_is_kept_and_paper_becomes_transparent(qapp):
    out = signature_image.from_photo(photo())
    assert out is not None
    # Cropped to the stroke (400..1200 wide, about 410..560 high), with a small margin.
    assert 780 < out.width() < 860 and 100 < out.height() < 220
    assert out.hasAlphaChannel()
    assert alpha(out, 2, 2) == 0 and alpha(out, out.width() - 3, out.height() - 3) == 0
    opaque = sum(alpha(out, x, y) > 200 for x in range(0, out.width(), 4)
                 for y in range(0, out.height(), 4))  # fmt: skip
    assert opaque > 50
    colour = next(out.pixelColor(x, y) for x in range(out.width()) for y in range(out.height())
                  if alpha(out, x, y) == 255)  # fmt: skip
    assert colour.name() == signature_image.INK.name()


def test_the_shadow_alone_is_not_taken_for_ink(qapp):
    assert signature_image.from_photo(photo(ink=False)) is None
    assert signature_image.from_photo(QImage()) is None


def test_a_large_photo_is_reduced(qapp):
    out = signature_image.from_photo(photo(5000, 2800))
    assert out is not None and out.width() <= signature_image.MAX_WIDTH


def test_a_typed_name_is_cropped_ink(qapp):
    family = (signature_image.handwriting_fonts() or ["Arial"])[0]
    out = signature_image.from_name("Anna Muster", family)
    assert out is not None and out.width() > 2 * out.height()
    assert alpha(out, 0, 0) == 0
    assert signature_image.from_name("   ", family) is None
