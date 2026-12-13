"""Form fields made from the empty places of a form as printed; saved and opened again."""

import pymupdf
import pytest
from test_forms import Form, ink

from pdfunleashed.infrastructure.pdf.errors import PdfError


@pytest.fixture
def flat(fixtures, tmp_path):
    f = Form(fixtures / "flat_form.pdf", tmp_path)
    yield f
    f.engine.close("s")


def test_fields_are_named_after_their_labels(flat):
    before = flat.saved()[0].get_pixmap().samples
    result = flat.engine.change("s", "make_form")
    assert result["form"] and result["made"]["fields"] == 5 and result["made"]["pages"] == [0]
    doc = flat.saved()
    widgets = list(doc[0].widgets())
    assert [(w.field_name, w.field_type_string) for w in widgets] == [
        ("Name", "Text"), ("Strasse", "Text"), ("Ich fahre mit", "CheckBox"),
        ("Ich brauche ein Velo", "CheckBox"), ("Bemerkungen", "Text"),
    ]  # fmt: skip
    assert all(w.field_label == w.field_name for w in widgets)  # for screen readers
    assert doc[0].get_pixmap().samples == before  # empty fields change nothing that is seen


def test_the_new_fields_can_be_filled_and_stay_filled(flat):
    flat.engine.change("s", "make_form")
    flat.fill("Name", "Müller-Lüdenscheid")
    flat.fill("Ich brauche ein Velo", flat.field("Ich brauche ein Velo")["on"])
    doc = flat.saved()
    assert flat.value("Name", doc) == ["Müller-Lüdenscheid"]
    assert flat.value("Ich brauche ein Velo", doc) not in ([""], ["Off"], [False])
    assert "Müller-Lüdenscheid" in doc[0].get_text()
    box = next(w for w in doc[0].widgets() if w.field_name == "Ich brauche ein Velo")
    assert ink(doc, box.rect) > 0  # the tick is drawn


def test_undo_takes_the_fields_away(flat):
    flat.engine.change("s", "make_form")
    assert not flat.engine.change("s", "undo")["form"]
    assert not flat.saved()[0].first_widget


def test_pages_that_already_have_fields_are_left_alone(fixtures, tmp_path):
    f = Form(fixtures / "form.pdf", tmp_path)
    with pytest.raises(PdfError):
        f.engine.change("s", "make_form")
    f.engine.close("s")


def test_a_page_of_text_has_nothing_to_make(fixtures, tmp_path):
    f = Form(fixtures / "base14_text.pdf", tmp_path)
    with pytest.raises(PdfError) as caught:
        f.engine.change("s", "make_form")
    assert caught.value.code == "nothing"
    f.engine.close("s")


def test_pages_turned_sideways_are_left_out(fixtures, tmp_path):
    file = tmp_path / "turned.pdf"
    doc = pymupdf.open(fixtures / "flat_form.pdf")
    doc[0].set_rotation(90)
    doc.save(file)
    f = Form(file, tmp_path)
    with pytest.raises(PdfError) as caught:
        f.engine.change("s", "make_form")
    assert caught.value.code == "unsupported"
    f.engine.close("s")


def test_names_stay_unique(fixtures, tmp_path):
    file = tmp_path / "two.pdf"
    doc = pymupdf.open(fixtures / "flat_form.pdf")
    doc.insert_pdf(pymupdf.open(fixtures / "flat_form.pdf"))
    doc.save(file)
    f = Form(file, tmp_path)
    assert f.engine.change("s", "make_form")["made"]["fields"] == 10
    names = [w.field_name for p in f.saved() for w in p.widgets()]
    assert len(set(names)) == 10 and "Name 2" in names
    f.engine.close("s")
