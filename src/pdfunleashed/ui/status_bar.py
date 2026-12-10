"""Bottom bar: page size, page navigation and zoom, as in mockup 02."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QSpinBox, QWidget

from . import theme
from .actions import ActionRegistry
from .canvas import MAX_ZOOM, MIN_ZOOM
from .components import IconButton, label

_PAPER = {(210, 297): "A4", (297, 420): "A3", (148, 210): "A5", (216, 279): "Letter"}


def describe_size(width_pt: float, height_pt: float) -> str:
    w, h = (round(v * 25.4 / 72) for v in (width_pt, height_pt))
    name = _PAPER.get((min(w, h), max(w, h)))
    return f"{w} × {h} mm" + (f" ({name})" if name else "")


class StatusBar(QWidget):
    page_entered = Signal(int)
    zoom_entered = Signal(float)

    def __init__(self, actions: ActionRegistry, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("statusBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.size_label = label("", "secondary")
        self.state_label = label("", "secondary")
        self.page = QSpinBox(buttonSymbols=QSpinBox.ButtonSymbols.NoButtons)
        self.page.setFixedWidth(56)
        self.page.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page.setKeyboardTracking(False)
        self.page.setAccessibleName(self.tr("Seitenzahl"))
        self.page.valueChanged.connect(lambda v: self.page_entered.emit(v - 1))
        self.total = QLabel()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(int(MIN_ZOOM * 100), int(MAX_ZOOM * 100))
        self.slider.setFixedWidth(140)
        self.slider.setAccessibleName(self.tr("Zoom"))
        self.slider.valueChanged.connect(lambda v: self.zoom_entered.emit(v / 100))
        self.percent = QLabel(alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.percent.setFixedWidth(48)

        left, centre, right = QHBoxLayout(), QHBoxLayout(), QHBoxLayout()
        left.addWidget(self.size_label)
        left.addSpacing(theme.SPACE_M)
        left.addWidget(self.state_label)
        left.addStretch()
        self.history = [IconButton(actions[n]) for n in ("back", "forward")]
        for button in self.history:
            centre.addWidget(button)
            button.hide()
        for name in ("first", "prev"):
            centre.addWidget(IconButton(actions[name]))
        centre.addWidget(self.page)
        centre.addWidget(self.total)
        for name in ("next", "last"):
            centre.addWidget(IconButton(actions[name]))
        right.addStretch()
        right.addWidget(IconButton(actions["zoom_out"]))
        right.addWidget(self.slider)
        right.addWidget(IconButton(actions["zoom_in"]))
        right.addWidget(self.percent)
        row = QHBoxLayout(self)
        row.setContentsMargins(theme.SPACE_M, theme.SPACE_XS, theme.SPACE_M, theme.SPACE_XS)
        for part, stretch in ((left, 1), (centre, 0), (right, 1)):
            part.setSpacing(theme.SPACE_XS)
            row.addLayout(part, stretch)
        self.clear()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        wide = event.size().width() > 820
        self.slider.setVisible(wide)
        self.size_label.setVisible(wide)

    def clear(self) -> None:
        self.setEnabled(False)
        self.set_page(0, 0)
        self.set_zoom(1.0)
        self.size_label.clear()
        self.state_label.clear()

    def set_history(self, back: bool, forward: bool) -> None:
        for button in self.history:  # only once there is somewhere to go
            button.setVisible(back or forward)

    def set_page(self, index: int, count: int) -> None:
        self.page.blockSignals(True)
        self.page.setRange(1 if count else 0, count)
        self.page.setValue(index + 1 if count else 0)
        self.page.blockSignals(False)
        self.total.setText(f"/ {count}")

    def set_zoom(self, zoom: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(round(zoom * 100))
        self.slider.blockSignals(False)
        self.percent.setText(f"{round(zoom * 100)} %")

    def set_zoom_enabled(self, on: bool) -> None:
        self.slider.setEnabled(on)
        self.percent.setEnabled(on)

    def set_state(self, text: str) -> None:
        self.state_label.setText(text)

    def set_info(self, text: str) -> None:
        self.size_label.setText(text)

    def set_size(self, width_pt: float, height_pt: float) -> None:
        self.size_label.setText(describe_size(width_pt, height_pt))
