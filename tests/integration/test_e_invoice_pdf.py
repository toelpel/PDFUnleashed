"""E-invoices attached to real PDFs: found when opened, read, and compared with the pages."""

import pymupdf
import pytest
from e_invoices import CII

from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.errors import PdfError


def invoice_pdf(path, page_text, xml=CII, name="factur-x.xml"):
    doc = pymupdf.open()
    page = doc.new_page()
    for n, line in enumerate(page_text.splitlines()):
        page.insert_text((72, 90 + 16 * n), line)
    if xml is not None:
        doc.embfile_add(name, xml.encode(), filename=name)
    doc.save(path)
    return path


@pytest.fixture
def engine():
    e = PdfEngine()
    yield e
    e.close("s")


def opened(engine, tmp_path, text, tag="", **kw):
    path = invoice_pdf(tmp_path / f"re{tag}.pdf", text, **kw)
    return engine.open("s", str(path), str(tmp_path / f"w{tag}"))


PAGE = "Rechnung RE-2026-117\nTotal EUR 1.469,06\nIBAN DE89 3704 0044 0532 0130 00"


def test_found_when_opened_and_read(engine, tmp_path):
    info = opened(engine, tmp_path, PAGE)
    assert info["invoice"] == "factur-x.xml"
    found = engine.e_invoice("s")
    inv = found["invoice"]
    assert found["name"] == "factur-x.xml" and inv["number"] == "RE-2026-117"
    assert inv["issued"] == "2026-12-01" and inv["payable"] == "1469.06"
    assert inv["lines"][0]["name"] == "Beratung" and inv["taxes"][0]["rate"] == "19.00"
    assert (found["other_ibans"], found["amount_missing"]) == ([], False)


def test_a_different_iban_on_the_page_is_reported(engine, tmp_path):
    opened(
        engine, tmp_path, PAGE.replace("DE89 3704 0044 0532 0130 00", "CH58 0079 1123 0008 8901 2")
    )
    assert engine.e_invoice("s")["other_ibans"] == ["CH5800791123000889012"]


def test_other_names_and_none(engine, tmp_path):
    named = opened(engine, tmp_path, PAGE, tag="1", name="ZUGFeRD-invoice.xml")
    assert named["invoice"] == "ZUGFeRD-invoice.xml"
    assert opened(engine, tmp_path, PAGE, tag="2", xml=None)["invoice"] == ""
    with pytest.raises(PdfError) as refused:
        engine.e_invoice("s")
    assert refused.value.code == "no_invoice"


def test_an_unreadable_attachment_is_said_plainly(engine, tmp_path):
    opened(engine, tmp_path, PAGE, xml="<nicht-lesbar")
    with pytest.raises(PdfError) as refused:
        engine.e_invoice("s")
    assert refused.value.code == "bad_invoice"
