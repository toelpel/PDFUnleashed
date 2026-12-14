"""Dialogs about many pages: crop, paper size, numbers and watermarks, export, split, merge."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import ClassVar

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.domain import page_range

from . import theme
from .components import IconButton, label
from .dialogs import MM, PAPER_MM, BlankPageDialog, _Form, tr
from .document_view import DocumentView
from .icons import icon
from .previews import CropView, PageView, PreviewPane
from .split_preview import SplitPreview
from .style_bar import ColourButton


class PageScope(QWidget):
    """Which pages: all, the chosen ones, even, odd, or a typed range."""

    changed = Signal()

    def __init__(self, count: int, chosen: list[int], *, start: str = "all"):
        super().__init__()
        self._count, self._chosen = count, chosen
        self.choice = QComboBox()
        self.choice.setAccessibleName(tr("Seiten"))
        one = len(chosen) == 1
        here = (
            tr("Aktuelle Seite ({0})").format(chosen[0] + 1)
            if one
            else tr("Ausgewählte Seiten ({0})").format(len(chosen))
        )
        for text, key in (
            (tr("Alle Seiten ({0})").format(count), "all"), (here, "chosen"),
            (tr("Ungerade Seiten"), "odd"), (tr("Gerade Seiten"), "even"),
            (tr("Bereich"), "range"),
        ):  # fmt: skip
            if (key == "chosen" and not chosen) or (key == "even" and count < 2):
                continue
            self.choice.addItem(text, key)
        self.range = QLineEdit()
        self.range.setPlaceholderText(tr("z. B. 1-3, 5, 8-"))
        self.range.setAccessibleName(tr("Seitenbereich"))
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(theme.SPACE_XS)
        for w in (self.choice, self.range):
            w.setMinimumHeight(theme.CONTROL_HEIGHT)
            box.addWidget(w)
        self.choice.currentIndexChanged.connect(self._sync)
        self.range.textChanged.connect(self.changed)
        self.choice.setCurrentIndex(max(0, self.choice.findData(start)))
        self._sync()

    def _sync(self) -> None:
        self.range.setVisible(self.choice.currentData() == "range")
        self.changed.emit()

    def pages(self) -> list[int]:
        """Raises ValueError with a message for the user."""
        match self.choice.currentData():
            case "all":
                return list(range(self._count))
            case "chosen":
                return list(self._chosen)
            case "odd":
                return list(range(0, self._count, 2))
            case "even":
                return list(range(1, self._count, 2))
        return list(dict.fromkeys(page_range.parse(self.range.text(), self._count)))


class _Scoped(_Form):
    """A form with a :class:`PageScope`; ``chosen`` holds its pages once accepted."""

    scope: PageScope
    chosen: list[int]

    def accept(self) -> None:
        try:
            self.chosen = self.scope.pages()
        except ValueError as exc:
            self.show_error(str(exc))
            return
        super().accept()


class _PagesForm(_Scoped):
    """A form with a page scope and a preview next to it."""

    def __init__(self, view: DocumentView, title: str, ok: str, preview: type[PageView] = PageView,
                 scope: str = "all"):  # fmt: skip
        pages, chosen = view.model.pages, view.target_pages()
        here = chosen[0] if chosen else view.canvas.current_page
        self.picture = preview(view._worker, view.session, pages, here)
        self.pane = PreviewPane(self.picture, list(range(len(pages))))
        super().__init__(view.window(), title, ok, self.pane)
        self.view = view
        self.scope = PageScope(len(pages), chosen or [here], start=scope)
        self.chosen: list[int] = []
        self.resize(820, 560)
        self.finished.connect(self.picture.release)

    def add_scope(self) -> None:
        self.form.addRow(tr("Seiten:"), self.scope)


class _CutView(PageView):
    box: list[float]

    def paint_over(self, painter: QPainter) -> None:
        r, (w, h) = self.page_rect(), self.page_size()
        x0, y0, x1, y1 = self.box
        sx, sy = r.width() / w, r.height() / h
        painter.setPen(QPen(QColor(theme.LIGHT.accent), 1.5, Qt.PenStyle.DashLine))
        painter.drawRect(QRectF(r.x() + x0 * sx, r.y() + y0 * sy, (x1 - x0) * sx, (y1 - y0) * sy))


class CutDialog(_Form):
    """Shows the page without the part; ``box`` is it as seen, ``rect`` in page space."""

    def __init__(self, view: DocumentView, page: int, box: list[float], rect: list[float]):
        self.picture = _CutView(view._worker, view.session, view.model.pages, page)
        self.picture.box = box
        super().__init__(view, tr("Bereich ausschneiden"), tr("Ausschneiden"), self.picture)
        self.resize(820, 620)
        for text in (
            tr("So sieht die Seite danach aus."),
            tr(
                "Der Bereich kommt als Bild und, falls vorhanden, als Text in die Zwischenablage. "
                "Text, Bilder und Linien darin werden von der Seite entfernt."
            ),
            tr("Für vertrauliche Inhalte gibt es «Schwärzen» im Register «Schützen»."),
        ):
            hint = label(text, "secondary")
            hint.setWordWrap(True)
            hint.setFixedWidth(260)
            self.form.addRow(hint)
        self.ok.setEnabled(False)  # until the picture is there
        self.picture.settled.connect(self.ok.setEnabled)
        self.picture.set_change("cut", {"rect": rect})
        self.finished.connect(self.picture.release)


class CropDialog(_PagesForm):
    """``margins`` in points; None means: show the pages completely again."""

    def __init__(self, view: DocumentView):
        super().__init__(view, tr("Seiten zuschneiden"), tr("Zuschneiden"), CropView, "chosen")
        self.margins: list[float] | None = None
        self.fields = [
            self.row(text, BlankPageDialog._mm(0))
            for text in (tr("Links:"), tr("Oben:"), tr("Rechts:"), tr("Unten:"))
        ]
        for field in self.fields:
            field.setMinimum(0)
            field.setValue(0)
            field.valueChanged.connect(self._typed)
        find = QPushButton(tr("Weisse Ränder erkennen"))
        find.clicked.connect(self._find)
        self.form.addRow("", find)
        self.add_scope()
        hint = label(tr("Weggeschnittenes wird nur ausgeblendet. Es bleibt in der Datei."),
                     "secondary")  # fmt: skip
        hint.setWordWrap(True)
        self.form.addRow(hint)
        reset = QPushButton(tr("Zuschnitt aufheben"))
        reset.clicked.connect(self._reset)
        self.form.addRow("", reset)
        self.picture.margins_changed.connect(self._pulled)

    def _typed(self) -> None:
        self.picture.set_margins([f.value() * MM for f in self.fields])

    def _pulled(self) -> None:
        for field, value in zip(self.fields, self.picture.margins, strict=True):
            field.blockSignals(True)
            field.setValue(value / MM)
            field.blockSignals(False)

    def _find(self) -> None:
        def found(result: dict, _payload) -> None:
            self.picture.set_margins(result["margins"])
            self._pulled()

        self.view._worker.request(
            "margins", {"session": self.view.session, "page": self.picture.page},
            found, lambda _c, message: self.show_error(message), priority=2,
            group=self.picture._group,
        )  # fmt: skip

    def _reset(self) -> None:
        self.margins = None
        super().accept()

    def accept(self) -> None:
        self.margins = list(self.picture.margins)
        if not any(v > 0.1 for v in self.margins):
            self.show_error(tr("Bitte zuerst den Rahmen verkleinern."))
            return
        super().accept()


class PageSizeDialog(_Scoped):
    def __init__(self, view: DocumentView):
        super().__init__(view.window(), tr("Seitengrösse ändern"), tr("Ändern"))
        pages, chosen = view.model.pages, view.target_pages()
        here = pages[chosen[0] if chosen else view.canvas.current_page]
        self.paper = self.row(tr("Format:"), QComboBox())
        self.paper.addItems([*PAPER_MM, tr("Eigenes Format")])
        self.w = self.row(tr("Breite:"), BlankPageDialog._mm(here["w"]))
        self.h = self.row(tr("Höhe:"), BlankPageDialog._mm(here["h"]))
        self.scale = QCheckBox(tr("Inhalt an die neue Grösse anpassen"), checked=True)
        self.form.addRow("", self.scale)
        self.scope = PageScope(len(pages), chosen or [view.canvas.current_page])
        self.form.addRow(tr("Seiten:"), self.scope)
        self.chosen: list[int] = []
        self.paper.currentIndexChanged.connect(self._sync)
        self._sync()

    def _sync(self) -> None:
        own = self.paper.currentText() not in PAPER_MM
        self.w.setEnabled(own)
        self.h.setEnabled(own)

    def value(self) -> dict:
        if mm := PAPER_MM.get(self.paper.currentText()):
            return {"size": [v * MM for v in mm], "turn": True, "scale": self.scale.isChecked()}
        size = [self.w.value() * MM, self.h.value() * MM]
        return {"size": size, "turn": False, "scale": self.scale.isChecked()}


# ------------------------------------------------------------------ repeating text
PLACES = (("bc", "Unten Mitte"), ("br", "Unten rechts"), ("bl", "Unten links"),
          ("tc", "Oben Mitte"), ("tr", "Oben rechts"), ("tl", "Oben links"))  # fmt: skip
NUMBERS = ("{seite}", "Seite {seite}", "Seite {seite} von {seiten}", "{seite} / {seiten}",
           "– {seite} –")  # fmt: skip


def bates_item(prefix: str, suffix: str, digits: int, place: str, look: dict) -> dict:
    """A Bates number: the braces of the person's own text are kept as they are."""

    def plain(text: str) -> str:
        return " ".join(text.split()).replace("{", "(").replace("}", ")")

    return {"place": place, "text": plain(prefix) + "{bates}" + plain(suffix), "digits": digits,
            **look}  # fmt: skip


