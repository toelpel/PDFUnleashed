"""Bookmarks and the list of comments."""

import pymupdf
import pytest

from pdfunleashed.infrastructure.pdf import annotations, rebuild
from pdfunleashed.infrastructure.pdf.document import PdfDocument


@pytest.fixture
def book(tmp_path):
    doc = pymupdf.open()
    for n in range(4):
        doc.new_page().insert_htmlbox(
            (60, 80, 500, 700),
            f"<h1>{n + 1} Kapitel</h1><p>{'Text mit vielen Wörtern. ' * 30}</p>"
            f"<h2>{n + 1}.1 Abschnitt</h2><p>{'Noch mehr Text. ' * 30}</p>",
        )
        doc[n].insert_text((60, 40), "Muster AG", fontsize=20)
    doc.set_toc([[1, "Eins", 1], [2, "Eins a", 2], [1, "Drei", 3]])
    doc.save(tmp_path / "a.pdf")
    d = PdfDocument.open(tmp_path / "a.pdf", tmp_path / "w", None)
    yield d
    d.close()


def titles(d):
    return [(e["level"], e["title"], e["page"]) for e in d.outline()]


def test_headings(book):
    found = rebuild.headings(book.doc)
    assert [(e["level"], e["title"], e["page"]) for e in found][:4] == [
        (1, "1 Kapitel", 0), (2, "1.1 Abschnitt", 0), (1, "2 Kapitel", 1), (2, "2.1 Abschnitt", 1),
    ]  # fmt: skip


def test_change_bookmarks(book):
    before = book.outline()
    entries = [{**e, "n": n} for n, e in enumerate(before)]
    entries[0]["title"] = "Anfang"
    entries.insert(1, {"level": 5, "title": "  Neu\nhier ", "page": 3, "y": 200.0})
    del entries[2]
    book.set_outline(entries)
    assert titles(book) == [(1, "Anfang", 0), (2, "Neu hier", 3), (1, "Drei", 2)]
    assert book.outline()[1]["y"] == pytest.approx(200, abs=1)
    book.undo()
    assert book.outline() == before
    book.redo()
    assert titles(book)[0][1] == "Anfang"
    book.set_outline([])
    assert titles(book) == []


def test_bookmarks_from_headings(book):
    found = rebuild.headings(book.doc)
    book.set_outline(found)
    assert titles(book) == [(e["level"], e["title"], e["page"]) for e in found]
    for a, b in zip(book.outline(), found, strict=True):
        assert a["y"] == pytest.approx(b["y"], abs=1)


def test_comments(book):
    doc = book.doc
    page = doc[1]
    page.insert_text((60, 600), "Wichtige Stelle im Text")
    page.add_highlight_annot(page.search_for("Wichtige Stelle")[0])
    annotations.add_note(page, 100, 50, "Bitte prüfen")
    annotations.add_note(doc[0], 100, 50, "Am Anfang")
    found = annotations.overview(doc)
    assert [(e["page"], e["kind"], e["about"], e["text"]) for e in found] == [
        (0, "Text", "", "Am Anfang"), (1, "Text", "", "Bitte prüfen"),
        (1, "Highlight", "Wichtige Stelle", ""),
    ]  # fmt: skip
