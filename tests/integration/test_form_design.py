"""Form fields drawn, changed and removed by hand; saved and opened again."""

import pymupdf
import pytest
from test_forms import Form, ink

from pdfunleashed.infrastructure.pdf.errors import PdfError


def open_form(fixtures, tmp_path, name):
    return Form(fixtures / f"{name}.pdf", tmp_path)


@pytest.fixture
def flat(fixtures, tmp_path):
    f = open_form(fixtures, tmp_path, "flat_form")
    yield f
    f.engine.close("s")


def edit(f, action, page=0, **args):
    return f.engine.change("s", "edit", page=page, action=action, args=args)["made"]


def widgets(doc, n=0):
    page = doc[n]
    return {w.field_name: w for w in page.widgets()}, page


def test_draw_each_kind_and_fill_it(flat):
    before = flat.saved()[0].get_pixmap().samples
    text = edit(flat, "field_add", kind="text", rect=[100, 128, 400, 142])  # on the name line
    lines = edit(flat, "field_add", kind="lines", rect=[60, 600, 500, 680])
    check = edit(flat, "field_add", kind="check", rect=[500, 60, 512, 72])
    choice = edit(flat, "field_add", kind="choice", rect=[300, 700, 450, 718])
    assert flat.engine.change("s", "undo")["undo"] == "Formularfeld hinzufügen"
    flat.engine.change("s", "redo")
    names = [f["field"] for f in choice["fields"]]
    assert names[0] == "Name"  # named after the label beside it
    assert names[1:] == ["Textfeld 1", "Kästchen 1", "Auswahl 1"]
    assert {text["xref"], lines["xref"], check["xref"], choice["xref"]} == {
        f["xref"] for f in choice["fields"]
    }
    flat.fill("Name", "Müller")
    flat.fill("Textfeld 1", "Erste Zeile\nZweite Zeile")
    flat.fill("Kästchen 1", flat.field("Kästchen 1")["on"])
    flat.fill("Auswahl 1", "Auswahl 2")
    doc = flat.saved()
    found, page = widgets(doc)
    assert [w.field_type_string for w in found.values()] == ["Text", "Text", "CheckBox", "ComboBox"]
    assert found["Textfeld 1"].field_flags & (1 << 12)  # several lines
    assert found["Name"].field_value == "Müller"
    assert found["Auswahl 1"].field_value == "Auswahl 2"
    assert found["Kästchen 1"].field_value not in ("", "Off", False)
    assert "Zweite Zeile" in page.get_text()
    assert ink(doc, found["Kästchen 1"].rect) > 0
    assert page.get_pixmap().samples != before


def test_move_resize_and_change_what_a_field_is(flat):
    made = edit(flat, "field_add", kind="text", rect=[100, 300, 250, 318])
    xref = made["xref"]
    edit(flat, "field_change", xref=xref, rect=[120, 320, 320, 340])
    values = {"name": "Telefon", "tip": "Ihre Telefonnummer", "required": True, "max": 13,
              "size": 11}  # fmt: skip
    made = edit(flat, "field_change", xref=xref, values=values)
    (field,) = [f for f in made["fields"] if f["xref"] == xref]
    assert field["field"] == "Telefon" and field["tip"] == "Ihre Telefonnummer"
    assert field["required"] and field["max"] == 13 and field["size"] == 11
    choice = edit(flat, "field_add", kind="choice", rect=[100, 400, 250, 418])["xref"]
    edit(flat, "field_change", xref=choice, values={"options": ["Bern", "Zürich", " ", "Basel"],
                                                     "free": True, "name": "Ort"})  # fmt: skip
    doc = flat.saved()
    found, _ = widgets(doc)
    tel = found["Telefon"]
    assert tuple(round(v) for v in tel.rect) == (120, 320, 320, 340)
    assert tel.field_label == "Ihre Telefonnummer" and tel.field_flags & 2
    assert tel.text_maxlen == 13
    assert found["Ort"].choice_values == ["Bern", "Zürich", "Basel"]
    assert found["Ort"].field_flags & (1 << 18)  # one's own entry is allowed
    # Undo steps back one change at a time.
    flat.engine.change("s", "undo")
    flat.engine.change("s", "undo")
    assert "Ort" not in widgets(flat.saved())[0]


