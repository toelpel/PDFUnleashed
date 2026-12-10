"""Taking a table out of a page: correct the grid, then copy it or save it as Excel or CSV."""

from __future__ import annotations

import csv
import itertools
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QMimeData, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.domain import tables
from pdfunleashed.infrastructure import excel

from . import theme
from .components import label
from .document_view import DocumentView
from .icons import icon

DPI = 144
GRAB = 6  # logical pixels around a line
LEAST = 4.0  # points between two lines


def tr(text: str) -> str:
    return QCoreApplication.translate("Table", text)


class GridView(QWidget):
    """The part of the page with the grid on it. Lines can be pulled, added and removed."""

    changed = Signal()

    def __init__(self, box: list[float]):
        super().__init__()
        self.box = box
        self.xs: list[float] = []
        self.ys: list[float] = []
        self.chosen: tuple[str, int] | None = None  # "x" or "y", number of the line
        self.adding = ""  # "x", "y": the next click adds a line
        self._image: QPixmap | None = None
        self._pull = False
        self.setMinimumSize(320, 240)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(tr("Raster der Tabelle"))

    def set_image(self, image: QImage) -> None:
        self._image = QPixmap.fromImage(image)
        self.update()

    def set_lines(self, xs: list[float], ys: list[float]) -> None:
        self.xs, self.ys = list(xs), list(ys)
        self.chosen = None
        self._announce()

    def _announce(self) -> None:
        self.update()
        self.changed.emit()

    # ------------------------------------------------------------ geometry
    def frame(self) -> QRectF:
        x0, y0, x1, y1 = self.box
        room = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        s = min(room.width() / (x1 - x0), room.height() / (y1 - y0))
        w, h = (x1 - x0) * s, (y1 - y0) * s
        return QRectF(room.x() + (room.width() - w) / 2, room.y() + (room.height() - h) / 2, w, h)

    def to_view(self, x: float, y: float) -> QPointF:
        f, (x0, y0, x1, y1) = self.frame(), self.box
        return QPointF(f.x() + (x - x0) / (x1 - x0) * f.width(),
                       f.y() + (y - y0) / (y1 - y0) * f.height())  # fmt: skip

    def _to_page(self, pos: QPointF) -> tuple[float, float]:
        f, (x0, y0, x1, y1) = self.frame(), self.box
        return (x0 + (pos.x() - f.x()) / f.width() * (x1 - x0),
                y0 + (pos.y() - f.y()) / f.height() * (y1 - y0))  # fmt: skip

    def line_at(self, pos: QPointF) -> tuple[str, int] | None:
        near = []
        for i, x in enumerate(self.xs):
            near.append((abs(self.to_view(x, 0).x() - pos.x()), "x", i))
        for i, y in enumerate(self.ys):
            near.append((abs(self.to_view(0, y).y() - pos.y()), "y", i))
        best = min(near, default=(GRAB + 1, "", 0))
        return best[1:] if best[0] <= GRAB else None

    # ------------------------------------------------------------ changing
    def _lines(self, kind: str) -> list[float]:
        return self.xs if kind == "x" else self.ys

    def add(self, kind: str, at: float) -> None:
        lines = self._lines(kind)
        if all(abs(v - at) >= LEAST for v in lines):
            lines.append(at)
            lines.sort()
            self.chosen = (kind, lines.index(at))
            self._announce()

    def add_in_gap(self, kind: str) -> None:
        """A line in the middle of the widest column or highest row; then it can be moved."""
        lines = self._lines(kind)
        width, i = max((b - a, i) for i, (a, b) in enumerate(itertools.pairwise(lines)))
        self.add(kind, round(lines[i] + width / 2, 2))
        self.setFocus()

    def remove(self) -> None:
        if self.chosen and len(self._lines(self.chosen[0])) > 2:
            kind, i = self.chosen
            del self._lines(kind)[i]
            self.chosen = None
            self._announce()

    def move_to(self, value: float) -> None:
        kind, i = self.chosen
        lines = self._lines(kind)
        low = lines[i - 1] + LEAST if i else self.box[0 if kind == "x" else 1]
        high = lines[i + 1] - LEAST if i + 1 < len(lines) else self.box[2 if kind == "x" else 3]
        lines[i] = round(min(max(value, low), high), 2)
        self._announce()

    def mousePressEvent(self, event) -> None:
        self.setFocus()
        self.chosen = self.line_at(event.position())
        self._pull = self.chosen is not None
        self._announce()

    def mouseMoveEvent(self, event) -> None:
        if self._pull and self.chosen:
            x, y = self._to_page(event.position())
            self.move_to(x if self.chosen[0] == "x" else y)
            return
        hit = self.line_at(event.position())
        shapes = {"x": Qt.CursorShape.SizeHorCursor, "y": Qt.CursorShape.SizeVerCursor}
        self.setCursor(shapes[hit[0]] if hit else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, _event) -> None:
        self._pull = False

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.remove()
            return
        step = {
            Qt.Key.Key_Left: ("x", -1), Qt.Key.Key_Right: ("x", 1),
            Qt.Key.Key_Up: ("y", -1), Qt.Key.Key_Down: ("y", 1),
        }.get(key)  # fmt: skip
        if not step:
            super().keyPressEvent(event)
            return
        kind, by = step
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:  # another line
            at = self.chosen[1] + by if self.chosen and self.chosen[0] == kind else 0
            self.chosen = (kind, max(0, min(at, len(self._lines(kind)) - 1)))
            self._announce()
        elif self.chosen and self.chosen[0] == kind:
            self.move_to(self._lines(kind)[self.chosen[1]] + by)

    def paintEvent(self, _event) -> None:
        t, p = theme.tokens(), QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        p.fillRect(self.rect(), QColor(t.canvas))
        f = self.frame()
        p.fillRect(f, Qt.GlobalColor.white)
        if self._image:
            p.drawPixmap(f, self._image, QRectF(self._image.rect()))
        if not self.xs:
            return
        accent = QColor(theme.LIGHT.accent)
        x0, x1, y0, y1 = self.xs[0], self.xs[-1], self.ys[0], self.ys[-1]
        for kind, lines in (("x", self.xs), ("y", self.ys)):
            for i, v in enumerate(lines):
                here = self.chosen == (kind, i)
                p.setPen(QPen(accent, 3 if here else 1.5, Qt.PenStyle.SolidLine if here
                              else Qt.PenStyle.DashLine))  # fmt: skip
                a, b = ((v, y0), (v, y1)) if kind == "x" else ((x0, v), (x1, v))
                p.drawLine(self.to_view(*a), self.to_view(*b))


