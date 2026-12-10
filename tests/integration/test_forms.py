"""Filling form fields; what is saved is opened again (A03)."""

import pymupdf
import pytest

from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.errors import PdfError


class Form:
    def __init__(self, path, work, password=None):
        self.engine, self.out = PdfEngine(), work / "out.pdf"
        self.engine.open("s", str(path), str(work / "w"), password)

    def field(self, name, nth=0, page=0):
        fields = self.engine.reading("s", page)["fields"]
        return [f for f in fields if f["name"] == name][nth]

    def fill(self, name, value, nth=0, page=0):
        args = {"xref": self.field(name, nth, page)["xref"], "value": value}
        return self.engine.change("s", "edit", page=page, action="field", args=args)

    def saved(self):
        self.engine.save("s", str(self.out), overwrite=True)
        return pymupdf.open(stream=self.out.read_bytes())

    def value(self, name, doc=None):
        doc = doc or self.saved()
        return [w.field_value for p in doc for w in p.widgets() if w.field_name == name]


@pytest.fixture
def form(fixtures, tmp_path):
    f = Form(fixtures / "form.pdf", tmp_path)
    yield f
    f.engine.close("s")


def ink(doc, rect, n=0):
    """Dark pixels inside a field."""
    x0, y0, x1, y1 = rect
    r = (x0 + 2, y0 + 2, x1 - 2, y1 - 2)
    pix = doc[n].get_pixmap(dpi=144, clip=r, colorspace="gray", alpha=False)
    return sum(v < 140 for v in pix.samples)


def test_lists_what_can_be_filled(form):
    fields = {f["name"]: f for f in form.engine.reading("s", 0)["fields"]}
    assert fields["Vorname und Name"]["kind"] == "text"
    assert fields["bemerkung"]["lines"] and fields["plz"]["max"] == 4
    assert fields["land"]["options"][0] == ("CH", "Schweiz") and fields["land"]["kind"] == "choice"
    assert fields["nummer"]["locked"] and fields["geheim"]["locked"]
    assert fields["total"]["computed"] and not fields["bemerkung"]["computed"]


@pytest.mark.parametrize("text", ["Muster", "Grüezi", "Łukasz Żak", "5 €", "Ελλάδα"])
def test_text_is_saved_and_visible(form, text):
    form.fill("Vorname und Name", text)
    doc = form.saved()
    assert form.value("name", doc) == [text, text]
    for n in (0, 1):
        rect = form.field("Vorname und Name", page=n)["rect"]
        assert ink(doc, rect, n) > 60, f"page {n}"
    assert "/Helv 0 Tf" in doc.xref_get_key(doc.pdf_catalog(), "AcroForm/DA")[1]


def test_both_pages_are_drawn_again(form):
    result = form.fill("Vorname und Name", "X")
    assert all(p["rev"] > 0 for p in result["pages"])


def test_several_lines(form):
    form.fill("bemerkung", "Eins\nZwei")
    assert form.value("bemerkung") == ["Eins\nZwei"]
    form.fill("Vorname und Name", "Eins\nZwei")
    assert form.value("name")[0] == "Eins Zwei"


def test_too_long(form):
    with pytest.raises(PdfError) as err:
        form.fill("plz", "80012")
    assert "4 Zeichen" in str(err.value)
    form.fill("plz", "8001")
    assert form.value("plz") == ["8001"]


def test_text_can_be_cleared(form):
    form.fill("bemerkung", "Etwas")
    form.fill("bemerkung", "")
    doc = form.saved()
    assert form.value("bemerkung", doc) == [""]
    assert ink(doc, form.field("bemerkung")["rect"]) == 0


def test_box(form):
    rect = form.field("news")["rect"]
    empty = ink(form.saved(), rect)
    form.fill("news", "Ja")
    doc = form.saved()
    assert form.value("news", doc) == ["Ja"] and ink(doc, rect) > empty
    form.fill("news", "")
    assert form.value("news") == ["Off"]


def test_only_one_of_the_buttons(form):
    form.fill("anrede", "Herr", nth=1)
    form.fill("anrede", "Divers", nth=2)
    doc = form.saved()
    assert form.value("anrede", doc) == ["Off", "Off", "Divers"]
    states = [
        doc.xref_get_key(w.xref, "AS")[1] for w in doc[0].widgets() if w.field_name == "anrede"
    ]
    assert states == ["/Off", "/Off", "/Divers"]


def test_choice_shows_the_name_but_stores_the_value(form):
    form.fill("land", "DE")
    doc = form.saved()
    assert form.value("land", doc) == ["DE"]
    assert form.field("land")["value"] == "DE"
    doc.bake(annots=False)
    assert "Deutschland" in doc[0].get_text()
    with pytest.raises(PdfError):
        form.fill("land", "FR")


def test_list_marks_the_row(form):
    form.fill("farbe", "Gelb")
    doc = form.saved()
    assert form.value("farbe", doc) == ["Gelb"]
    x0, y0, *_ = form.field("farbe")["rect"]
    pix = doc[0].get_pixmap()
    assert pix.pixel(int(x0) + 80, int(y0) + 22) != (255, 255, 255)
    doc.bake(annots=False)
    assert all(t in doc[0].get_text() for t in ("Rot", "Gelb", "Blau"))


@pytest.mark.parametrize("name", ["nummer", "geheim"])
def test_locked(form, name):
    with pytest.raises(PdfError):
        form.fill(name, "x")


def test_undo(form):
    form.fill("bemerkung", "Eins")
    form.engine.change("s", "undo")
    assert form.value("bemerkung") == [""]


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_turned_pages(form, turn):
    if turn:
        form.engine.change("s", "rotate", pages=[0], degrees=turn)
    form.fill("bemerkung", "Gedreht")
    form.fill("farbe", "Blau")
    doc = form.saved()
    assert form.value("bemerkung", doc) == ["Gedreht"]
    assert doc[0].rotation == turn
    doc.bake(annots=False)
    doc[0].set_rotation(0)
    assert "Gedreht" in doc[0].get_text() and "Blau" in doc[0].get_text()


def test_flatten(form):
    form.fill("Vorname und Name", "Muster")
    form.fill("news", "Ja")
    form.fill("land", "LI")
    before = form.saved()[0].get_pixmap().samples
    result = form.engine.change("s", "flatten")
    assert not result["form"]
    doc = form.saved()
    assert not any(p.first_widget for p in doc) and not doc.is_form_pdf
    assert "Muster" in doc[0].get_text() and "Liechtenstein" in doc[0].get_text()
    assert doc[0].get_pixmap().samples == before
    with pytest.raises(PdfError):
        form.engine.change("s", "flatten")
    assert form.engine.change("s", "undo")["form"]


def test_filling_may_be_allowed_where_editing_is_not(fixtures, tmp_path):
    file = tmp_path / "locked.pdf"
    doc = pymupdf.open(fixtures / "form.pdf")
    doc.save(file, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="besitz", user_pw="",
             permissions=pymupdf.PDF_PERM_FORM | pymupdf.PDF_PERM_PRINT)  # fmt: skip
    f = Form(file, tmp_path)
    f.fill("bemerkung", "Erlaubt")
    assert f.value("bemerkung") == ["Erlaubt"]
    with pytest.raises(PdfError):
        f.engine.change("s", "flatten")
    f.engine.close("s")


def test_scripts_are_never_run(form):
    form.fill("bemerkung", "x")
    doc = form.saved()
    assert form.value("total", doc) == [""]
    assert any(w.script_calc for w in doc[0].widgets())  # but they stay
