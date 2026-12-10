from datetime import date

from pdfunleashed.domain import qr_bill


def payload(**changes) -> str:
    lines = [
        "SPC", "0200", "1", "CH4431999123000889012",
        "S", "Muster & Söhne", "Musterstrasse", "12", "8000", "Seldwyla", "CH",
        *[""] * 7, "1949.75", "CHF",
        "S", "Simone Muster", "Rue du Lac", "1", "2501", "Biel", "CH",
        "QRR", "210000000003139471430009017", "Auftrag", "EPD",
        r"//S1/10/R\/77/11/260612/40/2:10;0:30",
    ]  # fmt: skip
    for at, value in changes.items():
        lines[int(at[1:])] = value
    return "\r\n".join(lines)


def test_everything():
    b = qr_bill.parse(payload())
    assert b.payee == ["Muster & Söhne", "Musterstrasse 12", "8000 Seldwyla"]
    assert b.payer[0] == "Simone Muster"
    assert b.amount_shown == "1'949.75" and b.currency == "CHF"
    assert b.iban_shown == "CH44 3199 9123 0008 8901 2"
    assert b.reference_shown == "21 00000 00003 13947 14300 09017"
    assert (b.invoice, b.issued, b.due) == ("R/77", date(2026, 6, 12), date(2026, 7, 12))
    assert b.problems == []


def test_checksums():
    assert qr_bill.parse(payload(_3="CH4431999123000889013")).problems == ["iban"]
    assert qr_bill.parse(payload(_28="210000000003139471430009018")).problems == ["reference"]
    assert qr_bill.parse(payload(_27="SCOR", _28="RF18539007547034")).problems == []
    assert qr_bill.parse(payload(_27="SCOR", _28="RF19539007547034")).problems == ["reference"]
    assert qr_bill.parse(payload(_27="NON", _28="")).reference == ""


def test_odd_ones():
    assert qr_bill.parse("https://example.com") is None
    b = qr_bill.parse(payload(_18="", _31="", _4="K", _6="Weg 3", _7="9000 Ort", _8="", _9=""))
    assert b.amount_shown == "" and b.payee[1:] == ["Weg 3", "9000 Ort"] and b.due is None
    assert qr_bill.parse(payload(_18="viel")).problems == ["amount"]


def test_printed():
    text = "Konto CH44 3199 9123 0008 8901 2, oder CH00 3199 9123 0008 8901 2"
    assert qr_bill.ibans(text) == ["CH4431999123000889012"]
