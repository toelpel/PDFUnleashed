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
        self._hover: tuple[float, float] | None = None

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
    def press(self, pos: QPointF, shift: bool) -> None:
        n = self.canvas.page_at(pos)
        m = self.current
        if m is None:
            if n is None:
                return
            p = self._to_page(n, pos)
            self.items.append(Measurement(n, self.kind, [p, p]))
        elif m.kind == "area":
            p = self._point(m, pos, shift)
            first = self._to_view(m.page, m.points[0])
            if len(m.points) > 3 and (first - pos).manhattanLength() < CLOSE_RADIUS:
                self.finish()
                return
            m.points[-1] = p
            m.points.append(p)
        self.canvas.viewport().update()

    def _point(self, m: Measurement, pos: QPointF, shift: bool) -> tuple[float, float]:
        p = self._to_page(m.page, pos)
        return measure.snapped(m.points[-2], p) if shift and len(m.points) >= 2 else p

    def move(self, pos: QPointF, shift: bool) -> None:
        if m := self.current:
            m.points[-1] = self._point(m, pos, shift)
            self.changed.emit(self.describe(m))
            self.canvas.viewport().update()

    def release(self, pos: QPointF, shift: bool) -> None:
        m = self.current
        if m is None or m.kind != "length":
            return
        m.points[-1] = self._point(m, pos, shift)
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
        self.canvas.viewport().update()

    def set_scale(self, scale: Scale) -> None:
        self.scale = scale
        if done := [m for m in self.items if m.done]:
            self.changed.emit(self.describe(done[-1]))
        self.canvas.viewport().update()

    # ------------------------------------------------------------ painting
    def paint(self, painter: QPainter, n: int) -> None:
        mine = [m for m in self.items if m.page == n]
        if not mine:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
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