class RepeatDialog(_PagesForm):
    """Page numbers, header and footer, or a watermark, with a live preview.

    ``items`` is what to put on the pages; empty to take it away everywhere.
    """

    TITLES: ClassVar = {"number": "Seitenzahlen", "header": "Kopf- und Fusszeile",
              "watermark": "Wasserzeichen", "bates": "Bates-Nummern"}  # fmt: skip

    def __init__(self, view: DocumentView, role: str):
        super().__init__(view, tr(self.TITLES[role]), tr("Einfügen"))
        self.role, self.items = role, []
        self.start = QSpinBox(minimum=1, maximum=99_999)
        {"number": self._number, "header": self._header, "watermark": self._watermark,
         "bates": self._bates}[role]()  # fmt: skip
        self.add_scope()
        self.scope.changed.connect(self._refresh)
        self.pane.page_changed.connect(lambda _p: self._refresh())
        remove = QPushButton(tr("Vorhandene entfernen"))
        remove.clicked.connect(self._remove)
        self.form.addRow("", remove)
        self._refresh()

    def _watch(self, *signals) -> None:
        for signal in signals:
            signal.connect(lambda *_: self._refresh())

    def _points(self, value: int, low=4, high=72) -> QSpinBox:
        spin = QSpinBox(minimum=low, maximum=high, suffix=" pt")
        spin.setValue(value)
        return spin

    def _margin_row(self) -> None:
        self.size = self.row(tr("Schriftgrösse:"), self._points(10))
        self.margin = self.row(tr("Abstand zum Rand:"), BlankPageDialog._mm(12 * MM))
        self.margin.setMinimum(0)
        self.margin.setValue(12)
        self.colour = ColourButton(tr("Farbe"))
        self.colour.set_colour("#000000")
        self.form.addRow("", self.colour)
        self._watch(self.size.valueChanged, self.margin.valueChanged, self.colour.picked)

    def _number(self) -> None:
        self.format = self.row(tr("Darstellung:"), QComboBox())
        for text in NUMBERS:
            self.format.addItem(text.replace("{seite}", "1").replace("{seiten}", "9"), text)
        self.format.setCurrentIndex(2)
        self.place = self.row(tr("Position:"), QComboBox())
        for key, text in PLACES:
            self.place.addItem(tr(text), key)
        self.row(tr("Beginnen mit:"), self.start)
        self._margin_row()
        self._watch(self.format.currentIndexChanged, self.place.currentIndexChanged,
                    self.start.valueChanged)  # fmt: skip

    def _bates(self) -> None:
        self.prefix = self.row(tr("Vorsatz:"), QLineEdit())
        self.prefix.setPlaceholderText(tr("z. B. MUSTER-"))
        self.prefix.setMaxLength(40)
        self.row(tr("Beginnen mit:"), self.start)
        self.digits = self.row(tr("Stellen:"), QSpinBox(minimum=1, maximum=12))
        self.digits.setValue(6)
        self.suffix = self.row(tr("Nachsatz:"), QLineEdit())
        self.suffix.setMaxLength(40)
        self.place = self.row(tr("Position:"), QComboBox())
        for key, text in PLACES:
            self.place.addItem(tr(text), key)
        self.place.setCurrentIndex(1)  # bottom right, where Bates numbers usually are
        self.form.addRow("", label(tr("Für mehrere Dateien mit durchgehender Nummer: Extras › "
                                      "Mehrere Dateien."), "secondary"))  # fmt: skip
        self._margin_row()
        self._watch(self.prefix.textChanged, self.suffix.textChanged, self.digits.valueChanged,
                    self.place.currentIndexChanged, self.start.valueChanged)  # fmt: skip

    def _header(self) -> None:
        self.texts: dict[str, QLineEdit] = {}
        for title, prefix in ((tr("Kopfzeile:"), "t"), (tr("Fusszeile:"), "b")):
            for side, hint in (("l", tr("Links")), ("c", tr("Mitte")), ("r", tr("Rechts"))):
                field = QLineEdit()
                field.setPlaceholderText(hint)
                self.row(title if side == "l" else "", field)
                field.setAccessibleName(f"{title} {hint}")
                self.texts[prefix + side] = field
                self._watch(field.textChanged)
        hint = label(tr("Platzhalter: {seite} {seiten} {datum} {datei}"), "secondary")
        self.form.addRow("", hint)
        self._margin_row()

    def _watermark(self) -> None:
        self.text = self.row(tr("Text:"), QComboBox())
        self.text.setEditable(True)
        self.text.addItems([tr("ENTWURF"), tr("VERTRAULICH"), tr("KOPIE"), tr("MUSTER")])
        self.slant = self.row(tr("Ausrichtung:"), QComboBox())
        self.slant.addItem(tr("Schräg"), "diagonal")
        self.slant.addItem(tr("Waagrecht"), "middle")
        self.opacity = self.row(tr("Deckkraft:"), QSpinBox(minimum=5, maximum=100, suffix=" %"))
        self.opacity.setValue(20)
        self.colour = ColourButton(tr("Farbe"))
        self.colour.set_colour("#b42318")
        self.form.addRow("", self.colour)
        self._watch(self.text.currentTextChanged, self.slant.currentIndexChanged,
                    self.opacity.valueChanged, self.colour.picked)  # fmt: skip

    def _collect(self) -> list[dict]:
        colour = self.colour._colour or "#000000"
        if self.role == "watermark":
            return [{"place": self.slant.currentData(), "text": self.text.currentText(),
                     "opacity": self.opacity.value() / 100, "color": colour, "bold": True,
                     "family": "sans"}]  # fmt: skip
        look = {"size": self.size.value(), "margin": self.margin.value() * MM, "color": colour,
                "family": "sans"}  # fmt: skip
        if self.role == "number":
            return [{"place": self.place.currentData(), "text": self.format.currentData(), **look}]
        if self.role == "bates":
            return [bates_item(self.prefix.text(), self.suffix.text(), self.digits.value(),
                               self.place.currentData(), look)]  # fmt: skip
        return [
            {"place": place, "text": field.text(), **look}
            for place, field in self.texts.items()
            if field.text().strip()
        ]

    def _refresh(self) -> None:
        try:
            pages = self.scope.pages()
        except ValueError:
            return
        items, page = self._collect(), self.picture.page
        if not items or page not in pages:
            self.picture.set_change(None)
            return
        number, start = pages.index(page), self.start.value()
        digits = max((int(i.get("digits", 0)) for i in items), default=0)
        values = {
            "seite": str(start + number), "seiten": str(start + len(pages) - 1),
            "bates": str(start + number).zfill(digits),
            "datum": time.strftime("%d.%m.%Y"), "datei": self.view.path.stem,
        }  # fmt: skip
        self.picture.set_change("repeated", {"role": self.role, "items": items, "values": values})

    def _remove(self) -> None:
        self.items = []
        self.chosen = list(range(len(self.view.model.pages)))
        self.done(self.DialogCode.Accepted)

    def accept(self) -> None:
        self.items = self._collect()
        if not any(i["text"].strip() for i in self.items):
            self.show_error(tr("Bitte zuerst einen Text eingeben."))
            return
        super().accept()


