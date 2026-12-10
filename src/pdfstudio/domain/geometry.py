"""Coordinate spaces.

Canonical space: **unrotated page space**, PDF points (1/72"), origin at the top-left of the
CropBox, y pointing down. It is what PyMuPDF uses for text. Everything else is reached through an
explicit :class:`Matrix`; no code flips y by hand.

    PDF user space  --pdf_to_page-->  page space  --rotation-->  display space (points)
    display space   --scale(zoom * 96/72 * dpr)-->  device pixels
"""

from __future__ import annotations

from dataclasses import dataclass

LOGICAL_DPI = 96
POINTS_PER_INCH = 72


@dataclass(frozen=True, slots=True)
class Matrix:
    """x' = a*x + c*y + e, y' = b*x + d*y + f (row-vector convention, as in PDF)."""

    a: float = 1
    b: float = 0
    c: float = 0
    d: float = 1
    e: float = 0
    f: float = 0

    def apply(self, x: float, y: float) -> tuple[float, float]:
        return self.a * x + self.c * y + self.e, self.b * x + self.d * y + self.f

    def apply_rect(self, r: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        (x0, y0), (x1, y1) = self.apply(r[0], r[1]), self.apply(r[2], r[3])
        (x2, y2), (x3, y3) = self.apply(r[0], r[3]), self.apply(r[2], r[1])
        xs, ys = (x0, x1, x2, x3), (y0, y1, y2, y3)
        return min(xs), min(ys), max(xs), max(ys)

    def then(self, n: Matrix) -> Matrix:
        """First ``self``, then ``n``."""
        return Matrix(
            self.a * n.a + self.b * n.c, self.a * n.b + self.b * n.d,
            self.c * n.a + self.d * n.c, self.c * n.b + self.d * n.d,
            self.e * n.a + self.f * n.c + n.e, self.e * n.b + self.f * n.d + n.f,
        )  # fmt: skip

    def inverted(self) -> Matrix:
        det = self.a * self.d - self.b * self.c
        if abs(det) < 1e-12:
            raise ValueError("matrix is not invertible")
        a, b, c, d = self.d / det, -self.b / det, -self.c / det, self.a / det
        return Matrix(a, b, c, d, -(self.e * a + self.f * c), -(self.e * b + self.f * d))

    @staticmethod
    def scale(sx: float, sy: float | None = None) -> Matrix:
        return Matrix(sx, 0, 0, sx if sy is None else sy)

    @staticmethod
    def rotation(degrees: int, width: float, height: float) -> Matrix:
        """Page space -> display space for /Rotate; width/height are unrotated."""
        match degrees % 360:
            case 0:
                return Matrix()
            case 90:
                return Matrix(0, 1, -1, 0, height, 0)
            case 180:
                return Matrix(-1, 0, 0, -1, width, height)
            case 270:
                return Matrix(0, -1, 1, 0, 0, width)
        raise ValueError("page rotation must be a multiple of 90")

    @staticmethod
    def pdf_to_page(cropbox: tuple[float, float, float, float]) -> Matrix:
        """PDF user space (y up) -> page space, for a CropBox given in PDF user space."""
        x0, _, _, y1 = cropbox
        return Matrix(1, 0, 0, -1, -x0, y1)


def zoom_to_scale(zoom: float) -> float:
    """Logical pixels per point at a zoom factor (1.0 = 100 %)."""
    return zoom * LOGICAL_DPI / POINTS_PER_INCH
