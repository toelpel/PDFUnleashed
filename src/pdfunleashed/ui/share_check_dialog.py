"""Before passing a PDF on: what could go along by mistake, each with what can be done about it."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QCoreApplication, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .components import label
from .icons import icon


def tr(text: str) -> str:
    return QCoreApplication.translate("ShareCheck", text)


def _info_names() -> dict[str, str]:
    return {"author": tr("Autor"), "creator": tr("Erstellt mit"), "producer": tr("PDF erzeugt mit"),
            "title": tr("Titel"), "subject": tr("Thema"), "keywords": tr("Stichwörter")}  # fmt: skip


def _personal_names() -> dict[str, tuple[str, str]]:
    return {
        "email": (tr("1 E-Mail-Adresse"), tr("{0} E-Mail-Adressen")),
        "phone": (tr("1 Telefonnummer"), tr("{0} Telefonnummern")),
        "iban": (tr("1 Kontonummer (IBAN)"), tr("{0} Kontonummern (IBAN)")),
        "ahv": (tr("1 AHV-Nummer"), tr("{0} AHV-Nummern")),
        "card": (tr("1 Kartennummer"), tr("{0} Kartennummern")),
        # found by the local AI (ADR-0012), when its model is loaded
        "person": (tr("1 Name"), tr("{0} Namen")),
        "organisation": (tr("1 Firma"), tr("{0} Firmen")),
        "address": (tr("1 Adresse"), tr("{0} Adressen")),
        "birth": (tr("1 Geburtsdatum"), tr("{0} Geburtsdaten")),
    }


def _count(n: int, one: str, many: str) -> str:
    return one if n == 1 else many.format(n)


class ShareCheckDialog(QDialog):
    """One line per finding. ``chosen`` lists what the cleaned copy leaves out."""

    def __init__(self, parent: QWidget, found: dict, actions: dict[str, Callable[[], None]]):
        super().__init__(parent)
        self.setWindowTitle(tr("Vor dem Weitergeben prüfen"))
        self._actions, self.wanted = actions, ""
        self.boxes: dict[str, QCheckBox] = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_L)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(theme.SPACE_M)
        self.grid.setVerticalSpacing(theme.SPACE_M)
        self.grid.setColumnStretch(1, 1)
        self._rows = 0
        self._fill(found)
        if self._rows:
            box.addWidget(_wrapped(tr("Das könnte beim Weitergeben ungewollt mitgehen:")))
        else:
            self._row("check", "success", tr("Nichts gefunden, was ungewollt mitgehen könnte."),
                      tr("Geprüft: Dokumentinformationen, Kommentare, Anhänge, Skripte, "
                         "ausgeblendete Ebenen, frühere Fassungen und persönliche Daten."))  # fmt: skip
        box.addLayout(self.grid)
        if found["signed"] and self.boxes:
            box.addWidget(_wrapped(tr("Die bereinigte Kopie ist nicht mehr digital signiert. Das "
                                      "Original bleibt, wie es ist."), "secondary"))  # fmt: skip
        buttons = QDialogButtonBox()
        self.clean = buttons.addButton(tr("Bereinigte Kopie speichern …"),
                                       QDialogButtonBox.ButtonRole.AcceptRole)  # fmt: skip
        close = buttons.addButton(tr("Schliessen"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.clean.setVisible(bool(self.boxes))
        for b in self.boxes.values():
            b.toggled.connect(self._sync)
        self._sync()
        (self.clean if self.boxes else close).setDefault(True)
        self.setMinimumWidth(560)

    @property
    def chosen(self) -> list[str]:
        return [k for k, b in self.boxes.items() if b.isChecked() and b.isEnabled()]

    def _sync(self, *_args) -> None:
        self.clean.setEnabled(bool(self.chosen))

    # ------------------------------------------------------------ the lines
    def _fill(self, found: dict) -> None:
        if n := found["marks"]:
            self._row("triangle-alert", "error",
                      _count(n, tr("1 Stelle ist zum Schwärzen markiert, aber noch lesbar"),
                             tr("{0} Stellen sind zum Schwärzen markiert, aber noch lesbar")),
                      tr("Erst «Schwärzen» entfernt den Inhalt."),
                      button=(tr("Schwärzen …"), "redact_apply"))  # fmt: skip
        if personal := found["personal"]:
            names = _personal_names()
            what = ", ".join(_count(n, *names[k]) for k, n in personal.items() if k in names)
            self._row("triangle-alert", "warning", tr("Persönliche Daten: {0}").format(what),
                      tr("Gewollt? Sonst markieren und schwärzen."),
                      button=(tr("Markieren …"), "redact_find"))  # fmt: skip
        if info := found["info"]:
            names = _info_names()
            what = " · ".join(f"{names.get(k, k)}: {v[:60]}" for k, v in info)
            self._row(
                "info", "text_secondary", tr("Dokumentinformationen"), what, choice=("info", True)
            )
        elif found["xmp"]:
            self._row("info", "text_secondary", tr("Dokumentinformationen"),
                      tr("Zusätzliche Angaben im XMP-Format"), choice=("info", True))  # fmt: skip
        if n := found["comments"]:
            detail = tr("Notizen, Markierungen und Stempel sieht jeder, der die Datei öffnet.")
            if found["marks"]:
                detail = tr(
                    "Zuerst schwärzen; die Markierungen zum Schwärzen sind auch Kommentare."
                )
            self._row("message-square", "text_secondary",
                      _count(n, tr("1 Kommentar"), tr("{0} Kommentare")), detail,
                      choice=("comments", False), allowed=not found["marks"])  # fmt: skip
        if files := found["attachments"]:
            self._row("paperclip", "text_secondary",
                      _count(len(files), tr("1 angehängte Datei"), tr("{0} angehängte Dateien")),
                      ", ".join(files[:5]) + (" …" if len(files) > 5 else ""),
                      choice=("attachments", False))  # fmt: skip
        if found["javascript"]:
            self._row("triangle-alert", "warning", tr("Skripte (JavaScript)"),
                      tr("Laufen beim Öffnen oder Klicken; gewöhnliche Dokumente brauchen sie nicht."),
                      choice=("javascript", True))  # fmt: skip
        if n := found["versions"]:
            self._row("clock", "text_secondary",
                      _count(n, tr("1 frühere Fassung"), tr("{0} frühere Fassungen")),
                      tr("Die Datei wurde ergänzt; was vorher darin stand, lässt sich "
                         "wiederherstellen."), choice=("versions", True))  # fmt: skip
        if n := found["layers"]:
            self._row("layers", "warning",
                      _count(n, tr("1 ausgeblendete Ebene"), tr("{0} ausgeblendete Ebenen")),
                      tr("Was darin steht, sieht man nicht, es geht aber mit. Prüfen Sie die "
                         "Ebenen im Programm, mit dem das PDF erstellt wurde."))  # fmt: skip

    def _row(self, sign: str, role: str, title: str, detail: str, *, button=None, choice=None,
             allowed: bool = True) -> None:  # fmt: skip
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
        self.grid.addWidget(picture, r, 0, Qt.AlignmentFlag.AlignTop)
        self.grid.addWidget(text, r, 1)
        if button:
            name, action = button
            push = QPushButton(name)
            push.setAutoDefault(False)
            push.clicked.connect(lambda: self._leave(action))
            self.grid.addWidget(push, r, 2, Qt.AlignmentFlag.AlignTop)
        elif choice:
            key, on = choice
            check = QCheckBox(tr("Entfernen"))
            check.setChecked(on and allowed)
            check.setEnabled(allowed)
            check.setAccessibleName(f"{title}: {tr('Entfernen')}")
            self.boxes[key] = check
            self.grid.addWidget(check, r, 2, Qt.AlignmentFlag.AlignTop)
        self._rows += 1 if sign != "check" else 0

    def _leave(self, action: str) -> None:
        """Close and run a command of the window, such as blacking out."""
        self.wanted = action
        self.reject()
        if run := self._actions.get(action):
            QTimer.singleShot(0, run)  # after this dialog has gone


def _wrapped(text: str, role: str | None = None) -> QLabel:
    out = label(text, role)
    out.setWordWrap(True)
    return out
