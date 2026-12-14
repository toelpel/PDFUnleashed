"""A new Swiss QR bill: what goes into its code (SIX «Implementation Guidelines QR-bill», 2.3).

Only structured addresses are allowed since November 2025. Nothing is guessed: every value is
checked, and a problem is reported by field instead of being smoothed over.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from .qr_bill import groups, mod97

_MOD10 = (0, 9, 4, 6, 8, 2, 7, 1, 3, 5)
CURRENCIES = ("CHF", "EUR")
LANGUAGES = ("de", "fr", "it", "en")
LONGEST = {"name": 70, "street": 70, "number": 16, "code": 16, "town": 35}
MESSAGE_LONGEST = 140

# What the printed bill can show with the PDF standard font Helvetica: Latin-1 and the euro.
_PRINTABLE = re.compile(r"[\x20-\x7e\xa0-\xff€]*")

# Fixed by the guidelines, in the language of the bill rather than of the program.
TEXTS = {
    "de": {
        "receipt": "Empfangsschein", "payment": "Zahlteil", "account": "Konto / Zahlbar an",
        "reference": "Referenz", "info": "Zusätzliche Informationen",
        "payer": "Zahlbar durch", "payer_blank": "Zahlbar durch (Name/Adresse)",
        "currency": "Währung", "amount": "Betrag", "point": "Annahmestelle",
        "cut": "Vor der Einzahlung abzutrennen",
    },
    "fr": {
        "receipt": "Récépissé", "payment": "Section paiement", "account": "Compte / Payable à",
        "reference": "Référence", "info": "Informations supplémentaires",
        "payer": "Payable par", "payer_blank": "Payable par (nom/adresse)",
        "currency": "Monnaie", "amount": "Montant", "point": "Point de dépôt",
        "cut": "A détacher avant le versement",
    },
    "it": {
        "receipt": "Ricevuta", "payment": "Sezione pagamento", "account": "Conto / Pagabile a",
        "reference": "Riferimento", "info": "Informazioni supplementari",
        "payer": "Pagabile da", "payer_blank": "Pagabile da (nome/indirizzo)",
        "currency": "Valuta", "amount": "Importo", "point": "Punto di accettazione",
        "cut": "Da staccare prima del versamento",
    },
    "en": {
        "receipt": "Receipt", "payment": "Payment part", "account": "Account / Payable to",
        "reference": "Reference", "info": "Additional information",
        "payer": "Payable by", "payer_blank": "Payable by (name/address)",
        "currency": "Currency", "amount": "Amount", "point": "Acceptance point",
        "cut": "Separate before paying in",
    },
}  # fmt: skip


@dataclass(slots=True)
class Party:
    name: str = ""
    street: str = ""
    number: str = ""
    code: str = ""
    town: str = ""
    country: str = "CH"

    @property
    def empty(self) -> bool:
        return not any((self.name, self.street, self.number, self.code, self.town))

    def lines(self) -> list[str]:
        """As printed: name, street and number, postcode and town."""
        street = f"{self.street} {self.number}".strip()
        place = f"{self.code} {self.town}".strip()
        if self.country != "CH":
            place = f"{self.country}-{place}"
        return [s for s in (self.name, street, place) if s]


@dataclass(slots=True)
class Order:
    """What the person typed in; ``reference`` may still lack its check digits."""

    iban: str
    payee: Party
    amount: str = ""  # "" if the payer fills it in
    currency: str = "CHF"
    payer: Party = field(default_factory=Party)
    reference: str = ""
    message: str = ""
    language: str = "de"


@dataclass(slots=True)
class Slip:
    """A checked bill, ready to print."""

    iban: str
    payee: Party
    amount: str
    currency: str
    payer: Party | None
    kind: str  # QRR, SCOR or NON
    reference: str
    message: str
    language: str

    @property
    def iban_shown(self) -> str:
        return groups(self.iban)

    @property
    def reference_shown(self) -> str:
        r = self.reference
        if self.kind == "QRR":
            return " ".join([r[:2], *(r[i : i + 5] for i in range(2, 27, 5))])
        return groups(r)

    @property
    def amount_shown(self) -> str:
        """1949.75 as 1 949.75, as the guidelines want it."""
        return f"{Decimal(self.amount):,.2f}".replace(",", " ") if self.amount else ""

    def payload(self) -> str:
        """The text of the QR code: lines joined by LF, nothing after the last one."""

        def address(p: Party | None) -> list[str]:
            if p is None:
                return [""] * 7
            return ["S", p.name, p.street, p.number, p.code, p.town, p.country]

        lines = [
            "SPC", "0200", "1", self.iban, *address(self.payee), *[""] * 7,
            self.amount, self.currency, *address(self.payer),
            self.kind, self.reference, self.message, "EPD",
        ]  # fmt: skip
        return "\n".join(lines)


class Problems(Exception):
    """``found`` maps a field to what is wrong with it (see :func:`check`)."""

    def __init__(self, found: dict[str, str]):
        super().__init__(", ".join(f"{k}: {v}" for k, v in found.items()))
        self.found = found


def mod10(digits: str) -> int:
    """The check digit of a QR reference (recursive modulo 10)."""
    carry = 0
    for c in digits:
        carry = _MOD10[(carry + int(c)) % 10]
    return (10 - carry) % 10


def is_qr_iban(iban: str) -> bool:
    """QR-IBANs have an institution number from 30000 to 31999 and need a QR reference."""
    return len(iban) == 21 and iban[4:9].isdigit() and 30000 <= int(iban[4:9]) <= 31999


def clean_iban(text: str) -> str:
    return re.sub(r"\s", "", text).upper()


def qr_reference(text: str) -> str:
    """27 digits; up to 26 get their check digit added, leading zeros fill the rest."""
    digits = re.sub(r"\s", "", text)
    if not digits.isdigit() or len(digits) > 27:
        raise ValueError("reference")
    if len(digits) == 27:
        if mod10(digits[:-1]) != int(digits[-1]):
            raise ValueError("reference_check")
        return digits
    if not digits.strip("0"):
        raise ValueError("reference")
    body = digits.rjust(26, "0")
    return body + str(mod10(body))


def creditor_reference(text: str) -> str:
    """ISO 11649: RF, two check digits and up to 21 letters or digits."""
    raw = re.sub(r"\s", "", text).upper()
    if raw.startswith("RF"):
        if not re.fullmatch(r"RF\d{2}[0-9A-Z]{1,21}", raw):
            raise ValueError("reference")
        if not mod97(raw):
            raise ValueError("reference_check")
        return raw
    if not re.fullmatch(r"[0-9A-Z]{1,21}", raw):
        raise ValueError("reference")
    number = int("".join(str(int(c, 36)) for c in raw + "RF00"))
    return f"RF{98 - number % 97:02d}{raw}"


def amount(text: str) -> str:
    """1'949.75 or 1949,75 as 1949.75; "" stays empty."""
    raw = re.sub(r"[\s'’]", "", text).replace(",", ".")
    if not raw:
        return ""
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValueError("amount") from None
    if not value.is_finite() or value != value.quantize(Decimal("0.01")):
        raise ValueError("amount")
    if not Decimal("0.01") <= value <= Decimal("999999999.99"):
        raise ValueError("amount_range")
    return f"{value:.2f}"


