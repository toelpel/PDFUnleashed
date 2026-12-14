"""E-invoices read from their XML; sums and the printed page compared, nothing mended."""

from datetime import date

from e_invoices import CII, UBL

from pdfunleashed.domain import e_invoice as ei


def test_factur_x():
    inv = ei.parse(CII.encode())
    assert inv.kind == "CII" and inv.number == "RE-2026-117"
    assert (inv.issued, inv.due) == (date(2026, 12, 1), date(2026, 12, 31))
    assert inv.seller == ["Muster Beratung GmbH", "Hauptstrasse 5", "79539 Lörrach"]
    assert inv.buyer == ["Beispiel AG", "Marktplatz 1", "4051 Basel"]
    assert inv.seller_vat == "DE123456789" and inv.currency == "EUR"
    assert [(li.name, li.quantity, li.unit, li.price, li.total) for li in inv.lines] == [
        ("Beratung", "10", "HUR", "120.00", "1200.00"),
        ("Spesen", "1", "C62", "34.50", "34.50"),
    ]
    assert [(t.rate, t.basis, t.amount) for t in inv.taxes] == [("19.00", "1234.50", "234.56")]
    assert (inv.net, inv.tax, inv.total, inv.payable) == ("1234.50", "234.56", "1469.06", "1469.06")
    assert inv.ibans == ["DE89370400440532013000"] and inv.reference == "RE-2026-117"
    assert inv.terms == "Zahlbar innert 30 Tagen" and inv.problems == []


def test_ubl():
    inv = ei.parse(UBL.encode())
    assert inv.kind == "UBL" and inv.number == "U-77" and inv.currency == "CHF"
    assert inv.seller == ["Velo Huber", "Seeweg 2", "3600 Thun"] and inv.buyer == ["Anna Muster"]
    assert inv.ibans == ["CH5800791123000889012"] and inv.payable == "108.10"
    assert inv.lines[0].name == "Service" and inv.taxes[0].rate == "8.1" and inv.problems == []


def test_sums_that_do_not_add_up_are_reported():
    wrong = CII.replace("<ram:LineTotalAmount>34.50", "<ram:LineTotalAmount>35.50")
    assert ei.parse(wrong.encode()).problems == ["lines"]
    wrong = CII.replace("<ram:GrandTotalAmount>1469.06", "<ram:GrandTotalAmount>1496.06")
    assert ei.parse(wrong.encode()).problems == ["total"]


def test_not_an_invoice_or_not_safe():
    assert ei.parse(b"<html/>") is None
    assert ei.parse(b"not xml") is None
    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><Invoice>&a;</Invoice>'
    assert ei.parse(bomb) is None
    assert ei.is_invoice_name("Factur-X.xml") and not ei.is_invoice_name("daten.xml")


def test_the_page_is_compared_with_the_xml():
    inv = ei.parse(CII.encode())
    page = "Rechnung RE-2026-117\nTotal EUR 1.469,06\nIBAN DE89 3704 0044 0532 0130 00"
    assert ei.compare(inv, page) == {"other_ibans": [], "amount_missing": False}
    forged = page.replace("DE89 3704 0044 0532 0130 00", "CH58 0079 1123 0008 8901 2")
    assert ei.compare(inv, forged) == {
        "other_ibans": ["CH5800791123000889012"],
        "amount_missing": False,
    }
    assert ei.compare(inv, "Total 1'469.06")["amount_missing"] is False
    assert ei.compare(inv, "Total 1469.60")["amount_missing"] is True
    assert "1'234.50" in ei.amounts_shown("1234.5") and "1 234,50" in ei.amounts_shown("1234.50")
