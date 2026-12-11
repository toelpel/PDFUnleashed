"""Small dialogs. Each returns plain values or None when cancelled."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.domain import page_range

from . import theme
from .components import label
from .strokes import relative, simplify

MM = 72 / 25.4
PAPER_MM = {"A4": (210, 297), "A3": (297, 420), "A5": (148, 210), "Letter": (215.9, 279.4)}


def tr(text: str) -> str:
    return QCoreApplication.translate("Dialogs", text)


class _Form(QDialog):
    def __init__(self, parent: QWidget, title: str, ok: str, beside: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_L)
        self.form = QFormLayout()
        self.form.setVerticalSpacing(theme.SPACE_S)
        self.form.setHorizontalSpacing(theme.SPACE_L)
        if beside:
            body, column = QHBoxLayout(), QVBoxLayout()
            body.setSpacing(theme.SPACE_L)
            body.addWidget(beside, 1)
            column.addLayout(self.form)
            column.addStretch()
            body.addLayout(column)
            box.addLayout(body, 1)
        else:
            box.addLayout(self.form)
        self.error = label("", "error")
        self.error.setWordWrap(True)
        self.error.hide()
        box.addWidget(self.error)
        buttons = QDialogButtonBox()
        self.ok = buttons.addButton(ok, QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setDefault(True)
        buttons.addButton(tr("Abbrechen"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

    def row(self, text: str, widget: QWidget) -> QWidget:
        self.form.addRow(text, widget)
        if isinstance(widget, QAbstractSpinBox):
            widget.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        widget.setMinimumHeight(theme.CONTROL_HEIGHT)
        widget.setAccessibleName(text.rstrip(":"))
        return widget

    def showEvent(self, event) -> None:
        super().showEvent(event)
        for button in self.findChildren(QPushButton):  # Enter always means the main button
            button.setAutoDefault(button is self.ok)
        self.ok.setDefault(True)
        for i in range(self.form.rowCount()):
            item = self.form.itemAt(i, QFormLayout.ItemRole.FieldRole)
            if item and item.widget() and item.widget().focusPolicy() != Qt.FocusPolicy.NoFocus:
                item.widget().setFocus()
                return

    def show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()


class BlankPageDialog(_Form):
    """``values()`` gives width and height in points and the number of pages."""

    def __init__(self, parent: QWidget, size: tuple[float, float], *, new: bool = False):
        title = tr("Neues Dokument") if new else tr("Leere Seite einfügen")
        super().__init__(parent, title, tr("Weiter …") if new else tr("Einfügen"))
        self._like = size
        self.format = self.row(tr("Format:"), QComboBox())
        self.format.addItems([tr("Wie aktuelle Seite"), *PAPER_MM, tr("Eigenes Format")])
        self.orientation = self.row(tr("Ausrichtung:"), QComboBox())
        self.orientation.addItems([tr("Hochformat"), tr("Querformat")])
        self.width_mm = self.row(tr("Breite:"), self._mm(size[0]))
        self.height_mm = self.row(tr("Höhe:"), self._mm(size[1]))
        self.count = self.row(tr("Anzahl:"), QSpinBox(minimum=1, maximum=100))
        self.format.currentIndexChanged.connect(self._sync)
        if new:
            self.form.setRowVisible(self.count, False)
            self.format.setCurrentIndex(1)
            self.format.removeItem(0)
            self._first = 1
        self._sync()

    _first = 0  # 1 if there is no page to be like

    @staticmethod
    def _mm(points: float) -> QDoubleSpinBox:
        box = QDoubleSpinBox(minimum=10, maximum=5000, decimals=1, suffix=" mm")
        box.setValue(points / MM)
        return box

    def _sync(self) -> None:
        i = self.format.currentIndex() + self._first
        self.orientation.setEnabled(1 <= i <= len(PAPER_MM))
        for w in (self.width_mm, self.height_mm):
            w.setEnabled(i > len(PAPER_MM))

    def values(self) -> tuple[float, float, int]:
        i = self.format.currentIndex() + self._first
        if i == 0:
            w, h = self._like
        elif i <= len(PAPER_MM):
            w, h = (v * MM for v in PAPER_MM[self.format.currentText()])
            if self.orientation.currentIndex() == 1:
                w, h = h, w
        else:
            w, h = self.width_mm.value() * MM, self.height_mm.value() * MM
        return w, h, self.count.value()


class PageRangeDialog(_Form):
    """Which pages of another PDF to insert. ``pages`` is set once accepted."""

    def __init__(self, parent: QWidget, name: str, count: int):
        super().__init__(parent, tr("Seiten aus PDF einfügen"), tr("Einfügen"))
        self._count = count
        self.pages: list[int] = []
        self.form.addRow(label(name))
        self.range = self.row(tr("Seiten:"), QLineEdit(f"1-{count}" if count > 1 else "1"))
        self.range.setMinimumWidth(240)
        self.form.addRow("", label(tr("Beispiel: 1-3, 5, 8-"), "secondary"))
        self.range.selectAll()

    def accept(self) -> None:
        try:
            self.pages = page_range.parse(self.range.text(), self._count)
        except ValueError as exc:
            self.show_error(str(exc))
            self.range.setFocus()
            return
        super().accept()


class ImagePagesDialog(_Form):
    """``size()`` is the paper size in points, or None for pages as large as the image."""

    def __init__(self, parent: QWidget, count: int):
        super().__init__(parent, tr("Bilder als Seiten einfügen"), tr("Einfügen"))
        text = tr("Ein Bild") if count == 1 else tr("{0} Bilder, je eine Seite").format(count)
        self.form.addRow(label(text))
        self.paper = self.row(tr("Seitengrösse:"), QComboBox())
        self.paper.addItems(["A4", "Letter", tr("Grösse des Bildes")])

    def size(self) -> tuple[float, float] | None:
        mm = PAPER_MM.get(self.paper.currentText())
        return (mm[0] * MM, mm[1] * MM) if mm else None


def ask_password(parent: QWidget, name: str, message: str) -> str | None:
    text, ok = QInputDialog.getText(
        parent, tr("Passwort erforderlich"), f"{name}\n{message}", QLineEdit.EchoMode.Password
    )
    return text if ok else None


def _choose(parent: QWidget, title: str, text: str, detail: str, *choices: str) -> int:
    """Index of the chosen button; the last choice is also what Escape means."""
    box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=parent)
    box.setInformativeText(detail)
    roles = QMessageBox.ButtonRole
    buttons = [
        box.addButton(c, roles.RejectRole if i == len(choices) - 1 else roles.AcceptRole)
        for i, c in enumerate(choices)
    ]
    box.setDefaultButton(buttons[0])
    box.setEscapeButton(buttons[-1])
    box.exec()
    return buttons.index(box.clickedButton())


SAVE, DISCARD, CANCEL = range(3)


def ask_unsaved(parent: QWidget, name: str) -> int:
    return _choose(
        parent, tr("Änderungen speichern?"),
        tr("Möchten Sie die Änderungen an «{0}» speichern?").format(name),
        tr("Nicht gespeicherte Änderungen gehen sonst verloren."),
        tr("Speichern"), tr("Nicht speichern"), tr("Abbrechen"),
    )  # fmt: skip


RESTORE, DROP, LATER = range(3)


def ask_recovery(parent: QWidget, names: list[str]) -> int:
    return _choose(
        parent, tr("Wiederherstellung"),
        tr("PDF Unleashed wurde unerwartet beendet. Es gibt nicht gespeicherte Änderungen:"),
        "\n".join(names), tr("Wiederherstellen"), tr("Verwerfen"), tr("Später"),
    )  # fmt: skip


def confirm_signed(parent: QWidget) -> bool:
    return not _choose(
        parent, tr("Signiertes Dokument"),
        tr("Dieses PDF ist digital signiert. Durch die Änderung wird die Signatur ungültig."),
        tr("Das Original bleibt unverändert, bis Sie speichern."),
        tr("Trotzdem ändern"), tr("Abbrechen"),
    )  # fmt: skip


def confirm_box(parent: QWidget) -> bool:
    return not _choose(
        parent, tr("Text verschieben"),
        tr("Dieser Text lässt sich nicht in seiner eigenen Schrift verschieben. "
           "Als Textkasten in einer ähnlichen Schrift verschieben?"),
        tr("Das lässt sich rückgängig machen."), tr("Verschieben"), tr("Abbrechen"),
    )  # fmt: skip


def confirm_link(parent: QWidget, url: str) -> bool:
    return not _choose(
        parent, tr("Link öffnen?"),
        tr("Dieser Link führt zu einer Adresse ausserhalb des Dokuments:"),
        url, tr("Im Browser öffnen"), tr("Abbrechen"),
    )  # fmt: skip


def confirm_replace(parent: QWidget, names: list[str]) -> bool:
    shown = names[:8] + ["…"] * (len(names) > 8)
    return not _choose(
        parent, tr("Dateien ersetzen?"), tr("Diese Dateien gibt es dort schon:"),
        "\n".join(shown), tr("Ersetzen"), tr("Abbrechen"),
    )  # fmt: skip


def confirm_overwrite(parent: QWidget, name: str) -> bool:
    return not _choose(
        parent, tr("Datei wurde geändert"),
        tr("«{0}» wurde inzwischen von einem anderen Programm geändert.").format(name),
        tr("Speichern Sie Ihre Fassung am besten unter einem anderen Namen."),
        tr("Speichern unter …"), tr("Abbrechen"),
    )  # fmt: skip


class _InkPad(QFrame):
    """A sheet to sign on with mouse, pen or finger."""

    def __init__(self):
        super().__init__()
        self.setObjectName("inkPad")
        self.setFixedSize(460, 180)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAccessibleName(tr("Unterschriftenfeld"))
        self.strokes: list[list[QPointF]] = []

    def mousePressEvent(self, event) -> None:
        self.strokes.append([event.position()])
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if self.strokes:
            self.strokes[-1].append(event.position())
            self.update()

    def clear(self) -> None:
        self.strokes.clear()
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(theme.LIGHT.border), 1))
        p.drawLine(30, 140, self.width() - 30, 140)
        p.setPen(QPen(QColor("#10306e"), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))  # fmt: skip
        for stroke in self.strokes:
            path = QPainterPath(stroke[0])
            for q in stroke[1:] or [stroke[0] + QPointF(0.5, 0)]:
                path.lineTo(q)
            p.drawPath(path)


class SignatureDialog(_Form):
    def __init__(self, parent: QWidget):
        super().__init__(parent, tr("Unterschrift zeichnen"), tr("Übernehmen"))
        self.pad = _InkPad()
        hint = label(tr("Sie bleibt nur auf diesem Computer. Es ist ein Bild Ihrer Unterschrift, "
                        "keine digitale Signatur."), "secondary")  # fmt: skip
        hint.setWordWrap(True)
        again = QPushButton(tr("Nochmals"))
        again.clicked.connect(self.pad.clear)
        self.form.addRow(self.pad)
        self.form.addRow(hint)
        self.form.addRow(again)

    def accept(self) -> None:
        if sum(len(s) for s in self.pad.strokes) < 5:
            self.error.setText(tr("Bitte zuerst unterschreiben."))
            self.error.show()
            return
        super().accept()

    def value(self) -> list:
        """Strokes relative to their bounding box, and height / width of that box."""
        raw = [simplify([(p.x(), p.y()) for p in s], 0.4) for s in self.pad.strokes]
        box, points = relative(raw)
        return [points, (box[3] - box[1]) / (box[2] - box[0])]
