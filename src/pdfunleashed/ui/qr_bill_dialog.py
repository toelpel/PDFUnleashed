"""A new Swiss QR bill: the person's own account and address are kept, the rest asked for."""

from __future__ import annotations

from dataclasses import asdict

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.domain import payment_slip as ps

from . import i18n, theme
from .components import label
from .dialogs import _Form


def tr(text: str) -> str:
    return QCoreApplication.translate("QrBill", text)


class _Address(QWidget):
    """Name, street and number, postcode, town and country, as SIX wants them."""

    def __init__(self, dialog: QrBillDialog, prefix: str):
        super().__init__()
        self.name = QLineEdit()
        self.street, self.number = QLineEdit(), QLineEdit()
        self.code, self.town, self.country = QLineEdit(), QLineEdit(), QLineEdit("CH")
        self.number.setMaximumWidth(70)
        self.code.setMaximumWidth(70)
        self.country.setMaximumWidth(44)
        self.country.setMaxLength(2)
        for w, text in ((self.name, tr("Name oder Firma")), (self.street, tr("Strasse")),
                        (self.number, tr("Nr.")), (self.code, tr("PLZ")), (self.town, tr("Ort")),
                        (self.country, tr("Land"))):  # fmt: skip
            w.setPlaceholderText(text)
            w.setAccessibleName(text)
        dialog.fields.update({f"{prefix}_name": self.name, f"{prefix}_street": self.street,
                              f"{prefix}_number": self.number, f"{prefix}_code": self.code,
                              f"{prefix}_town": self.town, f"{prefix}_country": self.country})  # fmt: skip
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(theme.SPACE_S)
        box.addWidget(self.name)
        for widgets in ((self.street, self.number), (self.code, self.town, self.country)):
            row = QHBoxLayout()
            row.setSpacing(theme.SPACE_S)
            for w in widgets:
                row.addWidget(w, 1 if w in (self.street, self.town) else 0)
            box.addLayout(row)

    def party(self) -> ps.Party:
        return ps.Party(self.name.text(), self.street.text(), self.number.text(),
                        self.code.text(), self.town.text(), self.country.text())  # fmt: skip

    def set(self, values: dict) -> None:
        for key in ("name", "street", "number", "code", "town", "country"):
            if key in values:
                getattr(self, key).setText(values[key])


