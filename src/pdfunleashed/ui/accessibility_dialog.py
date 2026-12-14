"""How well a PDF can be read aloud and navigated, with what can be put right at once."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QCoreApplication, Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.domain.language_tags import LANGUAGES
from pdfunleashed.domain.language_tags import valid as valid_language

from . import theme
from .components import label
from .icons import icon

THUMB_W, THUMB_H = 200, 130  # logical pixels


def tr(text: str) -> str:
    return QCoreApplication.translate("Accessibility", text)


def _count(n: int, one: str, many: str) -> str:
    return one if n == 1 else many.format(n)


def _language_names() -> dict[str, str]:
    return {
        "de-CH": tr("Deutsch (Schweiz)"), "de-DE": tr("Deutsch (Deutschland)"),
        "de-AT": tr("Deutsch (Österreich)"), "fr-CH": tr("Französisch (Schweiz)"),
        "fr-FR": tr("Französisch (Frankreich)"), "it-CH": tr("Italienisch (Schweiz)"),
        "it-IT": tr("Italienisch (Italien)"), "rm-CH": tr("Rätoromanisch"),
        "en-GB": tr("Englisch (Grossbritannien)"), "en-US": tr("Englisch (USA)"),
    }  # fmt: skip


def _pages(numbers: list[int]) -> str:
    shown = ", ".join(str(n + 1) for n in numbers[:8])
    return shown + (" …" if len(numbers) > 8 else "")


class AccessibilityDialog(QDialog):
    """One line per finding. :meth:`wanted` gives what «Verbessern» changes in the document.

    ``render(page, rect, size, done)`` draws part of a page, for the figures to be described.
    """

    def __init__(self, parent: QWidget, found: dict, actions: dict[str, Callable[[], None]],
                 render: Callable | None = None, editable: bool = True):  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle(tr("Barrierefreiheit prüfen"))
        self._found, self._actions, self._render = found, actions, render
        self._editable, self.wanted_action = editable, ""
        self.title: QLineEdit | None = None
        self.language: QComboBox | None = None
        self.tabs: QCheckBox | None = None
        self.marked: QCheckBox | None = None
        self.alt: dict[int, str] = {}
        self._described: QLabel | None = None
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_L)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(theme.SPACE_M)
        self.grid.setVerticalSpacing(theme.SPACE_M)
        self.grid.setColumnStretch(1, 1)
        self._rows, self.passed = 0, []
        self._fill(found)
        self.summary = _wrapped(
            tr("Das erschwert das Vorlesen und Navigieren mit Hilfsmitteln wie Screenreadern:")
            if self._rows else
            tr("Keine Hindernisse gefunden. Screenreader können dieses PDF gut vorlesen.")
        )  # fmt: skip
        box.addWidget(self.summary)
        box.addLayout(self.grid)
        if self.passed:
            box.addWidget(_wrapped(tr("In Ordnung: {0}").format(" · ".join(self.passed)),
                                   "secondary"))  # fmt: skip
        if not editable and self._fixable():
            box.addWidget(_wrapped(tr("Dieses PDF ist gegen Änderungen geschützt; es lässt sich "
                                      "nur prüfen."), "secondary"))  # fmt: skip
        box.addStretch(1)
        buttons = QDialogButtonBox()
        self.fix = buttons.addButton(tr("Verbessern"), QDialogButtonBox.ButtonRole.AcceptRole)
        close = buttons.addButton(tr("Schliessen"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.fix.setVisible(self._fixable() and editable)
        self.fix.setToolTip(tr("Ändert das Dokument; Rückgängig ist möglich."))
        (self.fix if self.fix.isVisibleTo(self) else close).setDefault(True)
        self._sync()
        self.setMinimumWidth(600)

    # ------------------------------------------------------------ result
    def wanted(self) -> dict:
        out: dict = {}
        if self.title and self.title.text().strip():
            out["title"] = self.title.text().strip()
        if self.language and (code := self._language_code()):
            out["language"] = code
        if self.alt:
            out["alt"] = {str(k): v for k, v in self.alt.items()}
        if self.tabs and self.tabs.isChecked():
            out["tabs"] = True
        if self.marked and self.marked.isChecked():
            out["marked"] = True
        return out

    def _language_code(self) -> str:
        assert self.language is not None
        text = self.language.currentText().strip()
        at = self.language.findText(text)
        code = self.language.itemData(at) if at >= 0 else text
        return code if valid_language(code) else ""

    def _fixable(self) -> bool:
        return any((self.title, self.language, self.tabs, self.marked, self._described))

    def _sync(self, *_args) -> None:
        self.fix.setEnabled(bool(self.wanted()))

    # ------------------------------------------------------------ the lines
    def _fill(self, found: dict) -> None:
        if not found["structure"]:
            self._row("triangle-alert", "error", tr("Keine Tags (Dokumentstruktur)"),
                      tr("Screenreader kennen weder Überschriften, Listen und Tabellen noch die "
                         "Lesereihenfolge. Tags entstehen zuverlässig nur im Programm, mit dem "
                         "das PDF erstellt wurde, z. B. in Word beim Speichern als PDF mit "
                         "«Dokumentstrukturtags für Barrierefreiheit»."))  # fmt: skip
        elif not found["tagged"]:
            self.marked = QCheckBox(tr("Beheben"))
            self.marked.setChecked(True)
            self._row("triangle-alert", "warning", tr("Nicht als getaggt gekennzeichnet"),
                      tr("Die Tags sind vorhanden, manche Programme beachten sie aber nur mit "
                         "dieser Kennzeichnung."), control=self.marked)  # fmt: skip
        else:
            self.passed.append(tr("Tags vorhanden"))
        if not found["title"] or not found["shows_title"]:
            self.title = QLineEdit(found["title"] or found["suggested_title"])
            self.title.setPlaceholderText(tr("Titel des Dokuments"))
            self.title.setAccessibleName(tr("Titel"))
            self.title.textChanged.connect(self._sync)
            heading = tr("Kein Titel") if not found["title"] else tr("Titel wird nicht angezeigt")
            self._row("info", "warning", heading,
                      tr("Vorgelesen und im Fenster gezeigt wird sonst der Dateiname."),
                      below=self.title)  # fmt: skip
        else:
            self.passed.append(tr("Titel"))
        if not found["language"]:
            self.language = QComboBox()
            self.language.setEditable(True)
            self.language.setAccessibleName(tr("Sprache"))
            for code, name in _language_names().items():
                self.language.addItem(f"{name} – {code}", code)
            suggested = found["suggested_language"]
            at = LANGUAGES.index(suggested) if suggested in LANGUAGES else -1
            self.language.setCurrentIndex(at)
            self.language.currentTextChanged.connect(self._sync)
            self._row("languages", "warning", tr("Keine Sprache angegeben"),
                      tr("Ohne Sprache liest ein Screenreader mit falscher Aussprache vor."),
                      below=self.language)  # fmt: skip
        else:
            self.passed.append(tr("Sprache: {0}").format(found["language"]))
        if pages := found["scanned"]:
            self._row("scan-search", "error",
                      _count(len(pages), tr("1 Seite ist nur ein Bild"),
                             tr("{0} Seiten sind nur Bilder")),
                      tr("Seite {0}. Ohne erkannten Text wird nichts vorgelesen.").format(
                          _pages(pages)),
                      button=(tr("Text erkennen"), "ocr_all"))  # fmt: skip
        if pages := found["unreadable"]:
            self._row("triangle-alert", "warning",
                      _count(len(pages), tr("1 Seite mit unlesbarem Text"),
                             tr("{0} Seiten mit unlesbarem Text")),
                      tr("Seite {0}. Die Schrift verrät nicht, welche Zeichen sie zeigt; "
                         "vorgelesen wird Unsinn.").format(_pages(pages)))  # fmt: skip
        figures = found["figures"]
        if missing := [f for f in figures if not f["alt"]]:
            self._described = _wrapped("", "secondary")
            self._row("image", "warning",
                      _count(len(missing), tr("1 Abbildung ohne Alternativtext"),
                             tr("{0} Abbildungen ohne Alternativtext")),
                      tr("Screenreader sagen nur «Abbildung»."),
                      button=(tr("Beschreiben …"), self._describe), below=self._described)  # fmt: skip
            self._show_described()
        elif figures:
            self.passed.append(_count(len(figures), tr("1 Abbildung beschrieben"),
                                      tr("{0} Abbildungen beschrieben")))  # fmt: skip
        if n := found["unnamed_fields"]:
            self._row("rectangle-ellipsis", "warning",
                      _count(n, tr("1 Formularfeld ohne Beschreibung"),
                             tr("{0} Formularfelder ohne Beschreibung")),
                      tr("Screenreader sagen nur «Eingabefeld». Doppelklick auf ein Feld zeigt "
                         "seine Beschreibung."), button=(tr("Felder bearbeiten"), "form_fields"))  # fmt: skip
        elif found["fields"]:
            self.passed.append(tr("Formularfelder beschrieben"))
        if pages := found["tabs"]:
            self.tabs = QCheckBox(tr("Beheben"))
            self.tabs.setChecked(True)
            self.tabs.toggled.connect(self._sync)
            self._row("keyboard", "text_secondary", tr("Tab-Reihenfolge folgt nicht der Struktur"),
                      tr("Seite {0}: Links und Felder werden mit der Tabulatortaste in anderer "
                         "Reihenfolge erreicht, als sie vorgelesen werden.").format(_pages(pages)),
                      control=self.tabs)  # fmt: skip
        if found["blocked"]:
            self._row("lock", "error", tr("Der Passwortschutz sperrt Hilfsmittel"),
                      tr("Screenreader dürfen den Text nicht lesen. Mit «Mit Passwort schützen» "
                         "neu gespeichert, ist er für Hilfsmittel immer frei."),
                      button=(tr("Passwort …"), "protect"))  # fmt: skip
        if self.marked:
            self.marked.toggled.connect(self._sync)

    def _row(self, sign: str, role: str, title: str, detail: str, *, button=None,
             control: QWidget | None = None, below: QWidget | None = None) -> None:  # fmt: skip
        picture = QLabel()
        dpr = self.devicePixelRatioF()
        pixmap = icon(sign, role).pixmap(round(20 * dpr), round(20 * dpr))
        pixmap.setDevicePixelRatio(dpr)
        picture.setPixmap(pixmap)
        text = QWidget()
        column = QVBoxLayout(text)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        column.addWidget(_wrapped(title))
        if detail:
            column.addWidget(_wrapped(detail, "secondary"))
        r = self._rows
        if below is not None:  # a row of its own, so that its height always counts
            self._rows += 1
            self.grid.addWidget(below, r + 1, 1, 1, 2 if isinstance(below, QLabel) else 1)
            below.setEnabled(self._editable)
        self.grid.addWidget(picture, r, 0, Qt.AlignmentFlag.AlignTop)
        self.grid.addWidget(text, r, 1)
        if button:
            name, action = button
            push = QPushButton(name)
            push.setAutoDefault(False)
            push.setAccessibleName(f"{title}: {name}")
            push.clicked.connect(action if callable(action) else lambda: self._leave(action))
            push.setEnabled(self._editable or not callable(action))
            self.grid.addWidget(push, r, 2, Qt.AlignmentFlag.AlignTop)
        elif control is not None:
            control.setAccessibleName(f"{title}: {tr('Beheben')}")
            control.setEnabled(self._editable)
            self.grid.addWidget(control, r, 2, Qt.AlignmentFlag.AlignTop)
        self._rows += 1

    def _leave(self, action: str) -> None:
        """Close and run a command of the window, such as text recognition."""
        self.wanted_action = action
        self.reject()
        if run := self._actions.get(action):
            QTimer.singleShot(0, run)  # after this dialog has gone

    # ------------------------------------------------------------ figures
    def _describe(self) -> None:
        missing = [f for f in self._found["figures"] if not f["alt"]]
        dialog = FiguresDialog(self, missing, self.alt, self._render)
        if dialog.exec():
            self.alt = dialog.texts()
            self._show_described()
            self._sync()

    def _show_described(self) -> None:
        if self._described is None:
            return
        n = sum(bool(v) for v in self.alt.values())
        self._described.setText(
            _count(n, tr("1 Beschreibung wird übernommen."),
                   tr("{0} Beschreibungen werden übernommen.")) if n else ""
        )  # fmt: skip
        self._described.setVisible(bool(n))


class FiguresDialog(QDialog):
    """Each figure as it is shown, with a field for what it shows."""

    def __init__(self, parent: QWidget, figures: list[dict], texts: dict[int, str],
                 render: Callable | None):  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle(tr("Abbildungen beschreiben"))
        self.fields: dict[int, QLineEdit] = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_M)
        box.addWidget(_wrapped(tr("Beschreiben Sie kurz, was jedes Bild zeigt und wozu es dient. "
                                  "Leer bleibt, was nicht beschrieben wird.")))  # fmt: skip
        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setHorizontalSpacing(theme.SPACE_M)
        grid.setVerticalSpacing(theme.SPACE_L)
        grid.setColumnStretch(1, 1)
        for r, figure in enumerate(figures):
            picture = QLabel(tr("Seite {0}").format(figure["page"] + 1)
                             if figure["page"] >= 0 else "")  # fmt: skip
            picture.setFixedSize(THUMB_W, THUMB_H)
            picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
            picture.setStyleSheet(f"border: 1px solid {theme.tokens().border_control};")
            column = QVBoxLayout()
            where = tr("Abbildung {0}, Seite {1}").format(r + 1, figure["page"] + 1)
            column.addWidget(label(where, "secondary"))
            field = QLineEdit(texts.get(figure["xref"], ""))
            field.setPlaceholderText(tr("Was zeigt das Bild?"))
            field.setAccessibleName(where)
            field.setMaxLength(1000)
            column.addWidget(field)
            column.addStretch(1)
            grid.addWidget(picture, r, 0)
            grid.addLayout(column, r, 1)
            self.fields[figure["xref"]] = field
            if render and figure["rect"] and figure["page"] >= 0:
                render(figure["page"], figure["rect"], (THUMB_W, THUMB_H),
                       lambda pixmap, p=picture: p.setPixmap(pixmap))  # fmt: skip
        scroll = QScrollArea()
        scroll.setWidget(inner)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        box.addWidget(scroll, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Übernehmen"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Abbrechen"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.resize(640, min(620, 140 + len(figures) * (THUMB_H + theme.SPACE_L)))
        if self.fields:
            next(iter(self.fields.values())).setFocus()

    def texts(self) -> dict[int, str]:
        return {k: " ".join(f.text().split()) for k, f in self.fields.items()
                if f.text().strip()}  # fmt: skip


def picture_of(info: dict, data: bytes, dpr: float) -> QPixmap:
    image = QImage(data, info["w"], info["h"], info["stride"], QImage.Format.Format_RGB888)
    pixmap = QPixmap.fromImage(image.copy())
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def _wrapped(text: str, role: str | None = None) -> QLabel:
    out = label(text, role)
    out.setWordWrap(True)
    return out
