"""Measuring lengths, paths, areas and angles on the page.

Measurements are drawn over the page and stay there while the document is open. They can be
picked up and changed, deleted, or written into the document as ordinary annotations.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QMenu

from pdfunleashed.domain import measure
from pdfunleashed.domain.measure import Scale

if TYPE_CHECKING:
    from .canvas import PageCanvas

COLOUR = QColor("#d1366f")  # stands out on drawings, which are mostly black, blue and grey
CLOSE_RADIUS = 8.0  # pixels: a click this near the first point closes the area
SNAP_RADIUS = 9.0  # pixels: a point this near a corner of the drawing goes onto it
GRAB_RADIUS = 7.0  # pixels: a press this near a point of a measurement picks it up
LINE_REACH = 6.0  # pixels: a press this near a line of a measurement selects it
CELL = 12.0  # points: corners are kept in a grid of this size to find them quickly
KINDS = ("length", "path", "area", "angle")


@dataclass
class Measurement:
    page: int
    kind: str  # one of KINDS
    points: list[tuple[float, float]] = field(default_factory=list)  # page space
    done: bool = False
    home: tuple = ()  # the page it was made on: id, rotation and size


class MeasureLayer(QObject):
    """Draws measurements over the canvas. ``kind`` is what the next one measures."""

    changed = Signal(str)  # the latest result, for the status bar and screen readers
    keep_wanted = Signal(list)  # measurements to write into the document

    def __init__(self, canvas: PageCanvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.kind = "length"
        self.scale = Scale()
        self.own_scale = False  # set by the user; until then a plan's own scale is used
        self.items: list[Measurement] = []
        self.selected: Measurement | None = None
        self._grab: tuple[Measurement, int | None, tuple[float, float]] | None = None
        self._scales: dict[tuple, list | None] = {}  # page key -> the plan's own scales
        self._corners: dict[tuple, dict | None] = {}  # page key -> grid of corners
        self._snapped: tuple[int, tuple[float, float]] | None = None  # shown while it holds

    # ------------------------------------------------------------ geometry
    def _to_page(self, n: int, pos: QPointF) -> tuple[float, float]:
        return self.canvas.page_matrix(n).inverted().apply(pos.x(), pos.y())

    def _pixels_per_point(self, n: int) -> float:
        """The zoom of page ``n``, whichever way it is turned."""
        m = self.canvas.page_matrix(n)
        return max(1e-6, (m.a**2 + m.b**2) ** 0.5)

    def _to_view(self, n: int, p: tuple[float, float]) -> QPointF:
        return QPointF(*self.canvas.page_matrix(n).apply(*p))

    def _home(self, n: int) -> tuple:
        page = self.canvas._pages[n]
        return page.id, page.rotation, round(page.width, 2), round(page.height, 2)

    @property
    def current(self) -> Measurement | None:
        return self.items[-1] if self.items and not self.items[-1].done else None

    def scale_at(self, n: int, p: tuple[float, float] | None = None) -> tuple[Scale, bool]:
        """The scale for a point on page ``n``, and whether it is the plan's own."""
        if not self.own_scale:
            for item in self._file_scales(n) or ():
                x0, y0, x1, y1 = item["r"]
                if p is None or (x0 <= p[0] <= x1 and y0 <= p[1] <= y1):
                    return Scale(item["factor"]), True
        return self.scale, False

    def describe(self, m: Measurement) -> str:
        scale = self.scale_at(m.page, m.points[0])[0]
        if m.kind == "angle":
            if len(m.points) < 3:
                return measure.format_angle(0)
            return measure.format_angle(measure.angle(*m.points[:3]))
        if m.kind == "area" and len(m.points) >= 3:
            a = measure.format_area(scale.mm(1) ** 2 * measure.area(m.points))
            ring = measure.length([*m.points, m.points[0]])
            return f"{a} · {self.tr('Umfang')} {measure.format_length(scale.mm(ring))}"
        return measure.format_length(scale.mm(measure.length(m.points)))

    def scale_label(self, n: int) -> str:
        scale, own = self.scale_at(n)
        if own:
            return self.tr("Massstab {0} (aus der Datei)").format(scale.label())
        return self.tr("Massstab {0}").format(scale.label())

    def summary(self) -> str:
        """The selected or latest finished measurement, or the scale while there is none."""
        if m := self._chosen():
            return self.describe(m)
        return self.scale_label(max(0, self.canvas.current_page))

    def _chosen(self) -> Measurement | None:
        if self.selected is not None:
            return self.selected
        done = [m for m in self.items if m.done]
        return done[-1] if done else None

    def last_length(self) -> float | None:
        """Points of the selected or latest finished length, to set the scale from."""
        if self.selected is not None and self.selected.kind == "length":
            return measure.length(self.selected.points)
        for m in reversed(self.items):
            if m.done and m.kind == "length":
                return measure.length(m.points)
        return None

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

            def failed(*_) -> None:
                self._corners.pop(key, None)  # asked again at the next move

            self.canvas._worker.request(
                "corners", {"session": self.canvas._session, "page": n}, found,
                failed, priority=7, group=f"measure:{self.canvas._session}",
            )  # fmt: skip
        return self._corners[key]

    def _snap(self, n: int, p: tuple[float, float], free: bool) -> tuple[float, float]:
        """The nearest end or corner of the drawing, if it is close enough."""
        self._snapped = None
        grid = None if free else self._grid(n)
        if not grid:
            return p
        reach = SNAP_RADIUS / self._pixels_per_point(n)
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

    def _file_scales(self, n: int) -> list | None:
        if not 0 <= n < self.canvas.page_count:
            return None
        key = self.canvas.page_key(n)
        if key not in self._scales:
            self._scales[key] = None

            def found(scales: list, _payload) -> None:
                self._scales[key] = scales
                if scales and not self.own_scale:
                    self.changed.emit(self.summary())
                    self.canvas.viewport().update()

            self.canvas._worker.request(
                "scales", {"session": self.canvas._session, "page": n}, found,
                lambda *_: None, priority=7, group=f"measure:{self.canvas._session}",
            )  # fmt: skip
        return self._scales[key]

    def forget(self) -> None:
        """The pages changed: read corners and scales again, and follow pages that moved."""
        self._corners.clear()
        self._scales.clear()
        where = {self._home(n): n for n in range(self.canvas.page_count)}
        kept = []
        for m in self.items:
            if m.done and m.home in where:
                m.page = where[m.home]
                kept.append(m)
        self.items = kept
        if self.selected not in kept:
            self.selected = None
        self._grab = None

    # ------------------------------------------------------------ finding
    def hit(self, pos: QPointF) -> tuple[Measurement, int | None] | None:
        """The finished measurement under ``pos``, and the point there if any."""
        n = self.canvas.page_at(pos)
        if n is None:
            return None
        mine = [m for m in self.items if m.done and m.page == n]
        if self.selected in mine:  # the selected one is on top
            mine.remove(self.selected)
            mine.append(self.selected)
        for m in reversed(mine):
            points = [self._to_view(n, p) for p in m.points]
            for i, q in enumerate(points):
                if (q - pos).manhattanLength() <= GRAB_RADIUS * 1.4:
                    return m, i
        here = (pos.x(), pos.y())
        for m in reversed(mine):
            points = [(q.x(), q.y()) for q in (self._to_view(n, p) for p in m.points)]
            ring = [*points, points[0]] if m.kind == "area" else points
            if any(
                measure.distance_to_line(here, a, b) <= LINE_REACH
                for a, b in itertools.pairwise(ring)
            ) or (m.kind == "area" and measure.inside(here, points)):
                return m, None
        return None

    def cursor_at(self, pos: QPointF) -> Qt.CursorShape:
        if self.current is None and (found := self.hit(pos)):
            if found[1] is None:
                return Qt.CursorShape.SizeAllCursor
            return Qt.CursorShape.PointingHandCursor
        return Qt.CursorShape.CrossCursor

    def select(self, m: Measurement | None) -> None:
        if m is self.selected:
            return
        self.selected = m
        self.changed.emit(self.summary())
        self.canvas.viewport().update()

    # ------------------------------------------------------------ input
    def press(self, pos: QPointF, shift: bool, free: bool = False) -> None:
        m = self.current
        if m is None:
            if found := self.hit(pos):
                item, index = found
                self.select(item)
                self._grab = (item, index, self._to_page(item.page, pos))
                return
            n = self.canvas.page_at(pos)
            self.select(None)
            if n is None:
                return
            p = self._snap(n, self._to_page(n, pos), free)
            self.items.append(Measurement(n, self.kind, [p, p], home=self._home(n)))
        elif m.kind != "length":
            p = self._point(m, pos, shift, free)
            first = self._to_view(m.page, m.points[0])
            if (
                m.kind == "area"
                and len(m.points) > 3
                and (first - pos).manhattanLength() < CLOSE_RADIUS
            ):
                self.finish()
                return
            m.points[-1] = p
            if m.kind == "angle" and len(m.points) == 3:
                m.points.append(p)  # finish drops the point that follows the mouse
                self.finish()
                return
            m.points.append(p)
        self.canvas.viewport().update()

    def _point(self, m: Measurement, pos: QPointF, shift: bool, free: bool) -> tuple[float, float]:
        p = self._to_page(m.page, pos)
        if shift and len(m.points) >= 2:
            self._snapped = None
            return measure.snapped(m.points[-2], p)
        return self._snap(m.page, p, free)

    def move(self, pos: QPointF, shift: bool, free: bool = False) -> None:
        if self._grab:
            self._drag(pos, shift, free)
        elif m := self.current:
            m.points[-1] = self._point(m, pos, shift, free)
            self.changed.emit(self.describe(m))
        elif (n := self.canvas.page_at(pos)) is not None:
            self._snap(n, self._to_page(n, pos), free)  # shows where a click would start
        self.canvas.viewport().update()

    def _drag(self, pos: QPointF, shift: bool, free: bool) -> None:
        m, index, last = self._grab
        p = self._to_page(m.page, pos)
        if index is None:  # the whole measurement
            dx, dy = p[0] - last[0], p[1] - last[1]
            m.points = [(x + dx, y + dy) for x, y in m.points]
            self._grab = (m, None, p)
        else:
            neighbour = m.points[index - 1] if index else m.points[1]
            if shift:
                self._snapped = None
                p = measure.snapped(neighbour, p)
            else:
                p = self._snap(m.page, p, free)
            m.points[index] = p
        self.changed.emit(self.describe(m))

    def release(self, pos: QPointF, shift: bool, free: bool = False) -> None:
        if self._grab:
            self._grab = None
            self._snapped = None
            self.canvas.viewport().update()
            return
        m = self.current
        if m is None or m.kind != "length":
            return
        m.points[-1] = self._point(m, pos, shift, free)
        if measure.length(m.points) * self._pixels_per_point(m.page) < 3:
            self.items.pop()  # a click without a drag
        else:
            self.finish()
        self.canvas.viewport().update()

    def finish(self) -> None:
        m = self.current
        if m is None:
            return
        if m.kind != "length":
            del m.points[-1]  # the point that followed the mouse
            if len(m.points) < {"area": 3, "angle": 3}.get(m.kind, 2):
                self.items.pop()
                self.canvas.viewport().update()
                return
        m.done = True
        self.selected = m
        self.changed.emit(self.describe(m))
        self.canvas.viewport().update()

    def cancel(self) -> None:
        """Drop a measurement that is not finished, e.g. when another tool is chosen."""
        if self.current:
            self.items.pop()
        self._grab = None
        self._snapped = None
        self.select(None)
        self.canvas.viewport().update()

    def key(self, event) -> bool:
        match event.key():
            case Qt.Key.Key_Escape if self.current:
                self.items.pop()
            case Qt.Key.Key_Escape if self.selected:
                self.select(None)
            case Qt.Key.Key_Return | Qt.Key.Key_Enter if self.current:
                self.finish()
            case Qt.Key.Key_Delete | Qt.Key.Key_Backspace if self.current:
                self.items.pop()
            case Qt.Key.Key_Delete | Qt.Key.Key_Backspace if self.selected:
                self.remove(self.selected)
            case Qt.Key.Key_C if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                return self.copy()
            case _:
                return False
        self.canvas.viewport().update()
        return True

    def copy(self) -> bool:
        if m := self._chosen():
            QGuiApplication.clipboard().setText(self.describe(m))
        return m is not None

    def remove(self, m: Measurement) -> None:
        if m in self.items:
            self.items.remove(m)
        if self.selected is m:
            self.selected = None
        self.changed.emit(self.summary())
        self.canvas.viewport().update()

    def clear(self) -> None:
        self.items.clear()
        self.selected = None
        self._grab = None
        self._snapped = None
        self.canvas.viewport().update()

    def set_scale(self, scale: Scale) -> None:
        self.scale = scale
        self.own_scale = True
        if m := self._chosen():
            self.changed.emit(self.describe(m))
        self.canvas.viewport().update()

    # ------------------------------------------------------------ into the document
    def wanted(self, items: list[Measurement]) -> list[dict]:
        """What the document needs to keep these measurements, grouped by the caller."""
        return [
            {"page": m.page, "kind": m.kind, "points": [list(p) for p in m.points],
             "text": self.describe(m)}
            for m in items if m.done
        ]  # fmt: skip

    def keep(self, items: list[Measurement] | None = None) -> None:
        chosen = [m for m in (items if items is not None else self.items) if m.done]
        if chosen:
            self.keep_wanted.emit(chosen)

    def menu(self, pos: QPointF, at: QPoint) -> bool:
        """The context menu: what can be done with the measurement under the mouse."""
        if self.current:
            return False
        found = self.hit(pos)
        if found:
            self.select(found[0])
        done = [m for m in self.items if m.done]
        if not done:
            return False
        menu = QMenu(self.canvas)
        if found:
            m = found[0]
            menu.addAction(self.tr("Ins PDF übernehmen")).triggered.connect(lambda: self.keep([m]))
            menu.addAction(self.tr("Ergebnis kopieren")).triggered.connect(self.copy)
            menu.addAction(self.tr("Löschen")).triggered.connect(lambda: self.remove(m))
            menu.addSeparator()
        menu.addAction(self.tr("Alle Messungen ins PDF übernehmen")).triggered.connect(
            lambda: self.keep()
        )
        menu.addAction(self.tr("Alle Messungen löschen")).triggered.connect(self.clear)
        menu.exec(at)
        return True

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
            chosen = m is self.selected
            path = QPainterPath(points[0])
            for q in points[1:]:
                path.lineTo(q)
            if m.kind == "area" and m.done:
                path.closeSubpath()
                fill = QColor(COLOUR)
                fill.setAlpha(60 if chosen else 40)
                painter.fillPath(path, fill)
            painter.setBrush(Qt.BrushStyle.NoBrush)  # the label before has a filled box
            painter.setPen(QPen(
                COLOUR, 3 if chosen else 2,
                Qt.PenStyle.SolidLine if m.done else Qt.PenStyle.DashLine,
            ))  # fmt: skip
            painter.drawPath(path)
            if m.kind == "angle" and len(points) >= 3:
                self._arc(painter, points)
            ends = points if m.kind != "length" else (points[0], points[-1])
            if chosen:  # handles to pick the points up
                painter.setBrush(Qt.GlobalColor.white)
                painter.setPen(QPen(COLOUR, 1.5))
                for q in ends:
                    painter.drawRect(QRectF(q.x() - 4, q.y() - 4, 8, 8))
                painter.setBrush(Qt.BrushStyle.NoBrush)
            else:
                for q in ends:
                    painter.drawEllipse(q, 3, 3)
            self._label(painter, m, points)
        painter.restore()

    def _arc(self, painter: QPainter, points: list[QPointF]) -> None:
        a, v, b = points[:3]
        r = min(24.0, (a - v).manhattanLength() / 2, (b - v).manhattanLength() / 2)
        if r < 4:
            return
        start = math.degrees(math.atan2(-(a.y() - v.y()), a.x() - v.x()))
        end = math.degrees(math.atan2(-(b.y() - v.y()), b.x() - v.x()))
        span = (end - start + 540) % 360 - 180  # the short way round
        painter.drawArc(
            QRectF(v.x() - r, v.y() - r, 2 * r, 2 * r), round(start * 16), round(span * 16)
        )

    def _label(self, painter: QPainter, m: Measurement, points: list[QPointF]) -> None:
        if m.kind in ("area", "angle") and len(m.points) < 3:
            return
        text = self.describe(m)
        if m.kind == "area":
            at = self._to_view(m.page, measure.centre(m.points))
        elif m.kind == "angle":  # outside the angle, away from both lines
            a, v, b = points[:3]
            ua, ub = a - v, b - v
            ua /= max(1e-6, math.hypot(ua.x(), ua.y()))
            ub /= max(1e-6, math.hypot(ub.x(), ub.y()))
            away = -(ua + ub)
            size = math.hypot(away.x(), away.y())
            away = away / size if size > 1e-3 else QPointF(-ua.y(), ua.x())
            at = v + away * 22
        elif m.kind == "path":
            k = (len(points) - 1) // 2
            at = (points[k] + points[k + 1]) / 2 + QPointF(0, -16)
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
