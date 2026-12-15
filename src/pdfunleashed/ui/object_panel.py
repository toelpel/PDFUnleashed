"""Exact position and size of what is selected, and lining several things up.

It opens on request beside the page and pushes the page aside instead of covering it. How
things look (colours, lines, fonts) stays in the style bar: one place for each setting.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .components import IconButton
from .icons import icon

if TYPE_CHECKING:
    from .edit_layer import EditLayer, Ref

MM = 25.4 / 72  # millimetres per point
Box = tuple[float, float, float, float]


class ObjectPanel(QFrame):
    """Shown beside the page; the page grows back when it is closed."""

    closed = Signal()

    def __init__(self, layer: EditLayer):
        super().__init__()
        self._layer = layer
        self._loading = False
        self.setObjectName("objectPanel")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMinimumWidth(236)
        self.setMaximumWidth(300)
        box = QVBoxLayout(self)
        box.setContentsMargins(theme.SPACE_M, theme.SPACE_S, theme.SPACE_S, theme.SPACE_M)
        box.setSpacing(theme.SPACE_S)

        top = QHBoxLayout()
        title = QLabel(self.tr("Eigenschaften"))
        title.setProperty("role", "heading")
        top.addWidget(title, 1)
        close = IconButton(icon_=icon("x"), label=self.tr("Schliessen"))
        close.clicked.connect(self.closed.emit)
        top.addWidget(close)
        box.addLayout(top)
        self.what = QLabel()
        self.what.setProperty("role", "secondary")
        self.what.setWordWrap(True)
        box.addWidget(self.what)

        self.geometry = QWidget()
        grid = QGridLayout(self.geometry)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(theme.SPACE_XS)
        heading = QLabel(self.tr("Position und Grösse"))
        heading.setProperty("role", "subheading")
        grid.addWidget(heading, 0, 0, 1, 4)
        self.x = self._number(self.tr("Abstand von links"), 0)
        self.y = self._number(self.tr("Abstand von oben"), 0)
        self.w = self._number(self.tr("Breite"), 1)
        self.h = self._number(self.tr("Höhe"), 1)
        for row, col, text, field in (
            (1, 0, "X", self.x), (1, 2, "Y", self.y),
            (2, 0, self.tr("B"), self.w), (2, 2, self.tr("H"), self.h),
        ):  # fmt: skip
            label = QLabel(text)
            label.setBuddy(field)
            label.setToolTip(field.accessibleName())
            grid.addWidget(label, row, col)
            grid.addWidget(field, row, col + 1)
        self.ratio = QCheckBox(self.tr("Seitenverhältnis beibehalten"))
        self.ratio.setChecked(True)
        grid.addWidget(self.ratio, 3, 0, 1, 4)
        box.addWidget(self.geometry)

        self.lining = QWidget()
        lining = QVBoxLayout(self.lining)
        lining.setContentsMargins(0, 0, 0, 0)
        lining.setSpacing(theme.SPACE_XS)
        self.lining_title = QLabel()
        self.lining_title.setProperty("role", "subheading")
        lining.addWidget(self.lining_title)
        names = {
            "left": self.tr("Links ausrichten"),
            "center": self.tr("Horizontal zentrieren"),
            "right": self.tr("Rechts ausrichten"),
            "top": self.tr("Oben ausrichten"),
            "middle": self.tr("Vertikal zentrieren"),
            "bottom": self.tr("Unten ausrichten"),
            "across": self.tr("Waagrecht gleichmässig verteilen"),
            "down": self.tr("Senkrecht gleichmässig verteilen"),
        }
        self.aligns: dict[str, IconButton] = {}
        for keys in (("left", "center", "right"), ("top", "middle", "bottom")):
            row = QHBoxLayout()
            row.setSpacing(2)
            for key in keys:
                button = self._button(_ICONS[key], names[key], lambda key=key: self.align(key))
                self.aligns[key] = button
                row.addWidget(button)
            row.addStretch(1)
            lining.addLayout(row)
        self.spread = QWidget()
        row = QHBoxLayout(self.spread)
        row.setContentsMargins(0, theme.SPACE_XS, 0, 0)
        row.setSpacing(2)
        label = QLabel(self.tr("Verteilen"))
        label.setProperty("role", "subheading")
        row.addWidget(label)
        for key in ("across", "down"):
            row.addWidget(
                self._button(_ICONS[key], names[key], lambda key=key: self.distribute(key))
            )
        row.addStretch(1)
        lining.addWidget(self.spread)
        box.addWidget(self.lining)

        self.hint = QLabel()
        self.hint.setProperty("role", "secondary")
        self.hint.setWordWrap(True)
        box.addWidget(self.hint)
        box.addStretch(1)
        layer.selection_changed.connect(self.refresh)
        self.refresh()

    def _number(self, name: str, low: float) -> QDoubleSpinBox:
        field = QDoubleSpinBox(minimum=low, maximum=5000, decimals=1, suffix=" mm")
        field.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        field.setAccessibleName(name)
        field.setToolTip(name)
        field.setKeyboardTracking(False)
        field.editingFinished.connect(self._typed)
        return field

    def _button(self, name: str, text: str, fn: Callable[[], None]) -> IconButton:
        button = IconButton(icon_=icon(name), label=text)
        button.clicked.connect(lambda _checked=False: fn())
        return button

    # ------------------------------------------------------------ what is selected
    def _chosen(self) -> list[tuple[Ref, dict]]:
        """What has a place of its own: objects and pictures of the first page selected."""
        chosen = [(r, d) for r, d in self._layer.selected() if r.kind in ("object", "image")]
        return [(r, d) for r, d in chosen if r.page == chosen[0][0].page] if chosen else []

    def refresh(self) -> None:
        chosen = self._chosen()
        others = len(self._layer.selection) - len(chosen)
        self.geometry.setVisible(len(chosen) == 1)
        self.lining.setVisible(bool(chosen))
        self.spread.setVisible(len(chosen) >= 3)
        many = len(chosen) > 1
        self.lining_title.setText(
            self.tr("Aneinander ausrichten") if many else self.tr("Auf der Seite ausrichten")
        )
        if not chosen:
            self.what.setText("")
            self.hint.setText(
                self.tr("Kommentare lassen sich mit der Maus verschieben.") if others
                else self.tr("Wählen Sie ein Bild, eine Form oder einen Textkasten aus.")
            )  # fmt: skip
            return
        self.hint.setText("")
        self.what.setText(
            self.tr("{0} Objekte").format(len(chosen)) if many else self._kind(*chosen[0])
        )
        if len(chosen) == 1:
            x0, y0, x1, y1 = self._layer.shown_rect(*chosen[0])
            self._loading = True
            for field, value in ((self.x, x0), (self.y, y0), (self.w, x1 - x0), (self.h, y1 - y0)):
                field.setValue(value * MM)
            frame = chosen[0][1].get("frame", (1, 0, 0, 1))
            slanted = all(abs(v) > 1e-3 for v in frame[:4])
            for field in (self.w, self.h):
                field.setEnabled(not slanted)
                field.setToolTip(
                    self.tr("Bei schräg gedrehten Objekten lässt sich nur die Position ändern.")
                    if slanted else field.accessibleName()
                )  # fmt: skip
            picture = chosen[0][0].kind == "image" or chosen[0][1].get("type") == "image"
            self.ratio.setEnabled(not slanted)
            self.ratio.setChecked(picture)
            self._loading = False

    # ------------------------------------------------------------ changing it
    def _typed(self) -> None:
        chosen = self._chosen()
        if self._loading or len(chosen) != 1:
            return
        x0, y0, x1, y1 = self._layer.shown_rect(*chosen[0])
        w, h = self.w.value() / MM, self.h.value() / MM
        if self.ratio.isChecked() and x1 > x0 and y1 > y0:
            if abs(w - (x1 - x0)) > 0.05:
                h = w * (y1 - y0) / (x1 - x0)
            elif abs(h - (y1 - y0)) > 0.05:
                w = h * (x1 - x0) / (y1 - y0)
        x, y = self.x.value() / MM, self.y.value() / MM
        new = (x, y, x + w, y + h)
        if max(abs(a - b) for a, b in zip(new, (x0, y0, x1, y1), strict=True)) > 0.05:
            self._layer.place([(chosen[0][0], new)])

    def align(self, how: str) -> None:
        chosen = self._chosen()
        if not chosen:
            return
        boxes = [self._layer.shown_rect(r, d) for r, d in chosen]
        if len(chosen) == 1:
            w, h = self._layer.shown_size(chosen[0][0].page)
            bounds = (0.0, 0.0, w, h)
        else:
            bounds = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                      max(b[2] for b in boxes), max(b[3] for b in boxes))  # fmt: skip
        self._layer.place(
            [(r, aligned(b, bounds, how)) for (r, _), b in zip(chosen, boxes, strict=True)]
        )

    def distribute(self, how: str) -> None:
        chosen = self._chosen()
        if len(chosen) < 3:
            return
        boxes = [self._layer.shown_rect(r, d) for r, d in chosen]
        new = spread(boxes, how)
        self._layer.place([(r, b) for (r, _), b in zip(chosen, new, strict=True)])

    def _kind(self, ref: Ref, data: dict) -> str:
        if ref.kind == "image":
            return self.tr("Bild der Seite")
        return {
            "text": self.tr("Textkasten"),
            "rect": self.tr("Rechteck"),
            "ellipse": self.tr("Ellipse"),
            "line": self.tr("Linie"),
            "arrow": self.tr("Pfeil"),
            "ink": self.tr("Zeichnung"),
            "image": self.tr("Bild"),
        }.get(data.get("type", ""), self.tr("Objekt"))


_ICONS = {
    "left": "align-start-vertical",
    "center": "align-center-vertical",
    "right": "align-end-vertical",
    "top": "align-start-horizontal",
    "middle": "align-center-horizontal",
    "bottom": "align-end-horizontal",
    "across": "align-horizontal-distribute-center",
    "down": "align-vertical-distribute-center",
}


def aligned(box: Box, bounds: Box, how: str) -> Box:
    """``box`` moved so that one of its edges or its middle meets that of ``bounds``."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    left, top, right, bottom = bounds
    x = {"left": left, "center": (left + right - w) / 2, "right": right - w}.get(how, x0)
    y = {"top": top, "middle": (top + bottom - h) / 2, "bottom": bottom - h}.get(how, y0)
    return (x, y, x + w, y + h)


def spread(boxes: list[Box], how: str) -> list[Box]:
    """The same gaps between neighbours; the first and the last stay where they are."""
    a, b = (0, 2) if how == "across" else (1, 3)
    order = sorted(range(len(boxes)), key=lambda i: boxes[i][a] + boxes[i][b])
    first, last = boxes[order[0]], boxes[order[-1]]
    room = last[b] - first[a] - sum(boxes[i][b] - boxes[i][a] for i in order)
    gap = room / (len(boxes) - 1)
    out = list(boxes)
    at = first[a]
    for i in order:
        size = boxes[i][b] - boxes[i][a]
        moved = list(boxes[i])
        moved[a], moved[b] = at, at + size
        out[i] = tuple(moved)
        at += size + gap
    return out
