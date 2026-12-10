"""Small editors that appear right on the page: text boxes, existing text, comments."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPalette, QTextOption
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from pdfunleashed.domain.geometry import zoom_to_scale

from . import theme
from .components import IconButton
from .icons import icon

if TYPE_CHECKING:
    from .edit_layer import EditLayer

# Windows fonts with the same letter widths as the fonts that end up in the PDF.
_SCREEN_FONT = {"sans": "Arial", "serif": "Times New Roman", "mono": "Courier New"}


class _Editor(QFrame):
    done = Signal(bool)  # apply?

    def __init__(self, layer: EditLayer, page: int):
        super().__init__(layer.canvas.viewport())
        self.layer, self.page = layer, page
        self.key = layer.canvas.page_key(page)

    def can_finish(self) -> bool:
        return True

    def _finish_keys(self, event) -> bool:
        """Escape and Ctrl+Enter keep what was typed; Undo is the way back."""
        if event.type() != event.Type.KeyPress:
            return False
        ctrl = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if event.key() == Qt.Key.Key_Escape or (ctrl and enter):
            self.done.emit(True)
            return True
        return False


class BoxEditor(_Editor):
    """Types straight into a text object, in its size and colour."""

    def __init__(
        self,
        layer: EditLayer,
        page: int,
        area: Callable[[], QRectF],
        text: str,
        style: dict,
        apply: Callable[[str, dict], None],
        *,
        grow: bool,
    ):
        super().__init__(layer, page)
        self._area, self._apply, self._grow = area, apply, grow
        self.style = dict(style)
        self.setObjectName("boxEditor")
        self.field = QPlainTextEdit(text, self)
        self.field.setFrameShape(QFrame.Shape.NoFrame)
        self.field.setAccessibleName(self.tr("Text"))
        self.field.setPlaceholderText(self.tr("Text eingeben"))
        self.field.setTabChangesFocus(True)
        off = Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        self.field.setHorizontalScrollBarPolicy(off)
        self.field.setVerticalScrollBarPolicy(off)
        self.field.document().setDocumentMargin(0)
        palette = self.field.palette()
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(theme.LIGHT.text_secondary))
        self.field.setPalette(palette)
        self.field.installEventFilter(self)
        self.field.textChanged.connect(self.place)
        self.set_style()

    def set_style(self, **values) -> None:
        self.style.update({k: v for k, v in values.items() if k in self.style})
        option = QTextOption()
        option.setAlignment({
            "left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
            "right": Qt.AlignmentFlag.AlignRight,
        }[self.style["align"]])  # fmt: skip
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.field.document().setDefaultTextOption(option)
        self.place()

    _placing = False

    def place(self) -> None:
        # Laying out may report changed text again, which would never end.
        if not self._placing:
            self._placing = True
            try:
                self._lay_out()
            finally:
                self._placing = False

    def _lay_out(self) -> None:
        px = max(4, round(self.style["size"] * zoom_to_scale(self.layer.canvas.zoom)))
        # The application's style sheet wins over setFont, so the font goes in here too.
        sheet = (
            f"QPlainTextEdit {{ background: transparent; color: {self.style['color']};"
            f" font-family: '{_SCREEN_FONT[self.style['family']]}'; font-size: {px}px;"
            f" font-weight: {'700' if self.style['bold'] else '400'};"
            f" font-style: {'italic' if self.style['italic'] else 'normal'}; }}"
        )
        if self.field.styleSheet() != sheet:
            self.field.setStyleSheet(sheet)
        area, pad = self._area(), 4
        width = area.width()
        self.field.ensurePolished()
        metrics = self.field.fontMetrics()
        if self._grow:
            lines = self.field.toPlainText().split("\n")
            if lines == [""]:
                lines = [self.field.placeholderText()]
            longest = max(metrics.horizontalAdvance(t) for t in lines)
            width = min(longest + px, max(area.width(), 60.0))
        width = round(width) + 6
        flags = Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere
        text = self.field.toPlainText() + "​"  # so that a trailing empty line counts
        needed = metrics.boundingRect(0, 0, width - 4, 100_000, flags, text).height()
        height = max(round(area.height()), needed + 4)
        self.setGeometry(
            round(area.x()) - pad, round(area.y()) - pad, width + 2 * pad, height + 2 * pad
        )
        self.field.setGeometry(pad, pad, width, height)
        self.field.verticalScrollBar().setValue(0)

    def eventFilter(self, _source, event) -> bool:
        return self._finish_keys(event)

    def apply(self) -> None:
        self._apply(self.field.toPlainText(), self.style)

    def focus(self) -> None:
        self.field.setFocus()
        if self.field.toPlainText():
            self.field.selectAll()


class RunEditor(_Editor):
    """Replaces a piece of existing text. The page itself shows the result while typing."""

    def __init__(self, layer: EditLayer, page: int, run: dict):
        super().__init__(layer, page)
        self.run = run
        self.scan = run.get("scan")  # the line, if this is recognised text of a scan
        self.action = "text" if self.scan is None else "scan_text"
        self.state = "same"  # same | checking | ok | font | refused
        self._substitute = False
        self._finish = False  # apply as soon as the check has passed
        self.setObjectName("bubble")
        self.field = QLineEdit(run["text"])
        self.field.setAccessibleName(self.tr("Text ersetzen"))
        self.field.setMinimumHeight(30)
        self.field.installEventFilter(self)
        self._ok = IconButton(icon_=icon("check", "success"), label=self.tr("Übernehmen (Enter)"))
        cancel = IconButton(icon_=icon("x"), label=self.tr("Verwerfen (Esc)"))
        self._ok.clicked.connect(self._accept)
        cancel.clicked.connect(lambda: self.done.emit(False))
        self.status = QLabel(wordWrap=True)
        self.swap = QPushButton(self.tr("Mit ähnlicher Schrift einsetzen"))
        self.swap.clicked.connect(self._use_substitute)
        self.swap.hide()
        row = QHBoxLayout()
        row.setSpacing(theme.SPACE_XS)
        row.addWidget(self.field, 1)
        row.addWidget(self._ok)
        row.addWidget(cancel)
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_S] * 4)
        box.setSpacing(theme.SPACE_XS)
        box.addLayout(row)
        box.addWidget(self.status)
        box.addWidget(self.swap)
        self._timer = QTimer(self, singleShot=True, interval=300)
        self._timer.timeout.connect(self._check)
        self.field.textEdited.connect(self._typed)
        if self.scan is not None:
            row.insertWidget(1, self._build_look())
            self._show("same", self.tr("Text eines Scans: Schrift und Papier werden nachgebildet."))
            return
        self._show("same", self.tr("{0}, {1} pt. Die Seite zeigt das Ergebnis beim Tippen.")
                   .format(run["font"], f"{run['size']:g}"))  # fmt: skip

    def _build_look(self) -> QComboBox:
        self.look = QComboBox()
        self.look.setAccessibleName(self.tr("Schrift"))
        for text, look in (
            (self.tr("Schrift: automatisch"), (None, None)),
            (self.tr("Ohne Serifen"), ("sans", False)),
            (self.tr("Ohne Serifen, fett"), ("sans", True)),
            (self.tr("Mit Serifen"), ("serif", False)),
            (self.tr("Mit Serifen, fett"), ("serif", True)),
            (self.tr("Schreibmaschine"), ("mono", False)),
        ):
            self.look.addItem(text, look)
        self.look.currentIndexChanged.connect(self._typed)
        return self.look

    def _args(self) -> dict:
        if self.scan is not None:
            family, bold = self.look.currentData()
            return {"line": self.scan, "text": self.field.text(), "family": family, "bold": bold}
        return {
            "needle": self.run["text"], "replacement": self.field.text(),
            "x": self.run["origin"][0], "y": self.run["origin"][1],
            "substitute": self._substitute, "code": self.run["code"],
        }  # fmt: skip

    def _show(self, state: str, text: str) -> None:
        self.state = state
        self.status.setText(text)
        self.status.setProperty("role", "error" if state == "refused" else "secondary")
        self.status.style().polish(self.status)
        self.swap.setVisible(state == "font")
        self._ok.setEnabled(state != "refused")
        self.place()

    def _typed(self) -> None:
        self._finish = False
        if self.field.text() == self.run["text"]:
            self._timer.stop()
            self.layer.clear_preview()
            self._show("same", self.tr("Unverändert"))
        else:
            self._show("checking", self.tr("Wird geprüft …"))
            self._timer.start()

    def _use_substitute(self) -> None:
        self._substitute = True
        self.field.setFocus()
        self._check()

    def _check(self) -> None:
        self._timer.stop()
        self._show("checking", self.tr("Wird geprüft …"))
        self.layer.preview(self.page, self._args(), self._passed, self._failed)

    def _passed(self) -> None:
        if not self.field.text().strip():
            text = self.tr("Der Text wird gelöscht. Enter übernimmt.")
        elif self.scan is not None:
            text = self.tr("Nachgebildet, bitte prüfen. Enter übernimmt.")
        elif self._substitute:
            text = self.tr("Passt, mit ähnlicher Schrift. Enter übernimmt.")
        else:
            text = self.tr("Passt, in der Originalschrift. Enter übernimmt.")
        self._show("ok", text)
        if self._finish:
            self.done.emit(True)

    def _failed(self, code: str, message: str) -> None:
        self._finish = False
        self._show("font" if code == "font" and not self._substitute else "refused", message)

    def _accept(self) -> None:
        match self.state:
            case "same":
                self.done.emit(False)
            case "ok":
                self.done.emit(True)
            case "font":
                self._use_substitute()
            case "checking":
                self._finish = True
                if self._timer.isActive():
                    self._check()

    def can_finish(self) -> bool:
        return self.state in ("same", "ok")

    def apply(self) -> None:
        if self.state == "ok":
            self.layer.ask(self.page, self.action, self._args())

    def place(self) -> None:
        canvas = self.layer.canvas
        x0, y0, x1, y1 = canvas.page_matrix(self.page).apply_rect(tuple(self.run["rect"]))
        view = canvas.viewport().rect()
        extra = 0 if self.scan is None else self.look.sizeHint().width() + theme.SPACE_XS
        width = int(max(240, min(max(340, x1 - x0 + 110) + extra, view.width() - 16)))
        self.setFixedWidth(width)
        # Wrapped text has no reliable size hint: ask the layout for this width.
        self.layout().invalidate()
        height = max(self.minimumSizeHint().height(), self.layout().heightForWidth(width))
        x = max(8, min(round(x0) - 8, view.width() - width - 8))
        y = round(y1) + 10
        if y + height > view.height() - 8 and y0 - 10 - height > 0:
            y = round(y0) - 10 - height
        self.setGeometry(x, y, width, height)

    def eventFilter(self, _source, event) -> bool:
        if event.type() == event.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.done.emit(False)
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._accept()
                return True
        return False

    def focus(self) -> None:
        self.field.setFocus()
        self.field.end(False)


class NoteEditor(_Editor):
    """A comment, next to its marker."""

    def __init__(
        self,
        layer: EditLayer,
        page: int,
        area: Callable[[], QRectF],
        text: str,
        apply: Callable[[str], None],
    ):
        super().__init__(layer, page)
        self._area, self._apply = area, apply
        self.setObjectName("bubble")
        self.field = QPlainTextEdit(text)
        self.field.setPlaceholderText(self.tr("Kommentar schreiben"))
        self.field.setAccessibleName(self.tr("Kommentar"))
        self.field.installEventFilter(self)
        ok = QPushButton(self.tr("Fertig"))
        ok.setProperty("role", "primary")
        ok.clicked.connect(lambda: self.done.emit(True))
        self._row = QHBoxLayout()
        self._row.addStretch()
        self._row.addWidget(ok)
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_S] * 4)
        box.addWidget(self.field)
        box.addLayout(self._row)
        self.setFixedSize(280, 170)

    def offer_delete(self, remove: Callable[[], None]) -> None:
        button = IconButton(icon_=icon("trash-2"), label=self.tr("Anmerkung löschen"))
        button.clicked.connect(remove)
        self._row.insertWidget(0, button)

    def place(self) -> None:
        area, view = self._area(), self.layer.canvas.viewport().rect()
        at = QPoint(round(area.right()) + 10, round(area.top()))
        if at.x() + self.width() > view.width():
            at.setX(max(8, round(area.left()) - 10 - self.width()))
        at.setY(max(8, min(at.y(), view.height() - self.height() - 8)))
        self.move(at)

    def eventFilter(self, _source, event) -> bool:
        return self._finish_keys(event)

    def apply(self) -> None:
        self._apply(self.field.toPlainText())

    def focus(self) -> None:
        self.field.setFocus()
