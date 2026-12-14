"""New QR bills: every value checked, references completed, the code text as SIX wants it."""

import pytest

from pdfunleashed.domain import payment_slip as ps
from pdfunleashed.domain import qr_bill

PAYEE = ps.Party("Robert Schneider AG", "Rue du Lac", "1268", "2501", "Biel")
PAYER = ps.Party("Pia Rutschmann", "Marktgasse", "28", "9400", "Rorschach")


def order(**changes) -> ps.Order:
    values = {"iban": "CH44 3199 9123 0008 8901 2", "payee": PAYEE, "amount": "1'949.75",
              "payer": PAYER, "reference": "21 00000 00003 13947 14300 09017",
              "message": "Auftrag vom 15. Juni"}  # fmt: skip
    return ps.Order(**{**values, **changes})


def problems(**changes) -> dict:
    with pytest.raises(ps.Problems) as caught:
        ps.check(order(**changes))
    return caught.value.found


def test_the_code_reads_back_as_the_same_bill():
    slip = ps.check(order())
    assert slip.kind == "QRR" and slip.amount == "1949.75"
    read = qr_bill.parse(slip.payload())
    assert read.problems == []
    assert read.payee == ["Robert Schneider AG", "Rue du Lac 1268", "2501 Biel"]
    assert read.payer == ["Pia Rutschmann", "Marktgasse 28", "9400 Rorschach"]
    assert (read.amount, read.currency, read.message) == ("1949.75", "CHF", "Auftrag vom 15. Juni")
    lines = slip.payload().split("\n")
    assert len(lines) == 31 and lines[:3] == ["SPC", "0200", "1"] and lines[-1] == "EPD"
    assert lines[4] == "S" and lines[20] == "S"  # structured addresses only, since November 2025
    assert slip.amount_shown == "1 949.75"
    assert slip.reference_shown == "21 00000 00003 13947 14300 09017"


def test_references_get_their_check_digits():
    assert ps.qr_reference("21 00000 00003 13947 14300 0901") == "210000000003139471430009017"
    assert ps.qr_reference("12") == "000000000000000000000000121"
    assert qr_bill.mod10(ps.qr_reference("12"))  # the reader agrees
    assert ps.check(order(reference="12")).reference == "000000000000000000000000121"
    assert ps.creditor_reference("539007547034") == "RF18539007547034"
    assert ps.creditor_reference("rf18 5390 0754 7034") == "RF18539007547034"
    plain = ps.check(order(iban="CH5800791123000889012", reference="R77"))
    assert plain.kind == "SCOR" and qr_bill.mod97(plain.reference)
    none = ps.check(order(iban="CH5800791123000889012", reference=""))
    assert (none.kind, none.reference) == ("NON", "")


def test_wrong_values_are_named_not_mended():
    assert problems(iban="CH4431999123000889013") == {"iban": "iban"}
    assert problems(iban="DE89370400440532013000") == {"iban": "iban"}
    assert problems(reference="") == {"reference": "reference_needed"}  # QR-IBAN
    assert problems(reference="210000000003139471430009018") == {"reference": "reference_check"}
    assert problems(iban="CH5800791123000889012") == {"reference": "reference_qr"}
    assert problems(iban="CH5800791123000889012", reference="RF19539007547034") == {
        "reference": "reference_check"
    }
    assert problems(amount="12.345") == {"amount": "amount"}
    assert problems(amount="0") == {"amount": "amount_range"}
    assert problems(payee=ps.Party("", "", "", "", "")) == {
        "payee_name": "missing",
        "payee_code": "missing",
        "payee_town": "missing",
    }
    assert problems(payer=ps.Party("Anna", town="Bern")) == {"payer_code": "missing"}
    assert problems(message="Ünïcødé ok, but not Ş") == {"message": "characters"}
    assert problems(message="x" * 141) == {"message": "long"}
    assert problems(payee=ps.Party("A" * 71, "", "", "1", "B", "ch")) == {"payee_name": "long"}


def test_optional_parts_stay_empty():
    slip = ps.check(order(amount="", payer=ps.Party(), message="  "))
    lines = slip.payload().split("\n")
    assert lines[18] == "" and lines[20:27] == [""] * 7 and lines[29] == ""
    assert slip.payer is None and slip.amount_shown == ""
    abroad = ps.Party("Hans Muster", "Hauptstrasse", "1", "79539", "Lörrach", "de")
    assert ps.check(order(payer=abroad)).payer.lines()[-1] == "DE-79539 Lörrach"
