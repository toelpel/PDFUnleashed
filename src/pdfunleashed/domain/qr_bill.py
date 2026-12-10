"""What a Swiss QR bill says (SIX «Implementation Guidelines QR-bill», version 2).

Reading only: nothing is guessed, and a checksum that does not add up is reported.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

_MOD10 = (0, 9, 4, 6, 8, 2, 7, 1, 3, 5)
_IBAN = re.compile(r"\b(?:CH|LI)\d{2}(?:[  ]?[0-9A-Z]){17}\b")


@dataclass(slots=True)
class Bill:
    iban: str
    payee: list[str]  # name, then address lines
    payer: list[str]
    amount: str  # "" if the payer fills it in
    currency: str
    reference: str
    message: str
    invoice: str = ""
    issued: date | None = None
    due: date | None = None
    problems: list[str] = field(default_factory=list)  # "iban", "reference", "amount"

    @property
    def iban_shown(self) -> str:
        return groups(self.iban)

    @property
    def reference_shown(self) -> str:
        r = self.reference
        if len(r) == 27 and r.isdigit():
            return " ".join([r[:2], *(r[i : i + 5] for i in range(2, 27, 5))])
        return groups(r)

    @property
    def amount_shown(self) -> str:
        """1949.75 as 1'949.75."""
        return f"{Decimal(self.amount):,.2f}".replace(",", "'") if self.amount else ""


def groups(text: str) -> str:
    return " ".join(text[i : i + 4] for i in range(0, len(text), 4))


def mod97(text: str) -> bool:
    moved = text[4:] + text[:4]
    if not re.fullmatch(r"[0-9A-Z]{5,}", moved):
        return False
    return int("".join(str(int(c, 36)) for c in moved)) % 97 == 1


def mod10(digits: str) -> bool:
    carry = 0
    for c in digits[:-1]:
        carry = _MOD10[(carry + int(c)) % 10]
    return (10 - carry) % 10 == int(digits[-1])


def ibans(text: str) -> list[str]:
    """The Swiss account numbers printed on a page."""
    found = (re.sub(r"\s", "", m.group()) for m in _IBAN.finditer(text))
    return [i for i in dict.fromkeys(found) if mod97(i)]


def _address(lines: list[str]) -> list[str]:
    kind, name, a, b, code, town, country = lines
    if not name:
        return []
    street, place = (a, b) if kind == "K" else (f"{a} {b}", f"{code} {town}")
    abroad = country if country not in ("", "CH") else ""
    return [s.strip() for s in (name, street, place, abroad) if s.strip()]


def _day(text: str) -> date | None:
    try:
        return date(2000 + int(text[:2]), int(text[2:4]), int(text[4:6]))
    except ValueError:
        return None


def _details(bill: Bill, info: str) -> None:
    """Invoice number and due date, if the payee put them in (Swico syntax S1)."""
    if not info.startswith("//S1/"):
        return
    parts = re.split(r"(?<!\\)/", info[5:])
    parts = [re.sub(r"\\(.)", r"\1", p) for p in parts]
    fields = dict(zip(parts[::2], parts[1::2], strict=False))
    bill.invoice = fields.get("10", "")
    bill.issued = _day(fields.get("11", ""))
    days = [t.split(":") for t in fields.get("40", "").split(";")]
    net = [d[1] for d in days if len(d) == 2 and d[0] in ("0", "0.0") and d[1].isdigit()]
    if bill.issued and net:
        bill.due = bill.issued + timedelta(days=int(net[0]))


def parse(text: str) -> Bill | None:
    """None if this is not a payment."""
    lines = [line.strip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    if len(lines) < 29 or lines[0] != "SPC":
        return None
    lines += [""] * (34 - len(lines))
    kind, reference = lines[27], lines[28].replace(" ", "")
    bill = Bill(
        iban=lines[3].replace(" ", ""),
        payee=_address(lines[4:11]),
        payer=_address(lines[20:27]),
        amount=lines[18],
        currency=lines[19],
        reference=reference if kind in ("QRR", "SCOR") else "",
        message=lines[29],
    )
    if not (bill.iban[:2] in ("CH", "LI") and len(bill.iban) == 21 and mod97(bill.iban)):
        bill.problems.append("iban")
    if kind == "QRR":
        good = len(reference) == 27 and reference.isdigit() and mod10(reference)
    else:
        good = kind != "SCOR" or (reference[:2] == "RF" and mod97(reference))
    if not good:
        bill.problems.append("reference")
    try:
        Decimal(bill.amount or "0")
    except InvalidOperation:
        bill.amount = ""
        bill.problems.append("amount")
    _details(bill, lines[31])
    return bill
