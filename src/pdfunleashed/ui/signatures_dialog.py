"""What checking the digital signatures of a document found, in words (ADR-0010)."""

from __future__ import annotations

import datetime

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .components import label

OK, BAD, NOTE = "✓", "✗", "–"


def tr(text: str) -> str:
    return QCoreApplication.translate("Signatures", text)


def when(item: dict) -> str:
    if not item["when"]:
        return ""
    moment = datetime.datetime.fromisoformat(item["when"]).astimezone()
    return moment.strftime("%d.%m.%Y, %H:%M")


def _who(item: dict) -> str:
    return item["signer"] or tr("unbekannt")


def broken(item: dict) -> bool:
    return item["problem"] in ("digest", "signature")


def summary(items: list[dict]) -> tuple[str, str]:
    """Severity and one sentence for the message bar."""
    if not items:
        return "info", tr("Dieses PDF hat ein Unterschriftsfeld, aber keine Signatur.")
    if bad := [s for s in items if broken(s)]:
        return "error", tr(
            "Die Signatur von {0} ist ungültig: Das Dokument wurde nach dem Signieren verändert."
        ).format(_who(bad[0]))
    if unclear := [s for s in items if s["problem"]]:
        return "warning", tr("Die Signatur von {0} lässt sich nicht prüfen.").format(
            _who(unclear[0])
        )
    if changed := [s for s in items if s["changed"]]:
        return "warning", tr("Nach der Signatur von {0} wurde das Dokument noch geändert.").format(
            _who(changed[0])
        )
    last = items[-1]
    text = (tr("Digital signiert von {0} am {1}.").format(_who(last), when(last)) if last["when"]
            else tr("Digital signiert von {0}.").format(_who(last)))  # fmt: skip
    if len(items) > 1:
        text = tr("{0} digitale Signaturen, die letzte von {1}.").format(len(items), _who(last))
    return "success", text + " " + tr("Seit dem Signieren unverändert.")


def lines(item: dict) -> list[tuple[str, str]]:
    """Mark and text for each finding about one signature."""
    out = []
    if broken(item):
        out.append((BAD, tr("Der signierte Inhalt wurde verändert. Die Signatur ist ungültig.")))
    elif item["problem"] == "no_certificate":
        out.append((BAD, tr("Das Zertifikat der Person, die signiert hat, fehlt.")))
    elif item["problem"] == "unknown_kind":
        out.append((NOTE, tr("Diese Art von Signatur kann das Programm nicht prüfen.")))
    elif item["problem"] == "unknown_hash":
        out.append((NOTE, tr("Das Verfahren dieser Signatur kann das Programm nicht prüfen.")))
    elif item["problem"]:
        out.append((BAD, tr("Die Signatur lässt sich nicht lesen.")))
    else:
        out.append((OK, tr("Der signierte Inhalt ist unverändert.")))
        if item["changed"]:
            out.append((BAD, tr("Danach wurde das Dokument geändert. Was nach der Signatur "
                                "hinzukam, deckt sie nicht ab.")))  # fmt: skip
        elif not item["whole"]:
            out.append((OK, tr("Danach kamen nur Ergänzungen dazu: weitere Signaturen, "
                               "Formulareinträge oder Kommentare.")))  # fmt: skip
    if item["cert_valid"] is True:
        out.append((OK, tr("Das Zertifikat war zum Zeitpunkt der Signatur gültig.")))
    elif item["cert_valid"] is False:
        out.append((BAD, tr("Das Zertifikat war zum Zeitpunkt der Signatur nicht gültig.")))
    if item["self_signed"]:
        out.append((NOTE, tr("Das Zertifikat hat die Person selbst ausgestellt.")))
    elif item["issuer"]:
        out.append((NOTE, tr("Ausgestellt von: {0}").format(item["issuer"])))
    if item["stamped"]:
        out.append((NOTE, tr("Mit Zeitstempel (nicht geprüft).")))
    return out


class SignaturesDialog(QDialog):
    def __init__(self, parent: QWidget, items: list[dict]):
        super().__init__(parent)
        self.setWindowTitle(tr("Digitale Signaturen"))
        self.resize(560, 480)
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_L)
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(theme.SPACE_L)
        if not items:
            column.addWidget(label(summary(items)[1]))
        for item in items:
            column.addWidget(self._card(item))
        column.addStretch()
        scroll = QScrollArea()
        scroll.setWidget(body)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        box.addWidget(scroll, 1)
        note = label(tr(
            "Nicht geprüft: ob die Stelle, die das Zertifikat ausgestellt hat, vertrauenswürdig "
            "ist, und ob das Zertifikat widerrufen wurde. Dazu braucht es Listen aus dem "
            "Internet; das Programm bleibt offline. Ob eine Signatur einer eigenhändigen "
            "Unterschrift gleichgestellt ist, prüft zum Beispiel der Validator des Bundes."
        ), "secondary")  # fmt: skip
        note.setWordWrap(True)
        box.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(tr("Schliessen"))
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

    def _card(self, item: dict) -> QWidget:
        card = QFrame()
        card.setFrameShape(QFrame.Shape.StyledPanel)
        col = QVBoxLayout(card)
        col.setSpacing(theme.SPACE_S)
        who = _who(item) + (f" ({item['organisation']})" if item["organisation"] else "")
        col.addWidget(label(who, "heading"))
        facts = [when(item)]
        if item["reason"]:
            facts.append(tr("Grund: {0}").format(item["reason"]))
        if item["place"]:
            facts.append(tr("Ort: {0}").format(item["place"]))
        facts.append(tr("Seite {0}").format(item["page"] + 1))
        col.addWidget(label(" · ".join(f for f in facts if f), "secondary"))
        for mark, text in lines(item):
            row = label(f"{mark}  {text}", "error" if mark == BAD else None)
            row.setWordWrap(True)
            col.addWidget(row)
        card.setAccessibleName(who)
        return card
