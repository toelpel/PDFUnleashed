"""QR bills put into real PDFs: saved, opened again, read back by a QR reader, undone."""

import numpy as np
import pymupdf
import pytest

from pdfunleashed.domain import qr_bill
from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.errors import PdfError

ORDER = {
    "iban": "CH4431999123000889012",
    "payee": {"name": "Muster & Söhne AG", "street": "Bahnhofstrasse", "number": "1",
              "code": "8001", "town": "Zürich"},
    "amount": "1949.75",
    "payer": {"name": "Pia Rutschmann", "street": "Marktgasse", "number": "28",
              "code": "9400", "town": "Rorschach"},
    "reference": "21000000000313947143000901",
    "message": "Rechnung 2026-117",
    "language": "de",
}  # fmt: skip


def invoice(path, foot=False, pages=1):
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page(width=595.28, height=841.89)
        page.insert_text((72, 90), f"Rechnung, Seite {n + 1}", fontsize=16)
        if foot:
            page.insert_text((72, 800), "Zahlbar innert 30 Tagen")
    doc.set_page_labels([{"startpage": 0, "prefix": "R-", "style": "D", "firstpagenum": 1}])
    doc.save(path)
    return path


@pytest.fixture
def engine(tmp_path):
    e = PdfEngine()
    yield e
    e.close("s")


def opened(engine, tmp_path, **kw):
    engine.open("s", str(invoice(tmp_path / "in.pdf", **kw)), str(tmp_path / "w"))
    return engine


def saved(engine, tmp_path):
    out = tmp_path / "out.pdf"
    engine.save("s", str(out), overwrite=True)
    return pymupdf.open(out)


def codes(page):
    from pdfunleashed.infrastructure.ocr.server import read_codes

    pix = page.get_pixmap(dpi=200)
    picture = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)[:, :, ::-1]
    return read_codes(np.ascontiguousarray(picture))


def test_at_the_foot_of_the_page_and_read_back(engine, tmp_path):
    opened(engine, tmp_path)
    assert engine.qr_room("s", 0) == {"room": True}
    result = engine.change("s", "qr_bill", page=0, order=ORDER, new_page=False)
    assert result["select"] == [0] and len(result["pages"]) == 1
    assert result["undo"] == "QR-Rechnung einfügen"
    doc = saved(engine, tmp_path)
    page = doc[0]
    text = page.get_text()
    assert "Rechnung, Seite 1" in text  # the invoice is untouched
    for words in ("Empfangsschein", "Zahlteil", "CH44 3199 9123 0008 8901 2", "1 949.75",
                  "Muster & Söhne AG", "8001 Zürich", "Vor der Einzahlung abzutrennen"):  # fmt: skip
        assert words in text
    pytest.importorskip("cv2")
    found = codes(page)
    assert len(found) == 1
    bill = qr_bill.parse(found[0])
    assert bill.problems == [] and bill.amount == "1949.75"
    assert bill.payee == ["Muster & Söhne AG", "Bahnhofstrasse 1", "8001 Zürich"]
    assert bill.reference == "210000000003139471430009017"


def test_undo_takes_it_away_again(engine, tmp_path):
    opened(engine, tmp_path)
    engine.change("s", "qr_bill", page=0, order=ORDER, new_page=False)
    assert engine.change("s", "undo")["undo"] != "QR-Rechnung einfügen"
    assert "Zahlteil" not in saved(engine, tmp_path)[0].get_text()


def test_no_room_asks_for_a_new_page(engine, tmp_path):
    opened(engine, tmp_path, foot=True, pages=2)
    assert engine.qr_room("s", 0) == {"room": False}
    with pytest.raises(PdfError) as refused:
        engine.change("s", "qr_bill", page=0, order=ORDER, new_page=False)
    assert refused.value.code == "qr_room"
    result = engine.change("s", "qr_bill", page=0, order=ORDER, new_page=True)
    assert result["select"] == [1]
    doc = saved(engine, tmp_path)
    assert doc.page_count == 3
    assert "Zahlteil" in doc[1].get_text() and "Zahlteil" not in doc[0].get_text()
    assert "Zahlbar innert 30 Tagen" in doc[0].get_text()
    assert [p.get_label() for p in doc] == ["R-1", "2", "R-2"]  # old pages keep their numbers


def test_wrong_input_changes_nothing(engine, tmp_path):
    opened(engine, tmp_path)
    with pytest.raises(PdfError) as refused:
        engine.change("s", "qr_bill", page=0, order={**ORDER, "iban": "CH00"}, new_page=False)
    assert refused.value.code == "qr_input"
    with pytest.raises(PdfError):
        engine.change("s", "qr_bill", page=0, order={**ORDER, "message": "x" * 141}, new_page=False)
    assert "Zahlteil" not in saved(engine, tmp_path)[0].get_text()
