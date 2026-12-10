"""Word files made from PDFs."""

import zipfile
from xml.etree import ElementTree

import pymupdf
import pytest
from test_rebuild import SENTENCE, html

from pdfunleashed.infrastructure.pdf import rebuild, word
from pdfunleashed.infrastructure.pdf.errors import PdfError

W = f"{{{word._W}}}"


def made(doc, tmp_path, pages=None):
    out = tmp_path / "neu.docx"
    pages = list(range(doc.page_count)) if pages is None else pages
    report = word.make(pymupdf.open(stream=doc.tobytes()), out, pages)
    with zipfile.ZipFile(out) as z:
        assert z.testzip() is None
        trees = {n: ElementTree.fromstring(z.read(n)) for n in z.namelist()
                 if n.endswith((".xml", ".rels"))}  # fmt: skip
        return trees, set(z.namelist()), report


def paragraphs(trees):
    out = []
    for p in trees["word/document.xml"].iter(f"{W}p"):
        style = p.find(f"{W}pPr/{W}pStyle")
        out.append((style.get(f"{W}val") if style is not None else "",
                    "".join(t.text or "" for t in p.iter(f"{W}t"))))  # fmt: skip
    return out


def test_text(tmp_path):
    body = (f"<h1>Bericht &amp; Plan</h1><p>{SENTENCE * 3}</p><ul><li>Eins</li><li>Zwei</li></ul>"
            "<p>Ein <b>fettes</b> und <i>schräges</i> Wort.</p>")  # fmt: skip
    doc = html(body)
    doc.set_metadata({"title": "Plan <1>"})
    trees, _names, _ = made(doc, tmp_path)
    found = paragraphs(trees)
    assert ("Heading1", "Bericht & Plan") in found
    assert ("ListParagraph", "Eins") in found and ("ListParagraph", "Zwei") in found
    assert any(t.strip() == (SENTENCE * 3).strip() for _, t in found)
    bold = [
        "".join(t.text for t in r.iter(f"{W}t"))
        for r in trees["word/document.xml"].iter(f"{W}r")
        if r.find(f"{W}rPr/{W}b") is not None and r.find(f"{W}rPr/{W}b").get(f"{W}val") != "0"
    ]
    assert "fettes" in bold
    title = next(iter(trees["docProps/core.xml"]))
    assert title.text == "Plan <1>"


def test_nothing_is_lost(tmp_path):
    doc = html(f"<p>{SENTENCE * 40}</p>", "<h2>Zwei</h2><p>Schluss</p>")
    made(doc, tmp_path)
    wanted = rebuild._letters("".join(p.get_text() for p in doc))
    assert word.words(tmp_path / "neu.docx") == wanted
    made(doc, tmp_path, [1])
    assert word.words(tmp_path / "neu.docx") == rebuild._letters("ZweiSchluss")


def test_headers_and_footers(tmp_path):
    doc = pymupdf.open()
    for n in range(4):
        page = doc.new_page()
        page.insert_text((60, 40), "Muster AG")
        page.insert_text((250, 810), f"Seite {n + 1} von 4")
        page.insert_text((60, 300), f"Inhalt {'abcd'[n]}")
    trees, _, _ = made(doc, tmp_path)
    assert [t for _, t in paragraphs(trees)] == [f"Inhalt {c}" for c in "abcd"]
    header = "".join(t.text for t in trees["word/header1.xml"].iter(f"{W}t"))
    assert header == "Muster AG"
    footer = trees["word/footer1.xml"]
    assert "".join(t.text or "" for t in footer.iter(f"{W}t")) == "Seite 1 von 4"
    fields = [x.get(f"{W}instr").strip() for x in footer.iter(f"{W}fldSimple")]
    assert fields == ["PAGE", "NUMPAGES"]


def test_tables_pictures_links(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 60), "Preisliste vom Laden")
    for r, row in enumerate((("Artikel", "Preis"), ("Brot", "3.20"), ("Milch", "1.90"))):
        for c, text in enumerate(row):
            page.draw_rect((60 + 150 * c, 100 + 22 * r, 210 + 150 * c, 122 + 22 * r))
            page.insert_text((66 + 150 * c, 115 + 22 * r), text)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 40), False)
    pix.set_rect(pix.irect, (200, 30, 30))
    page.insert_image((60, 300, 210, 400), pixmap=pix)
    page.insert_text((60, 450), "Zur Webseite")
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(58, 436, 140, 456),
                      "uri": "https://example.com/?a=1&b=2"})  # fmt: skip
    trees, names, _ = made(doc, tmp_path)
    body = trees["word/document.xml"]
    table = [["".join(t.text or "" for t in c.iter(f"{W}t")) for c in r.iter(f"{W}tc")]
             for r in body.iter(f"{W}tr")]  # fmt: skip
    assert table == [["Artikel", "Preis"], ["Brot", "3.20"], ["Milch", "1.90"]]
    media = [n for n in names if n.startswith("word/media/")]
    targets = {r.get("Target") for r in trees["word/_rels/document.xml.rels"]}
    assert len(media) == 1 and media[0].removeprefix("word/") in targets
    assert "https://example.com/?a=1&b=2" in targets


def test_not_possible(tmp_path):
    doc = pymupdf.open()
    doc.new_page()
    with pytest.raises(PdfError, match="keinen Text"):
        made(doc, tmp_path)
    doc = html("<p>Geheim</p>")
    doc[0].add_redact_annot((60, 80, 200, 120))
    with pytest.raises(PdfError, match="Schwärzen"):
        made(doc, tmp_path)