class QrBillDialog(_Form):
    """Asks for one bill; ``order()`` and ``on_new_page`` say what to put where."""

    def __init__(self, parent: QWidget, settings, page: int, room: bool):
        super().__init__(parent, tr("QR-Rechnung erstellen"), tr("Einfügen"))
        self._settings = settings
        self.fields: dict[str, QWidget] = {}
        self.iban = self.row(tr("Konto (IBAN):"), QLineEdit())
        self.iban.setPlaceholderText("CH00 0000 0000 0000 0000 0")
        self.fields["iban"] = self.iban
        self.payee = _Address(self, "payee")
        self.row(tr("Zahlbar an:"), self.payee)
        self.keep = QCheckBox(tr("Konto und Adresse für die nächste Rechnung merken"))
        self.form.addRow("", self.keep)

        amount = QWidget()
        line = QHBoxLayout(amount)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(theme.SPACE_S)
        self.currency = QComboBox()
        self.currency.addItems(ps.CURRENCIES)
        self.currency.setAccessibleName(tr("Währung"))
        self.currency.setFixedWidth(90)
        self.amount = QLineEdit()
        self.amount.setPlaceholderText(tr("leer: trägt der Zahler ein"))
        self.amount.setAccessibleName(tr("Betrag"))
        line.addWidget(self.currency)
        line.addWidget(self.amount, 1)
        self.row(tr("Betrag:"), amount)
        self.fields.update({"amount": self.amount, "currency": self.currency})
        self.reference = self.row(tr("Referenz:"), QLineEdit())
        self.fields["reference"] = self.reference
        self.reference_note = label("", "secondary")
        self.reference_note.setWordWrap(True)
        self.form.addRow("", self.reference_note)
        self.message = self.row(tr("Mitteilung:"), QLineEdit())
        self.message.setMaxLength(ps.MESSAGE_LONGEST)
        self.message.setPlaceholderText(tr("zum Beispiel die Rechnungsnummer"))
        self.fields["message"] = self.message

        self.with_payer = QCheckBox(tr("Zahler angeben"))
        self.form.addRow("", self.with_payer)
        self.payer = _Address(self, "payer")
        self.form.addRow("", self.payer)
        self.payer.hide()
        self.with_payer.toggled.connect(self.payer.setVisible)
        self.with_payer.toggled.connect(lambda on: on and self.payer.name.setFocus())

        self.language = self.row(tr("Sprache des Zahlteils:"), QComboBox())
        for code in ps.LANGUAGES:
            self.language.addItem(i18n.LANGUAGES[code], code)
        where = QWidget()
        column = QVBoxLayout(where)
        column.setContentsMargins(0, 0, 0, 0)
        self.at_foot = QRadioButton(tr("Unten auf Seite {0}").format(page + 1))
        self.on_page = QRadioButton(tr("Auf einer neuen Seite nach Seite {0}").format(page + 1))
        group = QButtonGroup(self)
        group.addButton(self.at_foot)
        group.addButton(self.on_page)
        column.addWidget(self.at_foot)
        column.addWidget(self.on_page)
        if not room:
            self.at_foot.setEnabled(False)
            self.at_foot.setToolTip(tr("Dafür braucht es eine A4-Seite, die unten 11 cm frei ist."))
            note = label(
                tr("Unten auf Seite {0} ist kein Platz frei.").format(page + 1), "secondary"
            )
            column.addWidget(note)
        (self.at_foot if room else self.on_page).setChecked(True)
        self.row(tr("Wohin:"), where)

        self._restore()
        self.iban.textChanged.connect(self._explain)
        self.reference.textChanged.connect(self._explain)
        self._explain()
        self.setMinimumWidth(520)

    # ------------------------------------------------------------ values
    @property
    def on_new_page(self) -> bool:
        return self.on_page.isChecked()

    def order(self) -> ps.Order:
        payer = self.payer.party() if self.with_payer.isChecked() else ps.Party()
        return ps.Order(
            iban=self.iban.text(), payee=self.payee.party(), amount=self.amount.text(),
            currency=self.currency.currentText(), payer=payer, reference=self.reference.text(),
            message=self.message.text(), language=self.language.currentData(),
        )  # fmt: skip

    def _restore(self) -> None:
        kept = self._settings["qr_bill"] or {}
        self.keep.setChecked(True)
        self.iban.setText(kept.get("iban", ""))
        self.payee.set(kept.get("payee", {}))
        if kept.get("currency") in ps.CURRENCIES:
            self.currency.setCurrentText(kept["currency"])
        language = kept.get("language") or i18n.choose(self._settings["language"])
        self.language.setCurrentIndex(max(0, self.language.findData(language)))

    def _explain(self) -> None:
        """What the reference becomes, before the person presses anything."""
        iban, text = ps.clean_iban(self.iban.text()), self.reference.text().strip()
        note = ""
        try:
            if ps.is_qr_iban(iban):
                self.reference.setPlaceholderText(
                    tr("nötig: Ziffern, zum Beispiel die Rechnungsnummer")
                )
                if text:
                    note = tr("QR-Referenz: {0}").format(_shown(ps.qr_reference(text)))
            else:
                self.reference.setPlaceholderText(tr("freiwillig"))
                if text:
                    note = tr("Referenz: {0}").format(_groups(ps.creditor_reference(text)))
        except ValueError:
            note = ""
        self.reference_note.setText(note)
        self.reference_note.setVisible(bool(note))

    # ------------------------------------------------------------ checking
    def accept(self) -> None:
        try:
            ps.check(self.order())
        except ps.Problems as problems:
            key, what = next(iter(problems.found.items()))
            self.show_error(self._wrong(key, what))
            widget = self.fields.get(key)
            if widget:
                if key.startswith("payer"):
                    self.with_payer.setChecked(True)
                widget.setFocus()
            return
        if self.keep.isChecked():
            self._settings["qr_bill"] = {
                "iban": ps.clean_iban(self.iban.text()), "payee": asdict(self.payee.party()),
                "currency": self.currency.currentText(), "language": self.language.currentData(),
            }  # fmt: skip
        else:
            self._settings["qr_bill"] = {}
        super().accept()

    def _wrong(self, key: str, what: str) -> str:
        names = {
            "iban": tr("Konto (IBAN)"), "name": tr("Name"), "street": tr("Strasse"),
            "number": tr("Hausnummer"), "code": tr("PLZ"), "town": tr("Ort"),
            "country": tr("Land"), "message": tr("Mitteilung"),
        }  # fmt: skip
        who = (tr("Zahlbar an") if key.startswith("payee") else tr("Zahler")) + ", "
        name = names.get(key.split("_")[-1], key)
        if key.startswith(("payee_", "payer_")):
            name = who + name
        texts = {
            "missing": tr("Bitte ausfüllen: {0}.").format(name),
            "long": tr("Zu lang: {0}.").format(name),
            "characters": tr("{0} enthält Zeichen, die eine QR-Rechnung nicht erlaubt.").format(name),
            "country": tr("Land: zwei Buchstaben, zum Beispiel CH oder DE."),
            "iban": tr("Diese IBAN stimmt nicht. QR-Rechnungen gehen nur an Konten in der "
                       "Schweiz und in Liechtenstein."),
            "amount": tr("Betrag: zum Beispiel 1250.50."),
            "amount_range": tr("Der Betrag muss zwischen 0.01 und 999 999 999.99 liegen."),
            "currency": tr("Nur CHF und EUR sind möglich."),
            "reference_needed": tr("Zu einer QR-IBAN gehört eine Referenz: bis zu 27 Ziffern, "
                                   "zum Beispiel die Rechnungsnummer."),
            "reference": tr("Diese Referenz geht nicht. Möglich sind Ziffern oder bis zu 21 "
                            "Buchstaben und Ziffern."),
            "reference_check": tr("Die Prüfziffer der Referenz stimmt nicht."),
            "reference_qr": tr("Eine Referenz mit 27 Ziffern gehört zu einer QR-IBAN. Lassen Sie "
                               "sie weg oder geben Sie Ihre Rechnungsnummer ein."),
        }  # fmt: skip
        return texts.get(what, tr("Bitte prüfen: {0}.").format(name))


def _groups(text: str) -> str:
    return " ".join(text[i : i + 4] for i in range(0, len(text), 4))


def _shown(reference: str) -> str:
    return " ".join([reference[:2], *(reference[i : i + 5] for i in range(2, 27, 5))])