# ------------------------------------------------------------------ new files
class ExportDialog(_Scoped):
    """``kind`` is pdf, png, jpg, txt or docx."""

    def __init__(self, view: DocumentView):
        super().__init__(view.window(), tr("Exportieren"), tr("Weiter …"))
        pages, chosen = view.model.pages, view.target_pages()
        self.format = self.row(tr("Als:"), QComboBox())
        for text, key in (
            (tr("PDF mit diesen Seiten"), "pdf"), (tr("Bilder (PNG)"), "png"),
            (tr("Bilder (JPEG)"), "jpg"), (tr("Text (TXT)"), "txt"), (tr("Word-Dokument (DOCX)"), "docx"),
        ):  # fmt: skip
            self.format.addItem(text, key)
        self.hint = label(
            tr("Text, Tabellen und Bilder bleiben erhalten, das Aussehen nur ungefähr."),
            "secondary",
        )
        self.hint.setWordWrap(True)
        self.form.addRow("", self.hint)
        self.dpi = self.row(tr("Auflösung:"), QComboBox())
        for text, value in (
            (tr("Bildschirm (96 dpi)"), 96), (tr("Gut (150 dpi)"), 150),
            (tr("Druck (300 dpi)"), 300), (tr("Sehr fein (600 dpi)"), 600),
        ):  # fmt: skip
            self.dpi.addItem(text, value)
        self.dpi.setCurrentIndex(1)
        here = chosen or [view.canvas.current_page]
        self.scope = PageScope(len(pages), here, start="chosen" if len(here) > 1 else "all")
        self.form.addRow(tr("Seiten:"), self.scope)
        self.chosen: list[int] = []
        self.format.currentIndexChanged.connect(self._sync)
        self._sync()

    @property
    def kind(self) -> str:
        return self.format.currentData()

    def _sync(self) -> None:
        self.form.setRowVisible(self.hint, self.kind == "docx")
        self.form.setRowVisible(self.dpi, self.kind in ("png", "jpg"))