class TableDialog(QDialog):
    def __init__(self, parent: QWidget, view: DocumentView, page: int, box: list[float]):
        super().__init__(parent)
        self.setWindowTitle(tr("Tabelle übernehmen"))
        self.resize(1000, 640)
        self._view, self._words, self._failed_text = view, [], ""
        self.grid = GridView(box)
        self.grid.changed.connect(self._fill)
        self.table = QTableWidget()
        self.table.setAccessibleName(tr("Tabelle"))
        self.table.horizontalHeader().hide()
        self.table.verticalHeader().hide()

        more_x = QPushButton(icon("plus"), tr("Spalte"))
        more_y = QPushButton(icon("plus"), tr("Zeile"))
        self.less = QPushButton(icon("trash-2"), tr("Linie entfernen"))
        more_x.clicked.connect(lambda: self.grid.add_in_gap("x"))
        more_y.clicked.connect(lambda: self.grid.add_in_gap("y"))
        self.less.clicked.connect(self.grid.remove)
        tools = QHBoxLayout()
        for b in (more_x, more_y, self.less):
            tools.addWidget(b)
        tools.addStretch()
        hint = label(
            tr("Linien ziehen, bis das Raster stimmt. Texte rechts lassen sich korrigieren."),
            "secondary",
        )
        hint.setWordWrap(True)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.addWidget(self.grid, 1)
        left.addLayout(tools)
        right.addWidget(self.table, 1)
        body = QHBoxLayout()
        body.setSpacing(theme.SPACE_L)
        body.addLayout(left, 1)
        body.addLayout(right, 1)

        self.state = label("", "secondary")
        self.copy_button = QPushButton(icon("copy", "on_accent"), tr("Kopieren"))
        self.copy_button.setProperty("role", "primary")
        self.copy_button.clicked.connect(self.copy)
        self.save_button = QPushButton(tr("Als Excel speichern …"))
        self.save_button.clicked.connect(self._save)
        close = QPushButton(tr("Schliessen"))
        close.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.state, 1)
        for b in (self.copy_button, self.save_button, close):
            bottom.addWidget(b)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(*[theme.SPACE_L] * 4)
        whole.setSpacing(theme.SPACE_L)
        whole.addWidget(hint)
        whole.addLayout(body, 1)
        whole.addLayout(bottom)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self._sync()

        scale = DPI / 72
        args = {"session": view.session, "page": page}
        worker = view._worker
        worker.request(
            "table", {**args, "box": box}, self._found, self._wrong, priority=2, group=self
        )
        worker.request(
            "render", {**args, "scale": scale, "clip": [round(v * scale) for v in box]},
            lambda info, data: self.grid.set_image(
                QImage(data, info["w"], info["h"], info["stride"], QImage.Format.Format_RGB888)
            ),
            self._wrong, priority=2, group=self,
        )  # fmt: skip
        self.finished.connect(lambda _r: worker.cancel(self))

    def _found(self, found: dict, _payload) -> None:
        self._words = [tuple(w) for w in found["words"]]
        if not self._words:
            self.state.setText(
                tr("Hier ist kein Text. Bei einem Scan zuerst den Text erkennen lassen.")
            )
        self.grid.set_lines(found["xs"], found["ys"])

    def _wrong(self, _code: str, message: str) -> None:
        self.state.setText(message)

    def _fill(self) -> None:
        """A new grid: corrected texts are kept where the cells say the same as before."""
        rows = tables.cells(self._words, self.grid.xs, self.grid.ys)
        corrected = {}
        for r in range(self.table.rowCount()):
            for c in range(self.table.columnCount()):
                item = self.table.item(r, c)
                was = item.data(Qt.ItemDataRole.UserRole)
                if item.text() != was:
                    corrected[(r, c, was)] = item.text()
        if rows != self._read():
            self.table.setRowCount(len(rows))
            self.table.setColumnCount(len(rows[0]) if rows else 0)
            for r, row in enumerate(rows):
                for c, text in enumerate(row):
                    item = QTableWidgetItem(corrected.get((r, c, text), text))
                    item.setData(Qt.ItemDataRole.UserRole, text)
                    self.table.setItem(r, c, item)
            self.table.resizeColumnsToContents()
        self._sync()

    def _sync(self) -> None:
        chosen = self.grid.chosen
        self.less.setEnabled(bool(chosen and len(self.grid._lines(chosen[0])) > 2))
        for b in (self.copy_button, self.save_button):
            b.setEnabled(bool(self._words))

    def _read(self) -> list[list[str]]:
        return [
            [self.table.item(r, c).text() for c in range(self.table.columnCount())]
            for r in range(self.table.rowCount())
        ]

    def copy(self) -> None:
        mime = QMimeData()
        mime.setText(tables.tsv(self._read()))
        QGuiApplication.clipboard().setMimeData(mime)
        self.state.setText(tr("Kopiert. In Excel mit Ctrl+V einfügen."))

    def _save(self) -> None:
        kinds = (tr("Excel-Dateien (*.xlsx)"), tr("CSV-Dateien (*.csv)"))
        start = self._view.path.with_suffix(".xlsx")
        name, kind = QFileDialog.getSaveFileName(
            self, tr("Tabelle speichern"), str(start), ";;".join(kinds)
        )
        if not name:
            return
        path = Path(name)
        if path.suffix.lower() not in (".xlsx", ".csv"):
            path = path.with_name(path.name + (".csv" if kind == kinds[1] else ".xlsx"))
        try:
            if path.suffix.lower() == ".xlsx":
                excel.write(path, self._read())
            else:  # with this mark and semicolons Excel opens it correctly in Switzerland
                with path.open("w", encoding="utf-8-sig", newline="") as f:
                    csv.writer(f, delimiter=";").writerows(self._read())
        except OSError:
            self.state.setText(tr("Die Datei konnte nicht geschrieben werden."))
        else:
            self.state.setText(tr("Gespeichert: {0}").format(path.name))
