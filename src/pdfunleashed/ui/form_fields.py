"""Filling form fields right on the page."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QComboBox, QFrame, QLineEdit, QPlainTextEdit, QWidget

from pdfunleashed.domain.geometry import zoom_to_scale

from . import theme
from .components import plain
from .page_editors import _Editor

if TYPE_CHECKING:
    from .edit_layer import EditLayer

TINT = (0x0B, 0x66, 0xE4, 26)


def paint_fields(painter: QPainter, fields: list[dict], matrix) -> None:
    """Show where something can be filled in."""
    for f in fields:
        if not f["locked"]:
            x0, y0, x1, y1 = matrix.apply_rect(tuple(f["rect"]))
            painter.fillRect(QRectF(x0, y0, x1 - x0, y1 - y0), QColor(*TINT))


class _Toggle(QWidget):
    """A box or button of the form that has the keyboard; the page shows its state."""

    switched = Signal()

    def __init__(self, parent: QWidget, name: str):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, _event) -> None:
        self.switched.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space:
            self.switched.emit()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(theme.LIGHT.accent), 2))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 3, 3)


class FieldEditor(_Editor):
    """One field. Tab goes on to the next one; Escape drops what was typed."""

    stays = True  # the page may change while it is open: another field was just filled
    leave = Signal(int)  # Tab: 1, Shift+Tab: -1

    def __init__(self, layer: EditLayer, page: int, field: dict):
        super().__init__(layer, page)
        self.data = field
        self._value = field["value"]
        kind = field["kind"]
        self.setObjectName("fieldEditor")
        if kind == "choice":
            self.field = QComboBox(self)
            self.field.setEditable(field["free"])
            options = [tuple(o) for o in field["options"]]
            if self._value not in [k for k, _ in options]:
                options.insert(0, (self._value, self._value))
            for key, name in options:
                self.field.addItem(name, key)
            self.field.setCurrentIndex([k for k, _ in options].index(self._value))
            self.field.activated.connect(lambda _i: self._commit())
        elif kind == "text" and field["lines"]:
            self.field = QPlainTextEdit(self._value, self)
            self.field.setFrameShape(QFrame.Shape.NoFrame)
            self.field.document().setDocumentMargin(1)
        elif kind == "text":
            self.field = QLineEdit(self._value, self)
            self.field.setFrame(False)
            if field["max"]:
                self.field.setMaxLength(field["max"])
            self.field.returnPressed.connect(lambda: self.leave.emit(1))
        else:
            self.field = _Toggle(self, field["name"] or self.tr("Zum Ankreuzen"))
            self.field.switched.connect(self._switch)
        name = field["name"]
        if field.get("blank"):
            name = self.tr("Zum Ankreuzen") if kind == "check" else self.tr("Zum Ausfüllen")
        self.field.setAccessibleName(name)
        tip = name
        if field["computed"]:
            tip += "\n" + self.tr("Wird hier nicht automatisch berechnet.")
        self.field.setToolTip(plain(tip))
        self.field.installEventFilter(self)

    def place(self) -> None:
        x0, y0, x1, y1 = self.layer._m(self.page).apply_rect(tuple(self.data["rect"]))
        w, h = round(x1 - x0), round(y1 - y0)
        pad = 0
        if self.data["kind"] in ("check", "radio"):
            pad = 3
        elif self.data["kind"] == "choice":
            h = max(h if not self._is_list(h) else 0, 30)
            w = max(w, 120)
        else:
            w, h = max(w, 40), max(h, 18)
        self.setGeometry(round(x0) - pad, round(y0) - pad, w + 2 * pad, h + 2 * pad)
        self.field.setGeometry(0, 0, self.width(), self.height())
        if self.data["kind"] == "text":
            scale = zoom_to_scale(self.layer.canvas.zoom)
            tall = 12 * scale if self.data["lines"] else 0.65 * h
            px = round(self.data["size"] * scale) if self.data["size"] else round(tall)
            px = max(9, min(px, h - 4))
            # The application's style sheet wins over setFont.
            self.field.setStyleSheet(
                f"{type(self.field).__name__} {{ background: #FFFFFF; color: #101828; padding: 0 1px;"
                f" min-height: 0; border: 2px solid {theme.LIGHT.accent}; border-radius: 0;"
                f" font-family: Arial; font-size: {px}px; }}"
            )

    @staticmethod
    def _is_list(height: int) -> bool:
        return height > 60

    def eventFilter(self, _source, event) -> bool:
        if event.type() == QEvent.Type.KeyPress:
            key, mods = event.key(), event.modifiers()
            if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                self.leave.emit(-1 if key == Qt.Key.Key_Backtab else 1)
                return True
            if key == Qt.Key.Key_Escape:
                self.done.emit(False)
                return True
            enter = key in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            if enter and mods & Qt.KeyboardModifier.ControlModifier:
                self.done.emit(True)
                return True
        return False

    def value(self) -> str:
        if isinstance(self.field, QComboBox):
            at = self.field.currentIndex()
            if self.field.isEditable() and self.field.currentText() != self.field.itemText(at):
                return self.field.currentText()
            return self.field.currentData() or ""
        if isinstance(self.field, QPlainTextEdit):
            return self.field.toPlainText()
        if isinstance(self.field, QLineEdit):
            return self.field.text()
        return self._value

    def _switch(self) -> None:
        on = self.data["on"]
        if self.data["kind"] == "radio":
            if self._value == on:
                return
            value = on
        else:
            value = "" if self._value == on else on
        self._value = value
        self.layer.fill(self.page, self.data, value)

    def _commit(self) -> None:
        if (value := self.value()) != self._value:
            self._value = value
            self.layer.fill(self.page, self.data, value)

    def apply(self) -> None:
        self._commit()

    def focus(self) -> None:
        self.field.setFocus()
        if isinstance(self.field, QLineEdit | QPlainTextEdit):
            self.field.selectAll()
