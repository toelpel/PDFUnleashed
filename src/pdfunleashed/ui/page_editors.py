"""Small editors that appear right on the page: text boxes, existing text, comments."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QPalette,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextOption,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.domain.geometry import zoom_to_scale

from . import theme
from .components import IconButton, on_top
from .icons import icon

if TYPE_CHECKING:
    from .edit_layer import EditLayer

# Windows fonts with the same letter widths as the fonts that end up in the PDF; the others are
# the bundled files themselves (see :func:`screen_font`).
_SCREEN_FONT = {"sans": "Arial", "serif": "Times New Roman", "mono": "Courier New"}


def screen_font(family: str) -> str:
    """The name under which Qt shows a family of new text."""
    if family not in _SCREEN_FONT:
        from PySide6.QtGui import QFontDatabase

        from pdfunleashed.infrastructure.pdf import fonts

        for code in fonts.codes(family):
            if path := fonts.font_file(code):
                n = QFontDatabase.addApplicationFontFromData(path.read_bytes())
                _SCREEN_FONT[family] = (QFontDatabase.applicationFontFamilies(n) or ["Arial"])[0]
    return _SCREEN_FONT.get(family, "Arial")


class _Editor(QFrame):
    done = Signal(bool)  # apply?

    def __init__(self, layer: EditLayer, page: int):
        super().__init__(layer.canvas.viewport())
        on_top(self)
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
            f" font-family: '{screen_font(self.style['family'])}'; font-size: {px}px;"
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


class _LiveEditor(_Editor):
    """A bubble for existing text. The page itself shows the result while typing."""

    action = ""

    def __init__(self, layer: EditLayer, page: int, rect: list[float]):
        super().__init__(layer, page)
        self.rect = rect  # what is being changed, in page space
        self.state = "same"  # same | checking | ok | font | refused
        self._substitute = False
        self._finish = False  # apply as soon as the check has passed
        self.setObjectName("bubble")
        self._ok = IconButton(icon_=icon("check", "success"), label=self._accept_label())
        self._cancel = IconButton(icon_=icon("x"), label=self.tr("Verwerfen (Esc)"))
        self._ok.clicked.connect(self._accept)
        self._cancel.clicked.connect(lambda: self.done.emit(False))
        self.status = QLabel(wordWrap=True)
        self.swap = QPushButton(self.tr("Fehlende Zeichen ergänzen"))
        self.swap.clicked.connect(self._use_substitute)
        self.swap.hide()
        self._timer = QTimer(self, singleShot=True, interval=300)
        self._timer.timeout.connect(self._check)

    def _accept_label(self) -> str:
        return self.tr("Übernehmen (Enter)")

    # For subclasses
    def _args(self) -> dict:
        raise NotImplementedError

    def _unchanged(self) -> bool:
        raise NotImplementedError

    def _success(self, made: dict) -> str:
        raise NotImplementedError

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
        if self._unchanged():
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

    def _passed(self, made: dict) -> None:
        self._show("ok", self._success(made))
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

    def _width(self, area: float) -> float:
        return max(340, area + 110)

    def _needed(self) -> int:
        """The width its row of buttons asks for."""
        for i in range(self._buttons.count()):
            if widget := self._buttons.itemAt(i).widget():
                widget.ensurePolished()  # the style sheet makes them wider
        self._buttons.invalidate()
        margins = self.layout().contentsMargins()
        frame = self.width() - self.contentsRect().width()  # the border of the bubble
        return self._buttons.sizeHint().width() + margins.left() + margins.right() + frame

    def place(self) -> None:
        canvas = self.layer.canvas
        x0, y0, x1, y1 = canvas.page_matrix(self.page).apply_rect(tuple(self.rect))
        view = canvas.viewport().rect()
        # Never narrower than its buttons need, or their words are cut off.
        wanted = max(self._width(x1 - x0), self._needed())
        width = int(max(240, min(wanted, view.width() - 16)))
        self.setFixedWidth(width)
        # Wrapped text has no reliable size hint: ask the layout for this width.
        self.layout().invalidate()
        height = max(self.minimumSizeHint().height(), self.layout().heightForWidth(width))
        x = max(8, min(round(x0) - 8, view.width() - width - 8))
        y = round(y1) + 10
        if y + height > view.height() - 8:
            if y0 - 10 - height > 0:
                y = round(y0) - 10 - height
            elif x1 + 10 + width < view.width() - 8:
                x, y = round(x1) + 10, max(8, round(y0))
            elif y0 < view.height():
                y = max(8, view.height() - height - 8)
        self.setGeometry(x, y, width, height)


class RunEditor(_LiveEditor):
    """Replaces a piece of one line."""

    def __init__(self, layer: EditLayer, page: int, run: dict):
        super().__init__(layer, page, run["rect"])
        self.run = run
        self.scan = run.get("scan")  # the line, if this is recognised text of a scan
        self.action = "text" if self.scan is None else "scan_text"
        self.field = QLineEdit(run["text"])
        self.field.setAccessibleName(self.tr("Text ersetzen"))
        self.field.setMinimumHeight(30)
        self.field.installEventFilter(self)
        self.whole = IconButton(
            icon_=icon("pilcrow"), label=self.tr("Ganzen Absatz bearbeiten (Doppelklick)")
        )
        self.whole.clicked.connect(self._open_whole)
        if self.scan is not None:
            self.whole.hide()
        row = self._buttons = QHBoxLayout()
        row.setSpacing(theme.SPACE_XS)
        for widget in (self.field, self.whole, self._ok, self._cancel):
            row.addWidget(widget, int(widget is self.field))
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_S] * 4)
        box.setSpacing(theme.SPACE_XS)
        box.addLayout(row)
        box.addWidget(self.status)
        box.addWidget(self.swap, 0, Qt.AlignmentFlag.AlignLeft)
        self.field.textEdited.connect(self._typed)
        if self.scan is not None:
            row.insertWidget(1, self._build_look())
            self._show("same", self.tr("Text eines Scans: Schrift und Papier werden nachgebildet."))
            return
        self._show("same", self.tr("{0}, {1} pt. Die Seite zeigt das Ergebnis beim Tippen.")
                   .format(run["font"], f"{run['size']:g}"))  # fmt: skip

    def _open_whole(self) -> None:
        # Nothing typed is thrown away: it is taken over into the paragraph.
        typed = None if self._unchanged() else (self.run["text"], self.field.text())
        self.layer.edit_paragraph(self.page, self.run, typed)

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
            "substitute": self._substitute, "code": self.run["code"], "font": self.run["font"],
        }  # fmt: skip

    def _unchanged(self) -> bool:
        return self.field.text() == self.run["text"]

    def _success(self, made: dict) -> str:
        if not self.field.text().strip():
            return self.tr("Der Text wird gelöscht. Enter übernimmt.")
        if self.scan is not None:
            return self.tr("Nachgebildet, bitte prüfen. Enter übernimmt.")
        if self._substitute:
            return self.tr("Passt, mit ergänzter Schrift. Enter übernimmt.")
        return self.tr("Passt, in der Originalschrift. Enter übernimmt.")

    def _failed(self, code: str, message: str) -> None:
        super()._failed(code, message)
        if self.state == "refused" and self.scan is None:
            self._show("refused", message + " " + self.tr("Mit ¶ bricht der ganze Absatz neu um."))

    def _width(self, area: float) -> float:
        extra = 0 if self.scan is None else self.look.sizeHint().width() + theme.SPACE_XS
        return super()._width(area) + extra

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


class ParagraphEditor(_LiveEditor):
    """Rewrites a whole block of text; its lines break anew."""

    action = "paragraph"
    STYLE = QTextFormat.Property.UserProperty
    COLOUR = QTextFormat.Property.UserProperty + 1

    def __init__(self, layer: EditLayer, page: int, block: dict, run: dict | None = None):
        super().__init__(layer, page, block["rect"])
        self.block, self.run = block, run
        self.field = QTextEdit()
        self.field.setObjectName("paragraph")
        self.field.setAcceptRichText(False)
        self.field.setAccessibleName(self.tr("Absatz bearbeiten"))
        self.field.setTabChangesFocus(True)
        self.field.installEventFilter(self)
        self._fill()
        self._start = self.runs()
        self.format = self._format_row()
        self.push = QCheckBox(self.tr("Text darunter nach unten schieben"))
        self.push.toggled.connect(self._pushed)
        self.push.hide()
        row = self._buttons = QHBoxLayout()
        row.setSpacing(theme.SPACE_XS)
        self.line = QPushButton(self.tr("Nur Zeile"))
        self.line.setToolTip(self.tr("Nur diese Zeile bearbeiten, der Rest bleibt, wie er ist."))
        self.line.clicked.connect(lambda: self.layer.edit_line(self.page, self.run))
        if run is None:  # showing it here already would make it a window of its own
            self.line.hide()
        self.free = QPushButton(self.tr("Frei umschreiben"))
        self.free.setToolTip(self.tr(
            "Macht daraus einen eigenen Textkasten: beliebig lang, danach verschiebbar und frei "
            "gestaltbar.\nDie Schrift wird durch eine ähnliche ersetzt, Hervorhebungen einzelner "
            "Wörter gehen verloren."
        ))  # fmt: skip
        self.free.clicked.connect(self._free)
        # With words instead of symbols: there is room, and it is clear what they do.
        self._ok = QPushButton(self.tr("Übernehmen"))
        self._ok.setToolTip(self._accept_label())
        self._ok.setProperty("role", "primary")
        self._ok.clicked.connect(self._accept)
        self._cancel = QPushButton(self.tr("Abbrechen"))
        self._cancel.setToolTip(self.tr("Verwerfen (Esc)"))
        self._cancel.clicked.connect(lambda: self.done.emit(False))
        for button in (self.line, self.free):
            row.addWidget(button)
        row.addStretch(1)
        row.addWidget(self._ok)
        row.addWidget(self._cancel)
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_S] * 4)
        box.setSpacing(theme.SPACE_XS)
        box.addWidget(self.format)
        box.addWidget(self.field)
        box.addWidget(self.status)
        box.addWidget(self.push)
        box.addWidget(self.swap, 0, Qt.AlignmentFlag.AlignLeft)
        box.addLayout(row)
        self.field.textChanged.connect(self._typed)
        self.field.cursorPositionChanged.connect(self._sync_format)
        self.field.selectionChanged.connect(self._sync_format)
        self._show("same", self._hint())
        self._sync_format()

    # ------------------------------------------------------------ formatting
    def _format_row(self) -> QWidget:
        """Size, bold, italic and colour: only what the fonts of the page allow."""
        from .style_bar import ColourButton, Points  # the style bar needs this module first

        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.SPACE_XS)
        self.size = Points(minimum=4, maximum=200, decimals=1, suffix=" pt")
        self.size.setValue(self.block.get("size") or 11)
        self.size.setAccessibleName(self.tr("Schriftgrösse des Absatzes"))
        self.size.setToolTip(self.tr("Schriftgrösse des ganzen Absatzes"))
        self.size.setKeyboardTracking(False)
        self.size.valueChanged.connect(lambda _v: self._typed())
        self.bold = self._format_button("bold", self.tr("Fett (Ctrl+B)"), True)
        self.italic = self._format_button("italic", self.tr("Kursiv (Ctrl+I)"), False)
        self.colour = ColourButton(self.tr("Farbe"))
        self.colour.setText("")
        self.colour.set_colour(self.block["styles"][self.block["runs"][0][0]]["color"])
        self.colour.setToolTip(self.tr("Farbe der Auswahl, ohne Auswahl des ganzen Absatzes"))
        self.colour.picked.connect(self._colour)
        for widget in (self.size, self.bold, self.italic, self.colour):
            row.addWidget(widget)
        row.addStretch(1)
        return bar

    def _format_button(self, name: str, text: str, bold: bool) -> IconButton:
        button = IconButton(icon_=icon(name), label=text)
        button.setCheckable(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the caret stays in the text
        button.clicked.connect(lambda: self._toggle(bold))
        return button

    def _style_at(self) -> int:
        cursor = self.field.textCursor()
        if cursor.hasSelection() and cursor.position() < cursor.anchor():
            cursor.setPosition(cursor.position() + 1)  # the format of the first selected letter
        return int(cursor.charFormat().property(self.STYLE) or 0)

    def _twin(self, n: int, bold: bool) -> int | None:
        """The style that differs from ``n`` only in being bold (or italic), if the page has it."""
        styles, here = self.block["styles"], self.block["styles"][n]
        want = {"bold": not here["bold"], "italic": here["italic"]}
        if not bold:
            want = {"bold": here["bold"], "italic": not here["italic"]}
        found = [
            m for m, s in enumerate(styles)
            if s["family"] == here["family"] and s.get("raised") == here.get("raised")
            and all(s[k] == v for k, v in want.items())
        ]  # fmt: skip
        return min(found, key=lambda m: styles[m].get("page", False), default=None)

    def _sync_format(self) -> None:
        n = self._style_at()
        style = self.block["styles"][min(n, len(self.block["styles"]) - 1)]
        for button, key, bold in ((self.bold, "bold", True), (self.italic, "italic", False)):
            button.setChecked(style[key])
            there = self._twin(n, bold) is not None
            button.setEnabled(there)
            what = self.tr("Fett") if bold else self.tr("Kursiv")
            button.setToolTip(
                f"{what} ({'Ctrl+B' if bold else 'Ctrl+I'})" if there
                else self.tr("{0}: Diese Schrift gibt es im PDF nicht so. Mit «Frei umschreiben» "
                             "lässt sich der Text frei gestalten.").format(what)
            )  # fmt: skip

    def _selected(self) -> QTextCursor:
        """The selection, or the word at the caret, as in a word processor."""
        cursor = self.field.textCursor()
        if not cursor.hasSelection():
            cursor.select(QTextCursor.SelectionType.WordUnderCursor)
        return cursor

    def _toggle(self, bold: bool) -> None:
        n = self._style_at()
        twin = self._twin(n, bold)
        cursor = self._selected()
        if twin is None or not cursor.hasSelection():
            self._sync_format()
            return
        look = QTextCharFormat()
        self._look(look, twin)
        cursor.mergeCharFormat(look)
        self.field.setFocus()
        self._sync_format()

    def _colour(self, colour: str | None) -> None:
        cursor = self.field.textCursor()
        if not cursor.hasSelection():
            cursor.select(QTextCursor.SelectionType.Document)
        look = QTextCharFormat()
        look.setProperty(self.COLOUR, colour or "")
        look.setForeground(_readable(QColor(colour or "#000000")))
        cursor.mergeCharFormat(look)
        self.field.setFocus()

    def _look(self, look: QTextCharFormat, n: int) -> None:
        """How style ``n`` is shown in the field."""
        style = self.block["styles"][n]
        usual = self.block["styles"][self.block["runs"][0][0]]["size"] or 11
        look.setProperty(self.STYLE, n)
        name = style["name"].split("-")[0].split(",")[0].removesuffix("PSMT")
        look.setFontFamilies([name.removesuffix("MT"), screen_font(style["family"])])
        size = usual if style.get("page") else style["size"]  # page fonts come in the block's size
        look.setFontPointSize(max(7.0, min(20.0, 10.5 * size / usual)))
        look.setFontItalic(style["italic"])
        look.setFontWeight(QFont.Weight.Bold if style["bold"] else QFont.Weight.Normal)

    def _hint(self) -> str:
        return self.tr("Die Seite zeigt das Ergebnis beim Tippen. Enter: neue Zeile. "
                       "Windows+Punkt: Emojis und Zeichen.")  # fmt: skip

    def _free(self) -> None:
        typed = None if self._unchanged() else self.text()
        self.layer.edit_section(self.page, self.rect, typed)

    def text(self) -> str:
        return "".join(t for _, t in self.runs())

    def put_caret(self, at: int) -> None:
        cursor = self.field.textCursor()
        cursor.setPosition(max(0, min(at, self.field.document().characterCount() - 1)))
        self.field.setTextCursor(cursor)
        self.field.ensureCursorVisible()

    def _accept_label(self) -> str:
        return self.tr("Übernehmen (Ctrl+Enter)")

    def _fill(self) -> None:
        cursor = self.field.textCursor()
        for n, text in self.block["runs"]:
            look = QTextCharFormat()
            self._look(look, n)
            look.setForeground(_readable(QColor(self.block["styles"][n]["color"])))
            cursor.insertText(text, look)
        self.field.document().clearUndoRedoStacks()
        self.field.moveCursor(QTextCursor.MoveOperation.Start)

    def runs(self) -> list[list]:
        """What is typed, as ``[style number, text]``, with a third item for a new colour."""
        parts: list[tuple[tuple[int, str], str]] = []  # (style, colour), text

        def add(look: tuple[int, str], text: str) -> None:
            if parts and parts[-1][0] == look:
                parts[-1] = (look, parts[-1][1] + text)
            else:
                parts.append((look, text))

        block = self.field.document().begin()
        while block.isValid():
            if parts or block.blockNumber():
                add(parts[-1][0] if parts else (0, ""), "\n")
            it = block.begin()
            while not it.atEnd():
                part = it.fragment()
                look = part.charFormat()
                add((int(look.property(self.STYLE) or 0), str(look.property(self.COLOUR) or "")),
                    part.text().replace("\u2028", "\n"))  # fmt: skip
                it += 1
            block = block.next()
        return [[n, text, colour] if colour else [n, text] for (n, colour), text in parts]

    def replace_first(self, old: str, new: str) -> None:
        cursor = self.field.document().find(old, 0, QTextDocument.FindFlag.FindCaseSensitively)
        if not cursor.isNull():
            cursor.insertText(new)
            self.field.setTextCursor(cursor)

    def _args(self) -> dict:
        x, y = self.block["at"]
        args = {"x": x, "y": y, "text": self.block["text"], "runs": self.runs(),
                "push": self.push.isChecked(), "substitute": self._substitute}  # fmt: skip
        if self._resized():
            args["size"] = self.size.value()
        return args

    def _resized(self) -> bool:
        return abs(self.size.value() - (self.block.get("size") or 11)) > 0.05

    def _unchanged(self) -> bool:
        return self.runs() == self._start and not self._resized()

    def _typed(self) -> None:
        super()._typed()
        if self.state == "same":
            self.push.hide()

    def _pushed(self) -> None:
        self.field.setFocus()
        self._typed()

    def _success(self, made: dict) -> str:
        parts = []
        if made.get("how") == "font":
            parts.append(self.tr("Passt, mit ergänzter Schrift."))
        else:
            parts.append(self.tr("Passt."))
        if made.get("pushed"):
            parts.append(self.tr("Der Text darunter rückt nach unten."))
        return " ".join([*parts, self.tr("Ctrl+Enter übernimmt.")])

    def _failed(self, code: str, message: str) -> None:
        if code == "no_room":
            self.push.show()
        super()._failed(code, message)

    def _width(self, area: float) -> float:
        return max(420, min(area + 24, 720))

    def place(self) -> None:
        # As tall as the text, within reason.
        doc = self.field.document()
        view = self.layer.canvas.viewport().height()
        doc.setTextWidth(max(200, self.width() - 40))
        tall = round(doc.size().height()) + 8
        self.field.setFixedHeight(max(36, min(tall, 360, round(view * 0.45))))
        super().place()

    def eventFilter(self, _source, event) -> bool:
        if event.type() != event.Type.KeyPress:
            return False
        ctrl = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        if event.key() == Qt.Key.Key_Escape:
            self.done.emit(False)
            return True
        if ctrl and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._accept()
            return True
        if ctrl and event.key() in (Qt.Key.Key_B, Qt.Key.Key_I) and self.format.isVisible():
            self._toggle(event.key() == Qt.Key.Key_B)
            return True
        return False

    def focus(self) -> None:
        self.field.setFocus()


class SectionEditor(ParagraphEditor):
    """Rewrites a part of the page without regard to its old lines and fonts."""

    action = "section"

    def __init__(self, layer: EditLayer, page: int, found: dict, run: dict | None = None):
        style = {**found["style"], "name": screen_font(found["style"]["family"])}
        super().__init__(
            layer, page, {**found, "runs": [[0, found["text"]]], "styles": [style]}, run
        )
        self.free.hide()
        self.format.hide()  # it becomes a text box: the style bar shapes that
        self.field.setAccessibleName(self.tr("Abschnitt umschreiben"))

    def _hint(self) -> str:
        return self.tr("Wird zu einem eigenen Textkasten in ähnlicher Schrift.")

    def _show(self, state: str, text: str) -> None:
        super()._show(state, text)
        same = state == "same"
        self._ok.setText(self.tr("In Textkasten umwandeln") if same else self.tr("Übernehmen"))

    def _accept(self) -> None:
        if self.state == "same":  # the box itself is wanted
            self.state = "ok"
            self.done.emit(True)
        else:
            super()._accept()

    def set_text(self, text: str) -> None:
        self.field.selectAll()
        self.field.textCursor().insertText(text)

    def _args(self) -> dict:
        return {"rect": list(self.rect), "old": self.block["text"], "text": self.text()}

    def apply(self) -> None:
        if self.state == "ok":
            self.layer.ask(self.page, self.action, self._args(), self.layer.select_made(self.page))

    def _success(self, made: dict) -> str:
        parts = []
        if not made.get("made"):
            parts.append(self.tr("Der Text wird gelöscht."))
        elif made.get("over"):
            parts.append(self.tr("Achtung: überdeckt anderen Text. Der Kasten lässt sich "
                                 "nachher verschieben."))  # fmt: skip
        else:
            parts.append(self.tr("Passt, in ähnlicher Schrift."))
        if made.get("marks"):
            parts.append(self.tr("Links und Linien bleiben, wo sie sind."))
        return " ".join([*parts, self.tr("Ctrl+Enter übernimmt.")])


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


def _readable(colour: QColor) -> QColor:
    """White text cannot be read on the white field."""
    return colour if colour.lightness() < 190 else QColor("#101828")