_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f\u200e\u200f\u202a-\u202e\u2066-\u2069]')
_RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.IGNORECASE)


def safe_name(text: str) -> str:
    """Usable as a Windows file name."""
    name = _FORBIDDEN.sub(" ", text)
    name = " ".join(name.split())[:80].rstrip(". ")
    return f"_{name}" if _RESERVED.fullmatch(name) else name or tr("Teil")


def split_parts(
    stem: str,
    count: int,
    mode: str,
    every: int = 1,
    ranges: str = "",
    outline=(),
    blank=(),
) -> list[tuple[str, list[int]]]:
    """File names (without suffix) and their pages. Raises ValueError for the user."""
    if mode == "every":
        groups = [list(range(a, min(a + every, count))) for a in range(0, count, every)]
        names = [f"{stem} {g[0] + 1}" + (f"-{g[-1] + 1}" if len(g) > 1 else "") for g in groups]
    elif mode == "ranges":
        groups = [page_range.parse(part, count) for part in ranges.split(";") if part.strip()]
        if not groups:
            raise ValueError(tr("Bitte mindestens einen Bereich angeben."))
        names = [f"{stem} {tr('Teil')} {i + 1}" for i in range(len(groups))]
    elif mode == "blank":
        groups, run = [], []
        for n in range(count):
            if n not in blank:
                run.append(n)
            if run and (n in blank or n == count - 1):
                groups.append(run)
                run = []
        if len(groups) < 2:
            raise ValueError(tr("Keine leeren Seiten zwischen anderen gefunden."))
        names = [f"{stem} {tr('Teil')} {i + 1}" for i in range(len(groups))]
    else:
        starts: dict[int, str] = {}
        for e in outline:
            if e["level"] == 1 and e["page"] >= 0:
                starts.setdefault(e["page"], e["title"])
        firsts = sorted(starts)
        if not firsts:
            raise ValueError(tr("Dieses Dokument hat keine Lesezeichen."))
        if firsts[0] > 0:
            starts[0] = stem
            firsts.insert(0, 0)
        ends = [*firsts[1:], count]
        groups = [list(range(a, b)) for a, b in zip(firsts, ends, strict=True)]
        names = [f"{i + 1:02} {starts[a]}" for i, a in enumerate(firsts)]
    out: list[tuple[str, list[int]]] = []
    used: set[str] = set()
    for name, group in zip(names, groups, strict=True):
        base = name = safe_name(name)
        n = 2
        while name.casefold() in used:
            name, n = f"{base} ({n})", n + 1
        used.add(name.casefold())
        out.append((name, group))
    return out