def _party(p: Party, prefix: str, found: dict[str, str], needed: bool) -> Party | None:
    p = Party(*(" ".join(v.split()) for v in (p.name, p.street, p.number, p.code, p.town)),
              p.country.strip().upper() or "CH")  # fmt: skip
    if p.empty and not needed:
        return None
    for key in ("name", "code", "town"):
        if not getattr(p, key):
            found[f"{prefix}_{key}"] = "missing"
    for key, most in LONGEST.items():
        if len(getattr(p, key)) > most:
            found[f"{prefix}_{key}"] = "long"
    if not re.fullmatch(r"[A-Z]{2}", p.country):
        found[f"{prefix}_country"] = "country"
    for key in (*LONGEST, "country"):
        if not _PRINTABLE.fullmatch(getattr(p, key)):
            found[f"{prefix}_{key}"] = "characters"
    return p


def check(order: Order) -> Slip:
    """The bill, or :class:`Problems` naming every field that is wrong."""
    found: dict[str, str] = {}
    iban = clean_iban(order.iban)
    if not iban:
        found["iban"] = "missing"
    elif not (iban[:2] in ("CH", "LI") and len(iban) == 21 and mod97(iban)):
        found["iban"] = "iban"
    payee = _party(order.payee, "payee", found, needed=True)
    payer = _party(order.payer, "payer", found, needed=False)
    try:
        value = amount(order.amount)
    except ValueError as exc:
        value, found["amount"] = "", str(exc)
    if order.currency not in CURRENCIES:
        found["currency"] = "currency"
    kind, reference = "NON", ""
    text = order.reference.strip()
    try:
        if "iban" in found:
            pass
        elif is_qr_iban(iban):
            if not text:
                raise ValueError("reference_needed")
            kind, reference = "QRR", qr_reference(text)
        elif text:
            if re.fullmatch(r"[\d\s]+", text) and len(re.sub(r"\s", "", text)) == 27:
                raise ValueError("reference_qr")  # a QR reference needs a QR-IBAN
            kind, reference = "SCOR", creditor_reference(text)
    except ValueError as exc:
        found["reference"] = str(exc)
    message = " ".join(order.message.split())
    if len(message) > MESSAGE_LONGEST:
        found["message"] = "long"
    elif not _PRINTABLE.fullmatch(message):
        found["message"] = "characters"
    if found:
        raise Problems(found)
    language = order.language if order.language in LANGUAGES else "de"
    assert payee is not None
    return Slip(iban, payee, value, order.currency, payer, kind, reference, message, language)
