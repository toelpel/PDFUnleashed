"""Measuring lengths and areas on the page. Only shown, never written into the document."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen

from pdfunleashed.domain import measure
from pdfunleashed.domain.measure import Scale

if TYPE_CHECKING:
    from .canvas import PageCanvas

COLOUR = QColor("#d1366f")  # stands out on drawings, which are mostly black, blue and grey
CLOSE_RADIUS = 8.0  # pixels: a click this near the first point closes the area
SNAP_RADIUS = 9.0  # pixels: a point this near a corner of the drawing goes onto it
CELL = 12.0  # points: corners are kept in a grid of this size to find them quickly


@dataclass
class Measurement:
    page: int
    kind: str  # "length" or "area"
    points: list[tuple[float, float]] = field(default_factory=list)  # page space
    done: bool = False


class MeasureLayer(QObject):
    """Draws measurements over the canvas. ``kind`` is "length" or "area"."""

    changed = Signal(str)  # the latest result, for the status bar and screen readers

    def __init__(self, canvas: PageCanvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.kind = "length"
        self.scale = Scale()
        self.items: list[Measurement] = []
        self._corners: dict[tuple, dict | None] = {}  # page key -> grid of corners
        self._snapped: tuple[int, tuple[float, float]] | None = None  # shown while it holds

    # ------------------------------------------------------------ geometry
    def _to_page(self, n: int, pos: QPointF) -> tuple[float, float]:
        return self.canvas.page_matrix(n).inverted().apply(pos.x(), pos.y())

    def _to_view(self, n: int, p: tuple[float, float]) -> QPointF:
        return QPointF(*self.canvas.page_matrix(n).apply(*p))

    @property
    def current(self) -> Measurement | None:
        return self.items[-1] if self.items and not self.items[-1].done else None

    def describe(self, m: Measurement) -> str:
        if m.kind == "area" and len(m.points) >= 3:
            a = measure.format_area(self.scale.mm(1) ** 2 * measure.area(m.points))
            ring = measure.length([*m.points, m.points[0]])
            return f"{a} · {self.tr('Umfang')} {measure.format_length(self.scale.mm(ring))}"
        return measure.format_length(self.scale.mm(measure.length(m.points)))

    def summary(self) -> str:
        """The latest finished measurement, or the scale while there is none yet."""
        done = [m for m in self.items if m.done]
        if done:
            return self.describe(done[-1])
        return self.tr("Massstab {0}").format(self.scale.label())

    def last_length(self) -> float | None:
        """Points of the latest finished length, to set the scale from."""
        for m in reversed(self.items):
            if m.done and m.kind == "length":
                return measure.length(m.points)
        return None

    # ------------------------------------------------------------ input
    # ------------------------------------------------------------ snapping
    def _grid(self, n: int) -> dict | None:
        key = self.canvas.page_key(n)
        if key not in self._corners:
            self._corners[key] = None

            def found(points: list, _payload) -> None:
                grid: dict[tuple[int, int], list] = {}
                for x, y in points:
                    grid.setdefault((int(x // CELL), int(y // CELL)), []).append((x, y))
                self._corners[key] = grid

            self.canvas._worker.request(
                "corners", {"session": self.canvas._session, "page": n}, found,
                lambda *_: None, priority=7, group=f"measure:{self.canvas._session}",
            )  # fmt: skip
        return self._corners[key]

    def _snap(self, n: int, p: tuple[float, float], free: bool) -> tuple[float, float]:
        """The nearest end or corner of the drawing, if it is close enough."""
        self._snapped = None
        grid = None if free else self._grid(n)
        if not grid:
            return p
        m = self.canvas.page_matrix(n)
        reach = SNAP_RADIUS / max(1e-6, (m.a**2 + m.b**2) ** 0.5)
        cx, cy, k = int(p[0] // CELL), int(p[1] // CELL), int(reach // CELL) + 1
        best, best_d = None, reach
        for i in range(cx - k, cx + k + 1):
            for j in range(cy - k, cy + k + 1):
                for q in grid.get((i, j), ()):
                    d = ((q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2) ** 0.5
                    if d <= best_d:
                        best, best_d = q, d
        if best is None:
            return p
        self._snapped = (n, best)
        return best

    def forget(self) -> None:
        """The pages changed: their corners must be read again."""
        self._corners.clear()

    # ------------------------------------------------------------ input
    def press(self, pos: QPointF, shift: bool, free: bool = False) -> None:
        n = self.canvas.page_at(pos)
        m = self.current
        if m is None:
            if n is None:
                return
            p = self._snap(n, self._to_page(n, pos), free)
            self.items.append(Measurement(n, self.kind, [p, p]))
        elif m.kind == "area":
            p = self._point(m, pos, shift, free)
            first = self._to_view(m.page, m.points[0])
            if len(m.points) > 3 and (first - pos).manhattanLength() < CLOSE_RADIUS:
                self.finish()
                return
            m.points[-1] = p
            m.points.append(p)
        self.canvas.viewport().update()

    def _point(self, m: Measurement, pos: QPointF, shift: bool, free: bool) -> tuple[float, float]:
        p = self._to_page(m.page, pos)
        if shift and len(m.points) >= 2:
            self._snapped = None
            return measure.snapped(m.points[-2], p)
        return self._snap(m.page, p, free)

    def move(self, pos: QPointF, shift: bool, free: bool = False) -> None:
        if m := self.current:
            m.points[-1] = self._point(m, pos, shift, free)
            self.changed.emit(self.describe(m))
        elif (n := self.canvas.page_at(pos)) is not None:
            self._snap(n, self._to_page(n, pos), free)  # shows where a click would start
        self.canvas.viewport().update()

    def release(self, pos: QPointF, shift: bool, free: bool = False) -> None:
        m = self.current
        if m is None or m.kind != "length":
            return
        m.points[-1] = self._point(m, pos, shift, free)
        if measure.length(m.points) * self.canvas.page_matrix(m.page).a < 3:
            self.items.pop()  # a click without a drag
        else:
            self.finish()
        self.canvas.viewport().update()

    def finish(self) -> None:
        m = self.current
        if m is None:
            return
        if m.kind == "area":
            del m.points[-1]  # the point that followed the mouse
            if len(m.points) < 3:
                self.items.pop()
                self.canvas.viewport().update()
                return
        m.done = True
        self.changed.emit(self.describe(m))
        self.canvas.viewport().update()

    def key(self, event) -> bool:
        match event.key():
            case Qt.Key.Key_Escape if self.items:
                self.items.pop()
            case Qt.Key.Key_Return | Qt.Key.Key_Enter if self.current:
                self.finish()
            case Qt.Key.Key_Delete | Qt.Key.Key_Backspace if self.items:
                self.items.pop()
            case Qt.Key.Key_C if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.copy()
            case _:
                return False
        self.canvas.viewport().update()
        return True

    def copy(self) -> bool:
        done = [m for m in self.items if m.done]
        if done:
            QGuiApplication.clipboard().setText(self.describe(done[-1]))
        return bool(done)

    def clear(self) -> None:
        self.items.clear()
        self._snapped = None
        self.canvas.viewport().update()

    def set_scale(self, scale: Scale) -> None:
        self.scale = scale
        if done := [m for m in self.items if m.done]:
            self.changed.emit(self.describe(done[-1]))
        self.canvas.viewport().update()

    # ------------------------------------------------------------ painting
    def paint(self, painter: QPainter, n: int) -> None:
        mine = [m for m in self.items if m.page == n]
        snapped = self._snapped if self._snapped and self._snapped[0] == n else None
        if not mine and not snapped:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if snapped:  # the point is exactly on the drawing
            at = self._to_view(n, snapped[1])
            painter.setPen(QPen(COLOUR, 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(at.x() - 5, at.y() - 5, 10, 10))
        for m in mine:
            points = [self._to_view(n, p) for p in m.points]
            path = QPainterPath(points[0])
            for q in points[1:]:
                path.lineTo(q)
            if m.kind == "area" and m.done:
                path.closeSubpath()
                fill = QColor(COLOUR)
                fill.setAlpha(40)
                painter.fillPath(path, fill)
            painter.setBrush(Qt.BrushStyle.NoBrush)  # the label before has a filled box
            painter.setPen(
                QPen(COLOUR, 2, Qt.PenStyle.SolidLine if m.done else Qt.PenStyle.DashLine)
            )
            painter.drawPath(path)
            for q in points if m.kind == "area" else (points[0], points[-1]):
                painter.drawEllipse(q, 3, 3)
            self._label(painter, m, points)
        painter.restore()

    def _label(self, painter: QPainter, m: Measurement, points: list[QPointF]) -> None:
        if m.kind == "area" and len(m.points) < 3:
            return
        text = self.describe(m)
        if m.kind == "area":
            at = self._to_view(m.page, measure.centre(m.points))
        else:
            at = (points[0] + points[-1]) / 2 + QPointF(0, -16)
        metrics = QFontMetricsF(painter.font())
        w, h = metrics.horizontalAdvance(text) + 12, metrics.height() + 6
        box = QRectF(at.x() - w / 2, at.y() - h / 2, w, h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(COLOUR)
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(Qt.GlobalColor.white)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