class SplitDialog(_Form):
    """``parts``: file names and pages."""

    def __init__(self, view: DocumentView, outline: list[dict]):
        super().__init__(view.window(), tr("Dokument aufteilen"), tr("Ordner wählen …"))
        self._stem, self._count, self._outline = view.path.stem, len(view.model.pages), outline
        self.parts: list[tuple[str, list[int]]] = []
        self.mode = self.row(tr("Aufteilen:"), QComboBox())
        self.mode.addItem(tr("Nach Anzahl Seiten"), "every")
        self.mode.addItem(tr("In Bereiche"), "ranges")
        if any(e["level"] == 1 and e["page"] >= 0 for e in outline):
            self.mode.addItem(tr("Bei jedem Lesezeichen"), "outline")
        self.mode.addItem(tr("Bei leeren Seiten"), "blank")
        self._worker, self._session = view._worker, view.session
        self._blank: list[int] = []
        self._looked = 0  # pages checked for being blank
        self.every = self.row(tr("Seiten je Datei:"), QSpinBox(minimum=1, maximum=9999))
        self.ranges = self.row(tr("Bereiche:"), QLineEdit())
        self.ranges.setPlaceholderText(tr("z. B. 1-3; 4-6; 7-"))
        self.hint = label(
            tr("Pro Datei einen Bereich, getrennt durch Strichpunkt. Beispiel: 1-3; 4-6; 7-"),
            "secondary",
        )
        self.form.addRow("", self.hint)
        self.summary = label("")
        self.form.addRow(self.summary)
        self.preview = SplitPreview(view._worker, view.session, view.model.pages)
        box = self.layout()
        box.insertWidget(1, self.preview, 1)
        half = max(1, self._count // 2)
        if self._count > 1:
            self.ranges.setText(f"1-{half}; {half + 1}-{self._count}")
        self.resize(720, 620)
        self.mode.currentIndexChanged.connect(self._sync)
        self.every.valueChanged.connect(self._sync)
        self.ranges.textChanged.connect(self._sync)
        self.finished.connect(lambda _r: (self._worker.cancel(self), self.preview.release()))
        self._sync()

    def _look(self) -> None:
        """One page after the other, so that the window stays quick."""

        def seen(found: dict, _payload) -> None:
            if found["blank"]:
                self._blank.append(self._looked)
            self._looked += 1
            if self.mode.currentData() == "blank":
                self._sync()

        self._worker.request(
            "scan_check", {"session": self._session, "page": self._looked}, seen,
            lambda _c, message: self.show_error(message), group=self,
        )  # fmt: skip

    def _sync(self) -> None:
        mode = self.mode.currentData()
        if mode == "blank" and self._looked < self._count:
            self.parts = []
            self.ok.setEnabled(False)
            self.error.hide()
            for widget in (self.every, self.ranges, self.hint):
                self.form.setRowVisible(widget, False)
            self.preview.show_parts([], [])
            self.summary.setText(
                tr("Leere Seiten werden gesucht … {0} von {1}").format(
                    self._looked + 1, self._count
                )
            )
            self._worker.cancel(self)
            self._look()
            return
        self.form.setRowVisible(self.every, mode == "every")
        self.form.setRowVisible(self.ranges, mode == "ranges")
        self.form.setRowVisible(self.hint, mode == "ranges")
        self.error.hide()
        try:
            self.parts = split_parts(self._stem, self._count, mode, self.every.value(),
                                     self.ranges.text(), self._outline, self._blank)  # fmt: skip
        except ValueError as exc:
            self.parts = []
            if mode != "ranges" or self.ranges.text():
                self.show_error(str(exc))
        used = {n for _, pages in self.parts for n in pages}
        self.preview.show_parts(self.parts, [n for n in range(self._count) if n not in used])
        count = len(self.parts)
        made = tr("Es entsteht 1 neue Datei.") if count == 1 else (
            tr("Es entstehen {0} neue Dateien.").format(count)
        )  # fmt: skip
        self.summary.setText(
            made + " " + tr("Das Original bleibt unverändert.") if self.parts else ""
        )
        self.ok.setEnabled(bool(self.parts))


class MergeDialog(_Form):
    """``paths()`` in the chosen order."""

    def __init__(self, parent: QWidget, paths: list[Path]):
        super().__init__(parent, tr("PDFs zusammenführen"), tr("Speichern unter …"))
        hint = label(tr("Reihenfolge durch Ziehen ändern. Aus allen Dateien entsteht eine neue."),
                     "secondary")  # fmt: skip
        self.form.addRow(hint)
        self.list = QListWidget()
        self.list.setObjectName("recent")
        self.list.setAccessibleName(tr("Dateien"))
        self.list.setMinimumSize(460, 240)
        self.list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.form.addRow(self.list)
        add = QPushButton(icon("plus"), tr("Hinzufügen …"))
        add.clicked.connect(self._add)
        up = IconButton(icon_=icon("chevron-up"), label=tr("Nach oben"))
        down = IconButton(icon_=icon("chevron-down"), label=tr("Nach unten"))
        remove = IconButton(icon_=icon("trash-2"), label=tr("Aus der Liste entfernen"))
        up.clicked.connect(lambda: self._move(-1))
        down.clicked.connect(lambda: self._move(1))
        remove.clicked.connect(self._remove)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addStretch()
        for w in (up, down, remove):
            row.addWidget(w)
        self.form.addRow(row)
        self.list.model().rowsInserted.connect(self._sync)
        self.list.model().rowsRemoved.connect(self._sync)
        for path in paths:
            self.add(path)
        self._sync()

    def add(self, path: Path) -> None:
        item = QListWidgetItem(icon("file-text", "accent"), path.name)
        item.setToolTip(str(path))
        item.setData(Qt.ItemDataRole.UserRole, str(path))
        self.list.addItem(item)

    def _add(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(
            self, tr("PDFs hinzufügen"), "", tr("PDF-Dateien (*.pdf)")
        )
        for name in names:
            self.add(Path(name))

    def _move(self, by: int) -> None:
        at = self.list.currentRow()
        if 0 <= at + by < self.list.count() and at >= 0:
            item = self.list.takeItem(at)
            self.list.insertItem(at + by, item)
            self.list.setCurrentRow(at + by)

    def _remove(self) -> None:
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))

    def _sync(self, *_args) -> None:
        self.ok.setEnabled(self.list.count() > 1)

    def paths(self) -> list[Path]:
        items = (self.list.item(i) for i in range(self.list.count()))
        return [Path(i.data(Qt.ItemDataRole.UserRole)) for i in items]
