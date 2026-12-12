"""Searching whole files, also those that are not open."""

import shutil

import pymupdf

from pdfunleashed.infrastructure.pdf.engine import PdfEngine


def test_hits_with_text_around_them(fixtures, tmp_path):
    engine = PdfEngine()
    found = engine.search_file("Kapitel 7", path=str(fixtures / "outline_50_pages.pdf"))
    assert [h["page"] for h in found["hits"]] == [6]
    hit = found["hits"][0]
    assert hit["match"] == "Kapitel 7" and hit["after"].startswith("Der Ausbau")
    assert found["pages"] == 50 and not found["no_text"]
    many = engine.search_file("erneuerbarer", path=str(fixtures / "outline_50_pages.pdf"))
    assert len(many["hits"]) == 50 and many["more"]


def test_case_and_whole_words(fixtures):
    engine = PdfEngine()
    path = str(fixtures / "outline_50_pages.pdf")
    assert engine.search_file("kapitel 7", path=path)["hits"]
    assert not engine.search_file("kapitel 7", case=True, path=path)["hits"]
    assert not engine.search_file("Kapit", words=True, path=path)["hits"]


def test_scans_locked_and_broken_files_are_reported(fixtures, tmp_path):
    engine = PdfEngine()
    assert engine.search_file("Brief", path=str(fixtures / "scan_page.pdf"))["no_text"]
    assert engine.search_file("x", path=str(fixtures / "encrypted.pdf"))["locked"]
    assert engine.search_file("x", path=str(fixtures / "not_a_pdf.pdf"))["unreadable"]
    assert engine.search_file("x", path=str(tmp_path / "fehlt.pdf"))["unreadable"]


def test_an_open_document_is_searched_as_it_is_now(fixtures, tmp_path):
    engine = PdfEngine()
    path = tmp_path / "offen.pdf"
    shutil.copyfile(fixtures / "base14_text.pdf", path)
    engine.open("s", str(path), str(tmp_path / "work"))
    engine.change("s", "blank", at=0, width=595, height=842, count=1)
    found = engine.search_file("Rechnung", session="s")
    assert [h["page"] for h in found["hits"]] == [1]  # moved by the new first page
    with pymupdf.open(path) as doc:  # the file itself is untouched
        assert doc.page_count == 1
    engine.close("s")
