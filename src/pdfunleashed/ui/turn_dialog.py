"""Turning pages by any angle, for scans that lie a little askew."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QPushButton, QSlider

from . import theme
from .components import IconButton, label
from .dialogs import tr
from .icons import icon
from .page_dialogs import _PagesForm
from .previews import PageView

if TYPE_CHECKING:
    from .document_view import DocumentView

NEAR = 15  # degrees the slider covers; the field goes further
MOST = 180


class TurnView(PageView):
    """The page turns at once while the angle changes; lines help to see what is straight."""

    turned = Signal(float)  # the wanted angle, from dragging

    def __init__(self, *args):
        super().__init__(*args)
        self.angle = 0.0  # clockwise
        self._from: tuple[float, float] | None = None  # direction of the mouse, angle then
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def set_angle(self, angle: float) -> None:
        self.angle = angle
        self.update()

    def paint_pages(self, painter: QPainter) -> None:
        if not self._pixmap:
            return
        r = self.page_rect()
        painter.translate(r.center())
        painter.rotate(self.angle)
        painter.drawPixmap(r.translated(-r.center()), self._pixmap, QRectF(self._pixmap.rect()))

    def paint_over(self, painter: QPainter) -> None:
        r, step = self.page_rect(), 36
        colour = QColor(theme.LIGHT.accent)
        colour.setAlpha(70)
        painter.setPen(QPen(colour, 1))
        for k in range(1, int(r.height() // step) + 1):
            y = r.top() + k * step
            painter.drawLine(QLineF(r.left(), y, r.right(), y))
        for k in range(1, int(r.width() // step) + 1):
            x = r.left() + k * step
            painter.drawLine(QLineF(x, r.top(), x, r.bottom()))

    def _direction(self, pos: QPointF) -> float:
        d = pos - self.page_rect().center()
        return math.degrees(math.atan2(d.y(), d.x()))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._from = self._direction(event.position()), self.angle
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:
        if self._from:
            start, angle = self._from
            by = (self._direction(event.position()) - start + 180) % 360 - 180
            self.turned.emit(max(-MOST, min(MOST, round(angle + by, 1))))

    def mouseReleaseEvent(self, _event) -> None:
        self._from = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)


class TurnDialog(_PagesForm):
    """``angle``: degrees clockwise."""

    def __init__(self, view: DocumentView):
        super().__init__(view, tr("Frei drehen"), tr("Drehen"), TurnView, "chosen")
        self.resize(860, 640)
        self.field = QDoubleSpinBox(minimum=-MOST, maximum=MOST, singleStep=0.1, decimals=1)
        self.field.setSuffix("°")
        self.field.setAccelerated(True)
        self.row(tr("Winkel:"), self.field)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(-NEAR * 10, NEAR * 10)
        self.slider.setPageStep(5)
        self.slider.setMinimumWidth(200)
        self.slider.setAccessibleName(tr("Winkel"))
        row = QHBoxLayout()
        for name, text, by in (
            ("rotate-ccw", tr("0.1° nach links"), -0.1), ("rotate-cw", tr("0.1° nach rechts"), 0.1),
        ):  # fmt: skip
            button = IconButton(icon_=icon(name), label=text)
            button.setAutoRepeat(True)
            button.clicked.connect(
                lambda _on=False, by=by: self.field.setValue(self.field.value() + by)
            )
            row.addWidget(button)
        row.insertWidget(1, self.slider, 1)
        self.form.addRow(row)
        self.auto = QPushButton(tr("Automatisch gerade richten"))
        self.auto.clicked.connect(self._find)
        self.form.addRow(self.auto)
        self._help = tr(
            "Regler schieben oder die Seite mit der Maus drehen, bis die Zeilen den Linien folgen."
        )
        self.hint = label(self._help, "secondary")
        self.hint.setWordWrap(True)
        self.hint.setFixedWidth(260)
        self.form.addRow(self.hint)
        self.add_scope()
        self.field.valueChanged.connect(self._changed)
        self.slider.valueChanged.connect(lambda v: self.field.setValue(v / 10))
        self.picture.turned.connect(self.field.setValue)
        self._changed(0.0)

    @property
    def angle(self) -> float:
        return round(self.field.value(), 1)

    def _changed(self, value: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(round(value * 10))
        self.slider.blockSignals(False)
        self.picture.set_angle(value)
        self.error.hide()
        self.hint.setText(self._help)
        self.ok.setEnabled(self.angle != 0)

    def _find(self) -> None:
        def found(result: dict, _payload) -> None:
            if result["angle"] is None:
                self.show_error(
                    tr("Auf dieser Seite wurden keine Textzeilen erkannt. Bitte von Hand drehen.")
                )
                return
            self.field.setValue(-result["angle"])
            if not self.angle:
                self.hint.setText(tr("Die Seite ist bereits gerade."))

        self.view._worker.request(
            "tilt", {"session": self.view.session, "page": self.picture.page},
            found, lambda _code, message: self.show_error(message), priority=2,
            group=self.picture._group,
        )  # fmt: skip
