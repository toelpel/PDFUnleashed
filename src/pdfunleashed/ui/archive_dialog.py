"""Save as PDF/A: what the archive copy changes, and what stands in its way."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QCoreApplication, Qt, QTimer
from PySide6.QtWidgets import (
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
    return QCoreApplication.translate("Archive", text)


def _blockers() -> dict[str, tuple[str, str]]:
    return {
        "encrypted": (tr("Mit Passwort geschützt"),
                      tr("Ein PDF/A darf nicht verschlüsselt sein. Entfernen Sie zuerst das "
                         "Passwort.")),
        "signed": (tr("Digital unterschrieben"),
                   tr("Die Unterschrift würde ungültig. Unterschreiben Sie die PDF/A-Kopie "
                      "danach neu.")),
        "xfa": (tr("XFA-Formular"),
                tr("Diese Art Formular baut sich erst im Programm auf und lässt sich nicht "
                   "archivieren.")),
        "fonts": (tr("Schriften fehlen: {0}"),
                  tr("Sie sind weder in der Datei noch als gleich breite Standardschrift "
                     "vorhanden. Erstellen Sie das PDF mit eingebetteten Schriften neu.")),
        "cmyk": (tr("Druckfarben (CMYK)"),
                 tr("Dafür braucht PDF/A ein Druckprofil. Exportieren Sie das PDF im "
                    "Programm, mit dem es erstellt wurde, direkt als PDF/A.")),
        "rgb": (tr("Bildschirmfarben (RGB) mit Druckprofil"),
                tr("Das Druckprofil der Datei passt nicht zu diesen Farben.")),
        "transfer": (tr("Transferfunktionen"),
                     tr("Sie verändern Farben beim Drucken und sind in PDF/A nicht erlaubt.")),
        "postscript": (tr("PostScript-Code"), tr("PDF/A erlaubt keinen PostScript-Code.")),
        "external": (tr("Inhalt aus anderen Dateien"),
                     tr("Ein PDF/A muss alles enthalten, was es zeigt.")),
        "filters": (tr("Unbekannte oder verschlüsselte Komprimierung"),
                    tr("Ein Teil des Inhalts ist so gespeichert, wie PDF/A es nicht erlaubt.")),
        "hidden_fields": (tr("Ausgeblendete Formularfelder"),
                          tr("PDF/A erlaubt keine versteckten Felder. Blenden Sie sie unter "
                             "«Formularfelder» ein oder löschen Sie sie.")),
    }  # fmt: skip


def blocker_text(blockers: dict) -> str:
    """What stands in the way, in one line: for lists of files."""
    out = []
    for kind, value in blockers.items():
        title = _blockers().get(kind, (kind, ""))[0]
        out.append(title.format(", ".join(value) if isinstance(value, list) else ""))
    return tr("Nicht als PDF/A möglich: {0}").format("; ".join(out))


def _changes() -> dict[str, str]:
    return {
        "fonts": tr("Schriften werden eingebettet: {0}"),
        "colours": tr("Ein Farbprofil (sRGB) legt fest, wie die Farben aussehen"),
        "actions": tr("Skripte und Aktionen, die Programme starten, werden entfernt"),
        "media": tr("Ton, Video und 3D werden entfernt"),
        "hidden": tr("Ausgeblendete Kommentare werden entfernt"),
        "annotations": tr("Kommentare werden druckbar und erhalten ein festes Aussehen"),
        "form": tr("Formularfelder behalten ihr Aussehen, statt es im Programm neu aufzubauen"),
        "images": tr("Bilder werden nicht mehr geglättet und haben keine Ersatzbilder"),
        "lzw": tr("Veraltete Komprimierung wird ersetzt"),
        "layers": tr("Ebenen erhalten die nötigen Angaben"),
        "attachments": tr("Angehängte Dateien werden gekennzeichnet (PDF/A-3)"),
        "fonts_fixed": tr("Schriftangaben werden ergänzt"),
    }


class ArchiveDialog(QDialog):
    """Lists the changes or the obstacles; accepting means: save the archive copy."""

    def __init__(self, parent: QWidget, found: dict, actions: dict[str, Callable[[], None]]):
        super().__init__(parent)
        self.setWindowTitle(tr("Als PDF/A speichern"))
        self._actions = actions
        blocked = bool(found["blockers"])
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_L)
        box.addWidget(_wrapped(tr(
            "PDF/A ist das Format für die Langzeitarchivierung (ISO 19005): Schriften und "
            "Farben sind in der Datei festgehalten, nichts lädt von aussen nach. Gespeichert wird "
            "eine Kopie; jede Seite sieht aus wie bisher."
        )))  # fmt: skip
        if claim := found.get("claim"):
            box.addWidget(_wrapped(tr("Diese Datei gibt an, bereits PDF/A-{0} zu sein. Die Kopie "
                                      "wird trotzdem neu geprüft.").format(claim.lower()),
                                   "secondary"))  # fmt: skip
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(theme.SPACE_M)
        self.grid.setVerticalSpacing(theme.SPACE_M)
        self.grid.setColumnStretch(1, 1)
        self._rows = 0
        if blocked:
            box.addWidget(_wrapped(tr("Das steht einer PDF/A-Kopie im Weg:")))
            for kind, value in found["blockers"].items():
                title, detail = _blockers().get(kind, (kind, ""))
                names = ", ".join(value) if isinstance(value, list) else ""
                button = (tr("Passwort entfernen …"), "unprotect") if kind == "encrypted" else None
                self._row("triangle-alert", "error", title.format(names), detail, button)
        else:
            part = found["part"]
            box.addWidget(
                _wrapped(tr("Die Kopie wird PDF/A-{0}b. Dabei ändert sich:").format(part))
            )
            for kind, value in found["changes"].items():
                text = _changes().get(kind, kind)
                if isinstance(value, list):
                    shown = ", ".join(value[:6]) + (" …" if len(value) > 6 else "")
                    text = text.format(shown)
                elif value > 1:
                    text += f" ({value})"
                self._row("check", "success", text, "")
            self._row("check", "success", tr("Angaben zum Standard werden ergänzt (Metadaten)"), "")
        box.addLayout(self.grid)
        if not blocked:
            box.addWidget(_wrapped(tr(
                "Die gespeicherte Kopie wird wieder geöffnet und geprüft: gleiche Seiten, gleicher "
                "Text, keine verbotenen Inhalte. Für eine amtliche Bestätigung prüfen Sie sie mit "
                "einem Validator wie veraPDF."
            ), "secondary"))  # fmt: skip
        buttons = QDialogButtonBox()
        self.save = buttons.addButton(tr("PDF/A-Kopie speichern …"),
                                      QDialogButtonBox.ButtonRole.AcceptRole)  # fmt: skip
        close = buttons.addButton(tr("Schliessen"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.save.setVisible(not blocked)
        (close if blocked else self.save).setDefault(True)
        self.setMinimumWidth(560)

    def _row(self, sign: str, role: str, title: str, detail: str, button=None) -> None:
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
        if button and button[1] in self._actions:
            push = QPushButton(button[0])
            push.setAutoDefault(False)
            push.clicked.connect(lambda: self._leave(button[1]))
            self.grid.addWidget(push, r, 2, Qt.AlignmentFlag.AlignTop)
        self._rows += 1

    def _leave(self, action: str) -> None:
        self.reject()
        QTimer.singleShot(0, self._actions[action])


def _wrapped(text: str, role: str | None = None) -> QLabel:
    out = label(text, role)
    out.setWordWrap(True)
    return out
