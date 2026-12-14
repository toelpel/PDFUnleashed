"""What an e-invoice says: ZUGFeRD and Factur-X (CII), and XRechnung in UBL.

Reading only. The XML is what counts legally; the picture on the PDF pages is a copy for people.
Where the two disagree, or the sums of the XML do not add up, it is reported, never mended.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

# Names of the attached XML file, folded to lower case.
NAMES = ("factur-x.xml", "zugferd-invoice.xml", "xrechnung.xml", "zugferd_invoice.xml")
LARGEST = 5_000_000
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[  ]?[0-9A-Z]{4}){2,7}(?:[  ]?[0-9A-Z]{1,3})?\b")


@dataclass(slots=True)
class Line:
    name: str
    quantity: str
    unit: str
    price: str
    total: str


@dataclass(slots=True)
class Tax:
    rate: str
    basis: str
    amount: str


@dataclass(slots=True)
class Invoice:
    kind: str  # "CII" or "UBL"
    number: str = ""
    issued: date | None = None
    due: date | None = None
    currency: str = ""
    seller: list[str] = field(default_factory=list)  # name, then address lines
    seller_vat: str = ""
    buyer: list[str] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    taxes: list[Tax] = field(default_factory=list)
    lines_total: str = ""
    net: str = ""
    tax: str = ""
    total: str = ""
    payable: str = ""
    ibans: list[str] = field(default_factory=list)
    reference: str = ""
    terms: str = ""
    problems: list[str] = field(default_factory=list)  # "lines", "total"


def is_invoice_name(name: str) -> bool:
    return name.strip().lower() in NAMES


# ------------------------------------------------------------------ reading
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _all(node: ET.Element | None, path: str) -> list[ET.Element]:
    """Children along a path of local names, whatever their namespaces."""
    found = [node] if node is not None else []
    for step in path.split("/"):
        found = [c for n in found for c in n if _local(c.tag) == step]
    return found


def _one(node: ET.Element | None, path: str) -> ET.Element | None:
    found = _all(node, path)
    return found[0] if found else None


def _text(node: ET.Element | None, path: str) -> str:
    found = _one(node, path)
    return " ".join((found.text or "").split()) if found is not None else ""


def _attr(node: ET.Element | None, path: str, name: str) -> str:
    found = _one(node, path)
    return (found.get(name) or "") if found is not None else ""


def _day(text: str) -> date | None:
    digits = re.sub(r"\D", "", text)[:8]
    try:
        return date(int(digits[:4]), int(digits[4:6]), int(digits[6:8]))
    except ValueError:
        return None


def _party(node: ET.Element | None, name: str, address: str, lines: tuple[str, ...]) -> list[str]:
    if node is None:
        return []
    where = _one(node, address)
    street = [_text(where, s) for s in lines[:-3]]
    code, town, country = (_text(where, s) for s in lines[-3:])
    place = f"{code} {town}".strip()
    if country and country not in ("CH", "DE", "AT"):
        place = f"{place}, {country}"
    return [s for s in (_text(node, name), *street, place) if s]


def parse(data: bytes) -> Invoice | None:
    """None if this is not an invoice in a format known here."""
    if len(data) > LARGEST or b"<!DOCTYPE" in data[:2000] or b"<!ENTITY" in data:
        return None  # nothing that could expand or fetch: invoices need neither
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return None
    match _local(root.tag):
        case "CrossIndustryInvoice":
            invoice = _cii(root)
        case "Invoice" | "CreditNote":
            invoice = _ubl(root)
        case _:
            return None
    _add_up(invoice)
    return invoice


def _cii(root: ET.Element) -> Invoice:
    doc = _one(root, "ExchangedDocument")
    deal = _one(root, "SupplyChainTradeTransaction")
    agreement = _one(deal, "ApplicableHeaderTradeAgreement")
    settlement = _one(deal, "ApplicableHeaderTradeSettlement")
    sums = _one(settlement, "SpecifiedTradeSettlementHeaderMonetarySummation")
    address = ("LineOne", "LineTwo", "PostcodeCode", "CityName", "CountryID")
    inv = Invoice(
        kind="CII",
        number=_text(doc, "ID"),
        issued=_day(_text(doc, "IssueDateTime/DateTimeString")),
        due=_day(_text(settlement, "SpecifiedTradePaymentTerms/DueDateDateTime/DateTimeString")),
        currency=_text(settlement, "InvoiceCurrencyCode"),
        seller=_party(_one(agreement, "SellerTradeParty"), "Name", "PostalTradeAddress", address),
        seller_vat=_text(_one(agreement, "SellerTradeParty"), "SpecifiedTaxRegistration/ID"),
        buyer=_party(_one(agreement, "BuyerTradeParty"), "Name", "PostalTradeAddress", address),
        net=_text(sums, "TaxBasisTotalAmount"),
        tax=_text(sums, "TaxTotalAmount"),
        total=_text(sums, "GrandTotalAmount"),
        payable=_text(sums, "DuePayableAmount"),
        reference=_text(settlement, "PaymentReference"),
        terms=_text(settlement, "SpecifiedTradePaymentTerms/Description"),
    )
    for means in _all(settlement, "SpecifiedTradeSettlementPaymentMeans"):
        if iban := _text(means, "PayeePartyCreditorFinancialAccount/IBANID").replace(" ", ""):
            inv.ibans.append(iban)
    for item in _all(deal, "IncludedSupplyChainTradeLineItem"):
        inv.lines.append(Line(
            name=_text(item, "SpecifiedTradeProduct/Name"),
            quantity=_text(item, "SpecifiedLineTradeDelivery/BilledQuantity"),
            unit=_attr(item, "SpecifiedLineTradeDelivery/BilledQuantity", "unitCode"),
            price=_text(item, "SpecifiedLineTradeAgreement/NetPriceProductTradePrice/ChargeAmount"),
            total=_text(item, "SpecifiedLineTradeSettlement/"
                              "SpecifiedTradeSettlementLineMonetarySummation/LineTotalAmount"),
        ))  # fmt: skip
    for tax in _all(settlement, "ApplicableTradeTax"):
        inv.taxes.append(Tax(_text(tax, "RateApplicablePercent"), _text(tax, "BasisAmount"),
                             _text(tax, "CalculatedAmount")))  # fmt: skip
    inv.lines_total = _text(sums, "LineTotalAmount")
    return inv


def _ubl(root: ET.Element) -> Invoice:
    sums = _one(root, "LegalMonetaryTotal")
    address = ("StreetName", "AdditionalStreetName", "PostalZone", "CityName",
               "Country/IdentificationCode")  # fmt: skip

    def party(path: str) -> list[str]:
        p = _one(root, path)
        name = "PartyLegalEntity/RegistrationName" if _text(p, "PartyLegalEntity/RegistrationName") \
            else "PartyName/Name"  # fmt: skip
        return _party(p, name, "PostalAddress", address)

    inv = Invoice(
        kind="UBL",
        number=_text(root, "ID"),
        issued=_day(_text(root, "IssueDate")),
        due=_day(_text(root, "DueDate") or _text(root, "PaymentMeans/PaymentDueDate")),
        currency=_text(root, "DocumentCurrencyCode"),
        seller=party("AccountingSupplierParty/Party"),
        seller_vat=_text(root, "AccountingSupplierParty/Party/PartyTaxScheme/CompanyID"),
        buyer=party("AccountingCustomerParty/Party"),
        net=_text(sums, "TaxExclusiveAmount"),
        tax=_text(root, "TaxTotal/TaxAmount"),
        total=_text(sums, "TaxInclusiveAmount"),
        payable=_text(sums, "PayableAmount"),
        reference=_text(root, "PaymentMeans/PaymentID"),
        terms=_text(root, "PaymentTerms/Note"),
    )
    for means in _all(root, "PaymentMeans"):
        if iban := _text(means, "PayeeFinancialAccount/ID").replace(" ", ""):
            inv.ibans.append(iban)
    for item in _all(root, "InvoiceLine") + _all(root, "CreditNoteLine"):
        quantity = _one(item, "InvoicedQuantity")
        if quantity is None:
            quantity = _one(item, "CreditedQuantity")
        inv.lines.append(Line(
            name=_text(item, "Item/Name"),
            quantity=" ".join((quantity.text or "").split()) if quantity is not None else "",
            unit=(quantity.get("unitCode") or "") if quantity is not None else "",
            price=_text(item, "Price/PriceAmount"),
            total=_text(item, "LineExtensionAmount"),
        ))  # fmt: skip
    for sub in _all(root, "TaxTotal/TaxSubtotal"):
        inv.taxes.append(Tax(_text(sub, "TaxCategory/Percent"), _text(sub, "TaxableAmount"),
                             _text(sub, "TaxAmount")))  # fmt: skip
    inv.lines_total = _text(sums, "LineExtensionAmount")
    return inv


# ------------------------------------------------------------------ checking
def _number(text: str) -> Decimal | None:
    try:
        return Decimal(text) if text else None
    except InvalidOperation:
        return None


def _add_up(inv: Invoice) -> None:
    """The sums an invoice must have, as EN 16931 states them; a cent of rounding is allowed."""
    cent = Decimal("0.01")
    lines = [_number(line.total) for line in inv.lines]
    stated = _number(inv.lines_total)
    if lines and None not in lines and stated is not None and abs(sum(lines) - stated) > cent:
        inv.problems.append("lines")
    net, tax, total = _number(inv.net), _number(inv.tax), _number(inv.total)
    if None not in (net, tax, total) and abs(net + tax - total) > cent:
        inv.problems.append("total")


def amounts_shown(value: str) -> list[str]:
    """How an amount can stand on a page: 1234.5 as 1'234.50, 1.234,50, 1 234,50, 1234.50 …"""
    number = _number(value)
    if number is None:
        return []
    whole, cents = f"{number:.2f}".split(".")
    sign = "-" if whole.startswith("-") else ""
    whole = whole.lstrip("-")
    groups = [whole[max(0, i - 3) : i] for i in range(len(whole), 0, -3)][::-1]
    out = {f"{whole}.{cents}", f"{whole},{cents}"}
    for sep in ("'", "’", ".", ",", " ", " ", " "):
        for dot in (".", ","):
            if sep != dot:
                out.add(sep.join(groups) + dot + cents)
    return sorted(sign + s for s in out)


def compare(inv: Invoice, page_text: str) -> dict:
    """What the pages show that the XML does not, or the other way round."""
    shown = {re.sub(r"\s", "", m.group()) for m in _IBAN.finditer(page_text)}
    shown = {i for i in shown if _valid_iban(i)}
    other = sorted(shown - set(inv.ibans)) if inv.ibans else []
    flat = page_text.replace(" ", " ")
    amount = inv.payable or inv.total
    found = any(a in flat for a in amounts_shown(amount)) if amount else True
    return {"other_ibans": other, "amount_missing": not found}


def _valid_iban(text: str) -> bool:
    moved = text[4:] + text[:4]
    return 15 <= len(text) <= 34 and int("".join(str(int(c, 36)) for c in moved)) % 97 == 1
