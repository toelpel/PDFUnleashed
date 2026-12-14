"""Drawing and changing form fields on the page: the tool «Formularfelder bearbeiten».

A drag on an empty place draws a new field of the chosen kind, a click puts one of the usual size
there. A field is picked up to move it, its corners change its size, Delete removes it and a
double click shows what it is called and how it behaves. Every change goes through the document,
with undo, like any other edit.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QCheckBox, QLineEdit, QMenu, QPlainTextEdit, QSpinBox, QWidget

from . import theme
from .dialogs import _Form, tr

if TYPE_CHECKING:
    from .canvas import PageCanvas

KINDS = ("text", "lines", "check", "choice")
# Points: what a click without a drag makes.
SIZES = {"text": (160, 20), "lines": (240, 60), "check": (12, 12), "choice": (160, 20)}
MIN_DRAG = 4.0  # pixels: less is a click
HANDLE = 7.0  # pixels
STEP, BIG_STEP = 1.0, 10.0  # points the arrow keys move a field
COLOUR = QColor(theme.LIGHT.accent)


class FormDesigner(QObject):
    """The form fields of the pages, as boxes to draw, pick up and change."""

    told = Signal(str)  # what happened, for the message bar

    def __init__(self, canvas: PageCanvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.kind = "text"
        self.selected: tuple[int, int] | None = None  # page, xref
        # ("new" | "move" | "size", page, field or None, start in page space, now, corner)
        self._drag: tuple | None = None
        self._moved = False

    # ------------------------------------------------------------ geometry
    def _to_page(self, n: int, pos: QPointF) -> tuple[float, float]:
        return self.canvas.page_matrix(n).inverted().apply(pos.x(), pos.y())

    def _view_rect(self, n: int, rect) -> QRectF:
        x0, y0, x1, y1 = self.canvas.page_matrix(n).apply_rect(tuple(rect))
        return QRectF(QPointF(x0, y0), QPointF(x1, y1)).normalized()

    def field(self, n: int, xref: int) -> dict | None:
        return next((f for f in self.canvas.fields(n) or () if f["xref"] == xref), None)

    def current(self) -> tuple[int, dict] | None:
        if self.selected and (f := self.field(*self.selected)):
            return self.selected[0], f
        return None

    def _corner(self, n: int, f: dict, pos: QPointF) -> int | None:
        """Which corner of the field's box on screen is under ``pos``: 0 to 3, or None."""
        r = self._view_rect(n, f["rect"])
        corners = (r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft())
        for i, c in enumerate(corners):
            if abs(c.x() - pos.x()) <= HANDLE and abs(c.y() - pos.y()) <= HANDLE:
                return i
        return None

    def hit(self, pos: QPointF) -> tuple[int, dict] | None:
        n = self.canvas.page_at(pos)
        if n is None:
            return None
        for f in reversed(self.canvas.fields(n) or ()):
            if self._view_rect(n, f["rect"]).adjusted(-2, -2, 2, 2).contains(pos):
                return n, f
        return None

    def cursor_at(self, pos: QPointF) -> Qt.CursorShape:
        if (cur := self.current()) and (i := self._corner(*cur, pos)) is not None:
            r = self._view_rect(cur[0], cur[1]["rect"])
            corner = (r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft())[i]
            falling = (corner.x() < r.center().x()) == (corner.y() < r.center().y())
            return Qt.CursorShape.SizeFDiagCursor if falling else Qt.CursorShape.SizeBDiagCursor
        if self.hit(pos):
            return Qt.CursorShape.SizeAllCursor
        return Qt.CursorShape.CrossCursor

    def select(self, n: int | None, xref: int | None = None) -> None:
        self.selected = None if n is None or xref is None else (n, xref)
        self.canvas.viewport().update()

    def forget(self) -> None:
        self._drag = None
        self.select(None)

    # ------------------------------------------------------------ input
    def press(self, pos: QPointF) -> None:
        self._moved = False
        if (cur := self.current()) and (corner := self._corner(*cur, pos)) is not None:
            n, f = cur
            self._drag = ("size", n, f, self._to_page(n, pos), self._to_page(n, pos), corner)
            return
        if found := self.hit(pos):
            n, f = found
            self.select(n, f["xref"])
            self._drag = ("move", n, f, self._to_page(n, pos), self._to_page(n, pos), None)
            return
        self.select(None)
        n = self.canvas.page_at(pos)
        if n is not None:
            p = self._to_page(n, pos)
            self._drag = ("new", n, None, p, p, None)

    def move(self, pos: QPointF) -> None:
        if not self._drag:
            return
        what, n, f, start, _, corner = self._drag
        self._drag = (what, n, f, start, self._to_page(n, pos), corner)
        a = self.canvas.page_matrix(n).apply(*start)
        self._moved = self._moved or (QPointF(*a) - pos).manhattanLength() >= MIN_DRAG
        self.canvas.viewport().update()

    def release(self, pos: QPointF) -> None:
        if not self._drag:
            return
        self.move(pos)
        what, n, f, start, now, corner = self._drag
        self._drag = None
        if what == "new":
            self._add(n, self._new_rect(n, start, now))
        elif self._moved:
            self._change(n, f, rect=self._changed_rect(what, f, start, now, corner))
        self.canvas.viewport().update()

    def double_click(self, pos: QPointF) -> None:
        if found := self.hit(pos):
            self.select(found[0], found[1]["xref"])
            self.properties()

    def key(self, event) -> bool:
        cur = self.current()
        steps = {
            Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
            Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1),
        }  # fmt: skip
        match event.key():
            case Qt.Key.Key_Escape if self._drag or self.selected:
                self._drag = None
                self.select(None)
            case Qt.Key.Key_Delete | Qt.Key.Key_Backspace if cur:
                self.remove()
            case Qt.Key.Key_Return | Qt.Key.Key_Enter | Qt.Key.Key_F2 if cur:
                self.properties()
            case key if key in steps and cur:
                n, f = cur
                size = BIG_STEP if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else STEP
                dx, dy = steps[key]
                # The arrows move the field as it is seen, also on a turned page.
                x, y = self.canvas.page_matrix(n).inverted().apply(dx, dy)
                ox, oy = self.canvas.page_matrix(n).inverted().apply(0, 0)
                ux, uy = x - ox, y - oy
                length = max(1e-6, (ux * ux + uy * uy) ** 0.5)
                ux, uy = ux / length * size, uy / length * size
                x0, y0, x1, y1 = f["rect"]
                self._change(n, f, rect=[x0 + ux, y0 + uy, x1 + ux, y1 + uy])
            case _:
                return False
        self.canvas.viewport().update()
        return True

    def menu(self, pos: QPointF, at: QPoint) -> bool:
        found = self.hit(pos)
        if not found:
            return False
        self.select(found[0], found[1]["xref"])
        menu = QMenu(self.canvas)
        menu.addAction(self.tr("Eigenschaften …")).triggered.connect(self.properties)
        menu.addAction(self.tr("Löschen")).triggered.connect(self.remove)
        menu.exec(at)
        return True

    # ------------------------------------------------------------ rectangles
    def _new_rect(self, n: int, start, now) -> list[float]:
        if not self._moved:  # a click: the usual size as seen, the click at its left middle
            m = self.canvas.page_matrix(n)
            zoom = max(1e-6, (m.a**2 + m.b**2) ** 0.5)
            w, h = (v * zoom for v in SIZES[self.kind])
            x, y = m.apply(*start)
            x0, y0, x1, y1 = m.inverted().apply_rect((x, y - h / 2, x + w, y + h / 2))
            return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
        return [min(start[0], now[0]), min(start[1], now[1]),
                max(start[0], now[0]), max(start[1], now[1])]  # fmt: skip

    @staticmethod
    def _changed_rect(what, f, start, now, _corner=None) -> list[float]:
        x0, y0, x1, y1 = f["rect"]
        dx, dy = now[0] - start[0], now[1] - start[1]
        if what == "move":
            return [x0 + dx, y0 + dy, x1 + dx, y1 + dy]
        # The corner that was picked up follows the mouse; the opposite one stays.
        xs, ys = [x0, x1], [y0, y1]
        grabbed = (start[0], start[1])
        ix = 0 if abs(grabbed[0] - x0) <= abs(grabbed[0] - x1) else 1
        iy = 0 if abs(grabbed[1] - y0) <= abs(grabbed[1] - y1) else 1
        xs[ix] += dx
        ys[iy] += dy
        return [min(xs), min(ys), max(xs), max(ys)]

    # ------------------------------------------------------------ changes
    def _done(self, n: int, then=None):
        def done(made: dict) -> None:
            if "fields" in made and n < self.canvas.page_count:
                self.canvas._pages[n].fields = made["fields"]
            if then:
                then(made)
            self.canvas.viewport().update()

        return done

    def _add(self, n: int, rect: list[float]) -> None:
        kind = self.kind

        def then(made: dict) -> None:
            self.select(n, made["xref"])
            f = self.field(n, made["xref"])
            name = f["field"] if f else ""
            if kind == "choice":
                self.properties()  # a list needs its entries
            else:
                self.told.emit(self.tr("Feld «{0}» erstellt. Doppelklick zeigt seine "
                                       "Eigenschaften.").format(name))  # fmt: skip

        self.canvas.layer.ask(n, "field_add", {"kind": kind, "rect": rect}, self._done(n, then))

    def _change(self, n: int, f: dict, rect=None, values=None) -> None:
        args = {"xref": f["xref"]}
        if rect is not None:
            args["rect"] = [round(v, 2) for v in rect]
        if values:
            args["values"] = values
        self.canvas.layer.ask(n, "field_change", args, self._done(n))

    def remove(self) -> None:
        if cur := self.current():
            n, f = cur
            self.selected = None
            self.canvas.layer.ask(n, "field_remove", {"xref": f["xref"]}, self._done(n))

    def properties(self) -> None:
        if not (cur := self.current()):
            return
        n, f = cur
        dialog = FieldDialog(self.canvas, f)
        if dialog.exec() and (values := dialog.changes()):
            self._change(n, f, values=values)

    # ------------------------------------------------------------ painting
    def paint(self, painter: QPainter, n: int) -> None:
        fields = self.canvas.fields(n) or ()
        drag = self._drag if self._drag and self._drag[1] == n else None
        if not fields and not drag:
            return
        painter.save()
        metrics = QFontMetricsF(painter.font())
        for f in fields:
            rect = f["rect"]
            if drag and drag[0] != "new" and drag[2]["xref"] == f["xref"] and self._moved:
                rect = self._changed_rect(drag[0], f, drag[3], drag[4], drag[5])
            r = self._view_rect(n, rect)
            chosen = self.selected == (n, f["xref"])
            fill = QColor(COLOUR)
            fill.setAlpha(45 if chosen else 22)
            painter.fillRect(r, fill)
            painter.setPen(QPen(COLOUR, 2 if chosen else 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(r)
            name = f.get("field") or f["name"]
            if r.width() > 24:
                text = metrics.elidedText(name, Qt.TextElideMode.ElideRight, r.width() - 4)
                painter.setPen(COLOUR.darker(140))
                painter.drawText(QPointF(r.left() + 2, r.top() - 3), text)
            if chosen:
                painter.setPen(QPen(COLOUR, 1.5))
                painter.setBrush(Qt.GlobalColor.white)
                for c in (r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()):
                    painter.drawRect(QRectF(c.x() - 4, c.y() - 4, 8, 8))
        if drag and drag[0] == "new" and self._moved:
            r = self._view_rect(n, self._new_rect(n, drag[3], drag[4]))
            painter.setPen(QPen(COLOUR, 1.5, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(r)
        painter.restore()


class FieldDialog(_Form):
    """What a field is called and how it behaves. ``changes()`` gives what was changed."""

    def __init__(self, parent: QWidget, field: dict):
        super().__init__(parent, tr("Formularfeld"), tr("Übernehmen"))
        self.field = field
        self.name = self.row(tr("Name:"), QLineEdit(field.get("field") or field["name"]))
        if field.get("shared"):
            self.name.setEnabled(False)
            self.name.setToolTip(tr("Das Feld gehört zu einer Gruppe; ihr Name bleibt."))
        self.tip = self.row(tr("Beschreibung:"), QLineEdit(field.get("tip", "")))
        self.tip.setPlaceholderText(tr("Was Bildschirmleser und der Hinweis beim Feld sagen"))
        self.required = QCheckBox(tr("Muss ausgefüllt werden"))
        self.required.setChecked(field.get("required", False))
        self.form.addRow("", self.required)
        self.read_only = QCheckBox(tr("Nur lesen"))
        self.read_only.setChecked(field.get("read_only", False))
        self.form.addRow("", self.read_only)
        self.lines = self.max = self.size = self.options = self.free = None
        if field["kind"] == "text":
            self.lines = QCheckBox(tr("Mehrere Zeilen"))
            self.lines.setChecked(field.get("lines", False))
            self.form.addRow("", self.lines)
            self.max = self.row(tr("Höchstens Zeichen:"), QSpinBox(minimum=0, maximum=10_000))
            self.max.setSpecialValueText(tr("beliebig viele"))
            self.max.setValue(field.get("max", 0))
        if field["kind"] in ("text", "choice"):
            self.size = self.row(tr("Schriftgrösse:"), QSpinBox(minimum=0, maximum=72,
                                                                suffix=" pt"))  # fmt: skip
            self.size.setSpecialValueText(tr("automatisch"))
            self.size.setValue(round(field.get("size", 0) or 0))
        if field["kind"] == "choice":
            self.options = self.row(tr("Einträge:"), QPlainTextEdit())
            self.options.setPlaceholderText(tr("Ein Eintrag pro Zeile"))
            self.options.setPlainText("\n".join(o[1] for o in field.get("options", ())))
            self.options.setMinimumHeight(theme.CONTROL_HEIGHT * 4)
            self.free = QCheckBox(tr("Eigene Eingabe erlaubt"))
            self.free.setChecked(field.get("free", False))
            self.form.addRow("", self.free)

    def _values(self) -> dict:
        out = {"name": self.name.text().strip(), "tip": self.tip.text().strip(),
               "required": self.required.isChecked(), "read_only": self.read_only.isChecked()}  # fmt: skip
        if self.lines is not None:
            out |= {"lines": self.lines.isChecked(), "max": self.max.value()}
        if self.size is not None:
            out["size"] = self.size.value()
        if self.options is not None:
            out["options"] = [t.strip() for t in self.options.toPlainText().splitlines()]
            out["free"] = self.free.isChecked()
        return out

    def _before(self) -> dict:
        f = self.field
        out = {"name": f.get("field") or f["name"], "tip": f.get("tip", ""),
               "required": f.get("required", False), "read_only": f.get("read_only", False)}  # fmt: skip
        if self.lines is not None:
            out |= {"lines": f.get("lines", False), "max": f.get("max", 0)}
        if self.size is not None:
            out["size"] = round(f.get("size", 0) or 0)
        if self.options is not None:
            out["options"] = [o[1] for o in f.get("options", ())]
            out["free"] = f.get("free", False)
        return out

    def accept(self) -> None:
        values = self._values()
        if not values["name"]:
            self.show_error(tr("Ein Feld braucht einen Namen."))
            return
        if self.options is not None and not [o for o in values["options"] if o]:
            self.show_error(tr("Eine Auswahlliste braucht mindestens einen Eintrag."))
            return
        super().accept()

    def changes(self) -> dict:
        before, after = self._before(), self._values()
        if self.field.get("shared"):
            after.pop("name")
        return {k: v for k, v in after.items() if before.get(k) != v}
