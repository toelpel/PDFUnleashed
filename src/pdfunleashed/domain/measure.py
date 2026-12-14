"""Lengths and areas on a page, at the scale of a plan. Page space is in points (1/72 inch)."""

from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass

MM_PER_POINT = 25.4 / 72
_RATIO = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*:\s*(\d+(?:[.,]\d+)?)\s*$")

Point = tuple[float, float]
# Units that plans name in their measure dictionary (PDF 32000-1, 12.9), in millimetres.
UNIT_MM = {"mm": 1.0, "cm": 10.0, "dm": 100.0, "m": 1000.0, "km": 1e6, "in": 25.4, '"': 25.4,
           "ft": 304.8, "'": 304.8, "yd": 914.4, "mi": 1609344.0}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Scale:
    """How many millimetres in reality one millimetre on paper stands for."""

    factor: float = 1.0

    @classmethod
    def parse(cls, text: str) -> Scale:
        """«1:100», «1 : 50», «2:1» or a plain «100». Raises ValueError with a message."""
        text = text.strip()
        m = _RATIO.match(text)
        try:
            if m:
                paper, real = (float(v.replace(",", ".")) for v in m.groups())
            else:
                paper, real = 1.0, float(text.replace(",", "."))
        except ValueError:
            raise ValueError(f"«{text}» ist kein Massstab. Beispiel: 1:100") from None
        if paper <= 0 or real <= 0 or not math.isfinite(real / paper):
            raise ValueError("Ein Massstab braucht zwei Zahlen grösser als null.")
        return cls(real / paper)

    @classmethod
    def from_known(cls, points: float, real_mm: float) -> Scale:
        """The scale at which a line of ``points`` on the page is ``real_mm`` long."""
        if points <= 0 or real_mm <= 0:
            raise ValueError("Die Länge muss grösser als null sein.")
        return cls(real_mm / (points * MM_PER_POINT))

    @classmethod
    def from_pdf(cls, conversion: float, unit: str) -> Scale | None:
        """From a plan's own number format: one point on the page is ``conversion`` ``unit``.

        None for a unit that is not a length this program knows.
        """
        mm = UNIT_MM.get(unit.strip().lower())
        if mm is None or not math.isfinite(conversion) or conversion <= 0:
            return None
        return cls(conversion * mm / MM_PER_POINT)

    def label(self) -> str:
        """Rounded to three significant digits: a scale found by measuring is never exact."""
        if self.factor >= 1:
            return f"1:{_number(_significant(self.factor), 2)}"
        return f"{_number(_significant(1 / self.factor), 2)}:1"

    def mm(self, points: float) -> float:
        return points * MM_PER_POINT * self.factor


def length(points: list[Point]) -> float:
    return sum(math.dist(a, b) for a, b in itertools.pairwise(points))


def area(points: list[Point]) -> float:
    """Of a closed polygon (shoelace formula), in square points."""
    n = len(points)
    twice = sum(
        points[i][0] * points[(i + 1) % n][1] - points[(i + 1) % n][0] * points[i][1]
        for i in range(n)
    )
    return abs(twice) / 2


def angle(a: Point, vertex: Point, b: Point) -> float:
    """The angle at ``vertex`` between the lines to ``a`` and ``b``, 0 to 180 degrees."""
    turn = math.atan2(b[1] - vertex[1], b[0] - vertex[0]) - math.atan2(
        a[1] - vertex[1], a[0] - vertex[0]
    )
    degrees = abs(math.degrees(turn)) % 360
    return 360 - degrees if degrees > 180 else degrees


def format_angle(degrees: float) -> str:
    return f"{_number(degrees, 1)}°"


def distance_to_line(p: Point, a: Point, b: Point) -> float:
    """How far ``p`` is from the line piece between ``a`` and ``b``."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    span = dx * dx + dy * dy
    t = 0.0 if span == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / span))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def inside(p: Point, points: list[Point]) -> bool:
    """Whether ``p`` lies within the closed polygon (even-odd rule)."""
    hit = False
    for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1], strict=True):
        if (y0 > p[1]) != (y1 > p[1]) and p[0] < x0 + (p[1] - y0) * (x1 - x0) / (y1 - y0):
            hit = not hit
    return hit


def centre(points: list[Point]) -> Point:
    return sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)


def snapped(start: Point, end: Point) -> Point:
    """The end moved onto the nearest multiple of 45° from the start."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    r = math.hypot(dx, dy)
    angle = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
    return start[0] + r * math.cos(angle), start[1] + r * math.sin(angle)


def _significant(value: float, digits: int = 3) -> float:
    return round(value, digits - 1 - math.floor(math.log10(abs(value))))


def _number(value: float, digits: int) -> str:
    """Swiss style: 1'250.5; trailing zeros dropped."""
    text = f"{value:,.{digits}f}".replace(",", "'")
    return text.rstrip("0").rstrip(".") if "." in text else text


def format_length(mm: float) -> str:
    if mm >= 1000:
        return f"{_number(mm / 1000, 2)} m"
    if mm >= 100:
        return f"{_number(mm / 10, 1)} cm"
    return f"{_number(mm, 1)} mm"


def format_area(mm2: float) -> str:
    if mm2 >= 1_000_000:
        return f"{_number(mm2 / 1_000_000, 2)} m²"
    if mm2 >= 10_000:
        return f"{_number(mm2 / 100, 1)} cm²"
    return f"{_number(mm2, 0)} mm²"
