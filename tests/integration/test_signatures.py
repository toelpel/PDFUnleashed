"""Digital signatures checked offline, on PDFs signed with a key made for the tests (ADR-0010)."""

import pymupdf
import pytest

from pdfunleashed.infrastructure.pdf import signatures
from pdfunleashed.infrastructure.pdf.engine import PdfEngine


def check(path):
    with pymupdf.open(path) as doc:
        return signatures.check(doc, path)


def test_an_intact_signature(fixtures):
    [s] = check(fixtures / "signed.pdf")
    assert s["intact"] and s["whole"] and not s["changed"] and s["problem"] == ""
    assert s["signer"] == "Anna Muster" and s["organisation"] == "PDF Unleashed Tests"
    assert s["issuer"] == "Test-CA PDF Unleashed" and not s["self_signed"]
    assert s["cert_valid"] is True and s["reason"] == "Genehmigt" and s["field"] == "Unterschrift"
    assert s["when"].startswith("20")


def test_elliptic_curve_keys(fixtures):
    [s] = check(fixtures / "signed_ec.pdf")
    assert s["intact"] and s["problem"] == ""


def test_a_signed_byte_changed_afterwards(fixtures):
    [s] = check(fixtures / "signed_tampered.pdf")
    assert not s["intact"] and s["problem"] == "digest"


def test_a_revision_added_after_signing(fixtures):
    [s] = check(fixtures / "signed_changed.pdf")
    assert s["intact"] and not s["whole"] and s["changed"]


def test_a_second_signature_is_an_addition_not_a_change(fixtures):
    first, second = check(fixtures / "signed_twice.pdf")
    assert first["signer"] == "Anna Muster" and second["signer"] == "Beat Beispiel"
    assert first["intact"] and not first["whole"] and not first["changed"]
    assert second["intact"] and second["whole"]


def test_a_comment_after_signing_is_an_addition(fixtures, tmp_path):
    path = tmp_path / "filled.pdf"
    path.write_bytes((fixtures / "signed_twice.pdf").read_bytes())
    doc = pymupdf.open(path)
    doc[0].add_freetext_annot((300, 700, 500, 740), "Gesehen")
    doc.save(path, incremental=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
    doc.close()
    first, second = check(path)
    assert not first["changed"] and not second["changed"] and not second["whole"]


def test_an_empty_signature_field_is_not_a_signature(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    field = doc.get_new_xref()
    doc.update_object(field, f"<</Type/Annot/Subtype/Widget/FT/Sig/T(Leer)/Rect[50 50 200 90]"
                             f"/P {page.xref} 0 R>>")  # fmt: skip
    doc.xref_set_key(page.xref, "Annots", f"[{field} 0 R]")
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm", f"<</Fields[{field} 0 R]>>")
    doc.save(tmp_path / "leer.pdf")
    assert check(tmp_path / "leer.pdf") == []


def test_garbage_is_reported_not_raised(fixtures):
    [s] = check(fixtures / "signed_flag.pdf")
    assert not s["intact"] and s["problem"] == "unreadable"


@pytest.mark.parametrize("cut", [10, 200, 1000])
def test_a_cut_signature_is_unreadable(fixtures, tmp_path, cut):
    data = bytearray((fixtures / "signed.pdf").read_bytes())
    start = data.index(b"/Contents<") + len(b"/Contents<")
    data[start + cut : start + cut + 8] = b"zzzzzzzz"  # not hex any more
    path = tmp_path / "cut.pdf"
    path.write_bytes(bytes(data))
    [s] = check(path)
    assert not s["intact"] and s["problem"]


def test_through_the_engine(fixtures, tmp_path):
    engine = PdfEngine()
    engine.open("s", str(fixtures / "signed.pdf"), str(tmp_path / "w"))
    [s] = engine.signatures("s")
    assert s["intact"] and s["whole"]
    engine.close("s")
