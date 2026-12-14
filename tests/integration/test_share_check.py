"""Before passing a PDF on: what could go along, and a cleaned copy that keeps every page."""

import pymupdf
import pytest

from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.errors import PdfError


def leaky(path):
    """A PDF with everything that should not leave by mistake."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Offerte für anna.muster@example.ch, Tel. +41 44 123 45 67")
    page.add_text_annot((300, 300), "Intern: Preis noch verhandelbar")
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 90, 200, 102),
                      "uri": "https://example.ch"})  # fmt: skip
    doc.new_page().insert_text((72, 100), "Zweite Seite")
    doc.embfile_add("kalkulation.csv", b"Marge;40%\n", filename="kalkulation.csv")
    doc.set_metadata({"author": "Anna Muster", "title": "Offerte", "creator": "Word"})
    doc.set_xml_metadata("<x:xmpmeta xmlns:x='adobe:ns:meta/'/>")
    xref = doc.get_new_xref()
    doc.update_object(xref, "<</S/JavaScript/JS(app.alert(1))>>")
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"{xref} 0 R")
    doc.save(path)
    doc = pymupdf.open(path)  # a second version on top: the first one stays in the file
    doc[1].insert_text((72, 140), "Nachtrag")
    doc.saveIncr()
    return path


@pytest.fixture
def engine(tmp_path):
    e = PdfEngine()
    e.open("s", str(leaky(tmp_path / "offerte.pdf")), str(tmp_path / "w"))
    yield e
    e.close("s")


def test_everything_is_found(engine):
    found = engine.share_check("s")
    assert dict(found["info"]) == {"author": "Anna Muster", "creator": "Word", "title": "Offerte"}
    assert found["xmp"] and found["javascript"] and not found["signed"]
    assert found["comments"] == 1  # the link is not a comment
    assert found["attachments"] == ["kalkulation.csv"]
    assert found["versions"] == 1 and found["marks"] == 0 and found["layers"] == 0
    assert found["personal"] == {"email": 1, "phone": 1}


def test_a_clean_copy_keeps_the_pages_and_drops_the_rest(engine, tmp_path):
    target = tmp_path / "offerte (bereinigt).pdf"
    left = engine.clean_copy("s", str(target), ["info", "comments", "attachments", "javascript"])
    assert not left["comments"] and not left["attachments"] and not left["javascript"]
    doc = pymupdf.open(target)
    assert doc.page_count == 2 and doc.version_count == 1
    assert "anna.muster@example.ch" in doc[0].get_text() and "Nachtrag" in doc[1].get_text()
    assert not (doc.metadata or {}).get("author") and not doc.get_xml_metadata().strip()
    assert doc.embfile_count() == 0 and [a.type[1] for a in doc[0].annots()] == []
    assert doc[0].get_links()[0]["uri"] == "https://example.ch"  # links stay
    raw = target.read_bytes()
    assert b"Marge" not in raw and b"JavaScript" not in raw and b"verhandelbar" not in raw
    # The open document and its file are as they were.
    assert engine.share_check("s")["comments"] == 1
    assert pymupdf.open(tmp_path / "offerte.pdf").embfile_count() == 1


def test_only_what_was_chosen_goes(engine, tmp_path):
    target = tmp_path / "nur-info.pdf"
    engine.clean_copy("s", str(target), ["info"])
    doc = pymupdf.open(target)
    assert doc.embfile_count() == 1 and len(list(doc[0].annots())) == 1
    assert not (doc.metadata or {}).get("author")


def test_never_over_the_original_and_never_past_marks(engine, tmp_path):
    with pytest.raises(PdfError) as refused:
        engine.clean_copy("s", str(tmp_path / "offerte.pdf"), ["info"])
    assert refused.value.code == "bad_target"
    with pytest.raises(PdfError):
        engine.clean_copy("s", str(tmp_path / "x.pdf"), [])
    engine.change("s", "edit", page=0, action="redact", args={"rects": [[72, 90, 300, 104]]})
    assert engine.share_check("s")["marks"] == 1
    with pytest.raises(PdfError) as refused:
        engine.clean_copy("s", str(tmp_path / "y.pdf"), ["comments"])
    assert refused.value.code == "marked"
    assert not (tmp_path / "y.pdf").exists()