def test_remove_a_field(flat):
    a = edit(flat, "field_add", kind="text", rect=[100, 300, 250, 318])["xref"]
    edit(flat, "field_add", kind="check", rect=[100, 400, 112, 412])
    left = edit(flat, "field_remove", xref=a)["fields"]
    assert [f["field"] for f in left] == ["Kästchen 1"]
    doc = flat.saved()
    assert list(widgets(doc)[0]) == ["Kästchen 1"]
    acro = doc.pdf_catalog()
    fields = doc.xref_get_key(acro, "AcroForm/Fields")[1]
    assert str(a) + " 0 R" not in fields  # gone from the list of fields too
    flat.engine.change("s", "undo")
    assert len(widgets(flat.saved())[0]) == 2


def test_names_stay_unique_and_sensible(flat):
    a = edit(flat, "field_add", kind="text", rect=[100, 300, 250, 318])["xref"]
    b = edit(flat, "field_add", kind="text", rect=[100, 400, 250, 418])["xref"]
    edit(flat, "field_change", xref=a, values={"name": "Ort"})
    for values in ({"name": "Ort"}, {"name": "  "}, {"colour": "red"}):
        with pytest.raises(PdfError):
            edit(flat, "field_change", xref=b, values=values)
    edit(flat, "field_change", xref=b, values={"name": "Ort.Zusatz"})
    assert "Ort Zusatz" in widgets(flat.saved())[0]  # a dot would make it part of «Ort»
    with pytest.raises(PdfError):
        edit(flat, "field_add", kind="text", rect=[100, 300, 102, 302])
    with pytest.raises(PdfError):
        edit(flat, "field_add", kind="button", rect=[100, 300, 200, 320])


@pytest.mark.parametrize("name", ["rotated_page_90", "rotated_page_270", "cropbox_offset"])
def test_fields_read_upright_on_turned_and_cropped_pages(fixtures, tmp_path, name):
    f = open_form(fixtures, tmp_path, name)
    rect = [100, 100, 124, 300] if "rotated" in name else [100, 100, 300, 124]
    xref = edit(f, "field_add", kind="text", rect=rect)["xref"]
    f.engine.change("s", "edit", page=0, action="field", args={"xref": xref, "value": "Hallo"})
    doc = f.saved()
    page = doc[0]
    if page.rotation:
        assert doc.xref_get_key(xref, "MK/R")[1] == str(page.rotation)
    # The text runs along the screen: its line box is wider than high once turned.
    lines = [
        line for b in page.get_text("dict")["blocks"] for line in b.get("lines", ())
        if line["spans"][0]["text"] == "Hallo"
    ]  # fmt: skip
    assert len(lines) == 1
    shown = pymupdf.Rect(lines[0]["bbox"]) * page.rotation_matrix
    shown.normalize()
    assert shown.width > shown.height
    f.engine.close("s")


def test_existing_fields_of_a_group_keep_their_name(fixtures, tmp_path):
    f = open_form(fixtures, tmp_path, "form")
    shared = [x for x in f.engine.reading("s", 0)["fields"] if x["shared"]]
    assert shared, "the form fixture has radio buttons of one group"
    with pytest.raises(PdfError):
        edit(f, "field_change", xref=shared[0]["xref"], values={"name": "Anders"})
    x0, y0, x1, y1 = shared[0]["rect"]
    edit(f, "field_change", xref=shared[0]["xref"], rect=[x0 + 5, y0, x1 + 5, y1])
    f.engine.close("s")
