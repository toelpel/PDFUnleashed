"""Geometry of hand-drawn strokes and lines."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF

XY = tuple[float, float]


def distance(p: QPointF, a: QPointF, b: QPointF) -> float:
    """From a point to a line segment."""
    dx, dy = b.x() - a.x(), b.y() - a.y()
    length = dx * dx + dy * dy
    t = 0.0
    if length:
        t = max(0.0, min(1.0, ((p.x() - a.x()) * dx + (p.y() - a.y()) * dy) / length))
    return math.hypot(p.x() - a.x() - t * dx, p.y() - a.y() - t * dy)


def relative(strokes: list[list[XY]]) -> tuple[list[float], list]:
    """Bounding box, and the strokes relative to it (0..1). The box is never flat."""
    xs = [x for s in strokes for x, _ in s]
    ys = [y for s in strokes for _, y in s]
    x0, y0 = min(xs), min(ys)
    x1, y1 = max(max(xs), x0 + 0.01), max(max(ys), y0 + 0.01)
    points = [
        [[round((x - x0) / (x1 - x0), 5), round((y - y0) / (y1 - y0), 5)] for x, y in s]
        for s in strokes
    ]
    return [x0, y0, x1, y1], points


def line_box(a: XY, b: XY) -> tuple[list[float], list]:
    return relative([[a, b]])


def simplify(points: list[XY], tolerance: float) -> list[XY]:
    """Ramer-Douglas-Peucker, without recursion."""
    if len(points) < 3:
        return points
    keep = {0, len(points) - 1}
    work = [(0, len(points) - 1)]
    while work:
        lo, hi = work.pop()
        a, b = QPointF(*points[lo]), QPointF(*points[hi])
        far, at = 0.0, 0
        for i in range(lo + 1, hi):
            d = distance(QPointF(*points[i]), a, b)
            if d > far:
                far, at = d, i
        if far > tolerance:
            keep.add(at)
            work += [(lo, at), (at, hi)]
    return [points[i] for i in sorted(keep)]
