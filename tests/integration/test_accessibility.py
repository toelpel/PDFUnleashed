"""Checking a PDF for screen readers, and putting right title, language, descriptions, tab order."""

import contextlib

import pymupdf
import pytest

from pdfunleashed.infrastructure.pdf import accessibility
from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.errors import PdfError

TEXT = ("Die Mitglieder haben an der Versammlung über die Zukunft und die Finanzen der "
        "Genossenschaft beraten, und sie ist mit dem Ergebnis zufrieden. Der Vorstand dankt "
        "allen für die Arbeit, die sie für die Genossenschaft geleistet haben.")  # fmt: skip


def tagged(path, *, alt=None, rotate=0, marked=True, mcr=False):
    """A tagged page: a heading, text, a link and one figure under its own tag name «Bild»."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Jahresbericht der Genossenschaft", fontsize=20)
    page.insert_textbox(pymupdf.Rect(72, 100, 520, 200), TEXT, fontsize=10)
    xref = page.get_contents()[0]
    figure = b"/Figure <</MCID 0>> BDC q 100 0 0 50 72 500 cm 0 0 1 rg 0 0 1 1 re f Q EMC"
    doc.update_stream(xref, doc.xref_stream(xref) + b"\n" + figure + b"\n")
    root, top, fig = doc.get_new_xref(), doc.get_new_xref(), doc.get_new_xref()
    doc.update_object(root, f"<</Type/StructTreeRoot/K {top} 0 R/RoleMap<</Bild/Figure>>>>")
    doc.update_object(top, f"<</Type/StructElem/S/Document/P {root} 0 R/K[{fig} 0 R]>>")
    kids = "0"
    if mcr:  # the content as a marked-content reference of its own
        ref = doc.get_new_xref()
        doc.update_object(ref, f"<</Type/MCR/Pg {page.xref} 0 R/MCID 0>>")
        kids = f"[{ref} 0 R]"
    described = f"/Alt({alt})" if alt else ""
    page_of = "" if mcr else f"/Pg {page.xref} 0 R"
    doc.update_object(fig, f"<</Type/StructElem/S/Bild/P {top} 0 R{page_of}/K {kids}{described}>>")
    cat = doc.pdf_catalog()
    doc.xref_set_key(cat, "StructTreeRoot", f"{root} 0 R")
    if marked:
        doc.xref_set_key(cat, "MarkInfo", "<</Marked true>>")
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 60, 200, 80),
                      "uri": "https://example.org"})  # fmt: skip
    page.set_rotation(rotate)
    doc.save(path)
    return path


def plain(path):
    """No tags; a scanned page; a form field without description; protected with a password."""
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), TEXT[:60])
    scan = doc.new_page()
    picture = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 280), False)
    picture.clear_with(200)
    scan.insert_image(scan.rect, pixmap=picture)
    widget = pymupdf.Widget()
    widget.field_name, widget.field_type = "f1", pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.rect = pymupdf.Rect(72, 200, 300, 220)
    doc[0].add_widget(widget)
    doc.save(path)
    return path


@pytest.fixture
def engine():
    e = PdfEngine()
    yield e
    with contextlib.suppress(PdfError):
        e.close("s")


def test_a_tagged_document_with_an_undescribed_figure(engine, tmp_path):
    engine.open("s", str(tagged(tmp_path / "a.pdf")), str(tmp_path / "w"))
    found = engine.accessibility("s")
    assert found["tagged"] and found["structure"]
    assert (found["title"], found["language"], found["shows_title"]) == ("", "", False)
    assert found["suggested_title"] == "Jahresbericht der Genossenschaft"
    assert found["suggested_language"] == "de-CH"
    (figure,) = found["figures"]  # found under its own tag name through the role map
    assert figure["page"] == 0 and figure["alt"] == ""
    assert figure["rect"] == [72.0, 292.0, 172.0, 342.0]  # where it is drawn, from the top
    assert found["tabs"] == [0] and found["scanned"] == [] and not found["blocked"]


def test_put_right_saved_reopened_and_undone(engine, tmp_path):
    engine.open("s", str(tagged(tmp_path / "a.pdf")), str(tmp_path / "w"))
    xref = engine.accessibility("s")["figures"][0]["xref"]
    wanted = {"title": "Jahresbericht  2026", "language": "de-CH",
              "alt": {str(xref): "Blaues Rechteck für die Grösse"}, "tabs": True}  # fmt: skip
    engine.change("s", "accessible", wanted=wanted)
    out = tmp_path / "out.pdf"
    engine.save("s", str(out), overwrite=True)
    doc = pymupdf.open(out)
    again = accessibility.look(doc)
    assert (again["title"], again["language"], again["shows_title"]) == (
        "Jahresbericht 2026", "de-CH", True,
    )  # fmt: skip
    assert again["figures"][0]["alt"] == "Blaues Rechteck für die Grösse"
    assert (
        again["tabs"] == [] and doc[0].get_text() == pymupdf.open(tmp_path / "a.pdf")[0].get_text()
    )
    engine.change("s", "undo")
    assert engine.accessibility("s")["figures"][0]["alt"] == ""


def test_figures_on_turned_pages_and_through_references(tmp_path):
    turned = accessibility.look(pymupdf.open(tagged(tmp_path / "t.pdf", rotate=90)))
    assert turned["figures"][0]["rect"] == [500.0, 72.0, 550.0, 172.0]
    referenced = accessibility.look(pymupdf.open(tagged(tmp_path / "r.pdf", mcr=True)))
    assert referenced["figures"][0]["page"] == 0
    assert referenced["figures"][0]["rect"] == [72.0, 292.0, 172.0, 342.0]
    described = accessibility.look(pymupdf.open(tagged(tmp_path / "d.pdf", alt="Logo")))
    assert described["figures"][0]["alt"] == "Logo"


def test_tags_not_marked_as_such(tmp_path):
    doc = pymupdf.open(tagged(tmp_path / "m.pdf", marked=False))
    found = accessibility.look(doc)
    assert found["structure"] and not found["tagged"]
    accessibility.fix(doc, {"marked": True})
    assert accessibility.look(doc)["tagged"]


def test_untagged_scanned_and_unnamed_fields(engine, tmp_path):
    engine.open("s", str(plain(tmp_path / "p.pdf")), str(tmp_path / "w"))
    found = engine.accessibility("s")
    assert not found["tagged"] and not found["structure"] and found["figures"] == []
    assert found["scanned"] == [1]
    assert (found["fields"], found["unnamed_fields"]) == (1, 1)
    assert found["tabs"] == []  # without tags there is no structure to follow
    with pytest.raises(PdfError):
        accessibility.fix(pymupdf.open(tmp_path / "p.pdf"), {"marked": True})


def test_password_that_shuts_out_screen_readers(tmp_path):
    path = tmp_path / "locked.pdf"
    doc = pymupdf.open(tagged(tmp_path / "a.pdf"))
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="",
             permissions=pymupdf.PDF_PERM_PRINT)  # fmt: skip
    assert accessibility.look(pymupdf.open(path))["blocked"]
    doc.save(tmp_path / "open.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o",
             user_pw="", permissions=pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_ACCESSIBILITY)  # fmt: skip
    assert not accessibility.look(pymupdf.open(tmp_path / "open.pdf"))["blocked"]


@pytest.mark.parametrize("wanted", [{"title": "  "}, {"language": "Deutsch!"},
                                    {"alt": {"99999": "x"}}])  # fmt: skip
def test_bad_wishes_change_nothing(engine, tmp_path, wanted):
    engine.open("s", str(tagged(tmp_path / "a.pdf")), str(tmp_path / "w"))
    with pytest.raises(PdfError):
        engine.change("s", "accessible", wanted=wanted)
    assert engine.accessibility("s")["title"] == "" and not engine._doc("s").describe()["undo"]


def test_garbled_text_and_languages():
    assert accessibility._garbled("�" * 30 + "abc")
    assert not accessibility._garbled("Ein ganz gewöhnlicher Satz mit Wörtern.")
    doc = pymupdf.open()
    doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 800), "The board and the members "
                                  "of the club met to talk about the future, and this is what "
                                  "they decided for the year that is to come with you.")  # fmt: skip
    assert accessibility._suggested_language(doc) == "en-GB"
    assert accessibility._suggested_language(pymupdf.open()) == ""
