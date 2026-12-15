"""Archive copies (PDF/A): same pages, fonts embedded, colours fixed, nothing forbidden left."""

import io

import pymupdf
import pytest
from PIL import Image, ImageChops, ImageCms

from pdfunleashed.infrastructure.pdf import pdfa
from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.errors import PdfError


def picture(page):
    pix = page.get_pixmap(dpi=60)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def looks_the_same(a, b):
    """Up to rounding: the sRGB profile may move a colour by one step."""
    for x, y in zip(a, b, strict=True):
        extrema = ImageChops.difference(picture(x), picture(y)).getextrema()
        assert max(high for _low, high in extrema) <= 2


def office_file(path, attach=False):
    """Text in standard fonts that are not embedded, a script, a hidden note, a sound link."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Rechnung für Anna Muster", fontname="helv")
    page.insert_text((72, 130), "Total CHF 1'250.00", fontname="hebo")
    page.insert_text((72, 160), "Zahlbar in 30 Tagen", fontname="tiro")
    page.insert_text((72, 190), "4", fontname="zadb")
    page.draw_rect(pymupdf.Rect(72, 220, 200, 260), color=(1, 0, 0), fill=(0.9, 0.9, 1))
    page.add_text_annot((300, 300), "Bitte prüfen")
    hidden = page.add_text_annot((350, 300), "Ausgeblendet")
    hidden.set_flags(pymupdf.PDF_ANNOT_IS_HIDDEN)
    page.insert_link({"kind": pymupdf.LINK_LAUNCH, "from": pymupdf.Rect(72, 90, 200, 102),
                      "file": "rechner.exe"})  # fmt: skip
    doc.new_page().insert_text((72, 100), "Seite zwei", fontname="cour")
    doc.set_metadata({"title": "Rechnung", "author": "Anna Muster", "creator": "Writer",
                      "creationDate": "D:20250102030405+01'00'"})  # fmt: skip
    script = doc.get_new_xref()
    doc.update_object(script, "<</S/JavaScript/JS(app.alert(1))>>")
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"{script} 0 R")
    if attach:
        doc.embfile_add("daten.csv", b"a;b\n1;2\n", filename="daten.csv")
    doc.save(path)
    return path


@pytest.fixture
def engine(tmp_path):
    e = PdfEngine()
    e.open("s", str(office_file(tmp_path / "rechnung.pdf")), str(tmp_path / "w"))
    yield e
    e.close("s")


def test_what_would_change(engine):
    found = engine.archive("s")
    assert found["claim"] is None and found["part"] == 2 and not found["blockers"]
    changes = found["changes"]
    assert set(changes["fonts"]) == {"Helvetica", "Helvetica-Bold", "Times-Roman",
                                     "ZapfDingbats", "Courier"}  # fmt: skip
    assert changes["colours"] == 1 and changes["actions"] >= 2 and changes["hidden"] == 1


def test_archive_copy(engine, tmp_path):
    target = tmp_path / "rechnung (PDF-A).pdf"
    report = engine.archive_copy("s", str(target))
    assert report["part"] == 2
    assert target.read_bytes()[:8] == b"%PDF-1.7"
    original = pymupdf.open(tmp_path / "rechnung.pdf")
    doc = pymupdf.open(target)
    assert pdfa.claim(doc) == "2B" and pdfa.look(doc)["changes"] == {}
    assert doc[0].get_text() == original[0].get_text()
    assert doc[1].get_text() == "Seite zwei\n"
    looks_the_same(original, doc)
    # Every font is embedded, with the widths it is drawn with.
    for page in doc:
        for xref, ext, *_ in page.get_fonts():
            assert ext == "cff", xref
    # Colours: an sRGB output intent with a profile any colour engine reads.
    intent = int(doc.xref_get_key(doc.pdf_catalog(), "OutputIntents")[1].strip("[] ").split()[0])
    assert doc.xref_get_key(intent, "S") == ("name", "/GTS_PDFA1")
    profile = int(doc.xref_get_key(intent, "DestOutputProfile")[1].split()[0])
    icc = ImageCms.ImageCmsProfile(io.BytesIO(doc.xref_stream(profile)))
    assert "sRGB" in ImageCms.getProfileDescription(icc)
    # Metadata: Info and XMP agree; XMP is readable without decompressing.
    meta = doc.metadata
    assert meta["title"] == "Rechnung" and meta["producer"] == "PDF Unleashed"
    assert meta["creationDate"] == "D:20250102030405+01'00'"
    xmp = doc.get_xml_metadata()
    assert "<pdfaid:part>2</pdfaid:part>" in xmp and "2025-01-02T03:04:05+01:00" in xmp
    assert '<rdf:li xml:lang="x-default">Rechnung</rdf:li>' in xmp
    assert b"<pdfaid:part>2</pdfaid:part>" in target.read_bytes()
    # Nothing that runs or starts programs; the hidden note is gone, the visible one prints.
    raw = target.read_bytes()
    assert b"JavaScript" not in raw and b"/Launch" not in raw
    first = doc[0]
    annots = [(a.info["content"], a.flags) for a in first.annots()]
    assert len(annots) == 1 and annots[0][0] == "Bitte prüfen"
    assert annots[0][1] & pymupdf.PDF_ANNOT_IS_PRINT
    # The open document is as it was.
    assert engine.archive("s")["changes"]["fonts"]


def test_attachments_make_it_pdfa3(tmp_path):
    source = office_file(tmp_path / "mit anhang.pdf", attach=True)
    target = tmp_path / "archiv.pdf"
    e = PdfEngine()
    e.open("s", str(source), str(tmp_path / "w"))
    try:
        assert e.archive("s")["part"] == 3
        assert e.archive_copy("s", str(target))["part"] == 3
    finally:
        e.close("s")
    doc = pymupdf.open(target)
    assert pdfa.claim(doc) == "3B" and doc.embfile_get(0) == b"a;b\n1;2\n"
    spec = int(doc.xref_get_key(doc.pdf_catalog(), "AF")[1].strip("[] ").split()[0])
    assert doc.xref_get_key(spec, "AFRelationship") == ("name", "/Unspecified")
    assert doc.xref_get_key(spec, "EF/F/Subtype") == ("name", "/text/csv")
    assert (
        b"/Subtype /text#2Fcsv" in target.read_bytes()
        or b"/Subtype/text#2Fcsv" in target.read_bytes()
    )


def word_file(path, widths):
    """Arial bold, not embedded, as a TrueType font with its own widths."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Arial ohne Einbettung", fontname="hebo")
    font = next(x for x, *_ in page.get_fonts())
    doc.update_object(font, (
        "<< /Type /Font /Subtype /TrueType /BaseFont /Arial,Bold /Encoding /WinAnsiEncoding "
        f"/FirstChar 32 /LastChar 126 /Widths [{' '.join(map(str, widths))}] >>"
    ))  # fmt: skip
    doc.save(path)
    return path


def test_arial_gets_the_standard_font_with_the_same_widths(tmp_path):
    bold = pymupdf.Font("hebo")
    widths = [round(bold.glyph_advance(c) * 1000) for c in range(32, 127)]
    source = word_file(tmp_path / "word.pdf", widths)
    target = tmp_path / "archiv.pdf"
    e = PdfEngine()
    e.open("s", str(source), str(tmp_path / "w"))
    try:
        assert e.archive("s")["changes"]["fonts"] == ["Arial,Bold"]
        e.archive_copy("s", str(target))
    finally:
        e.close("s")
    doc = pymupdf.open(target)
    _xref, ext, kind, *_ = doc[0].get_fonts()[0]
    assert (ext, kind) == ("cff", "Type1")
    assert doc[0].get_text() == "Arial ohne Einbettung\n"
    looks_the_same(pymupdf.open(source), doc)


def test_fonts_with_other_widths_are_not_swapped(tmp_path):
    source = word_file(tmp_path / "word.pdf", [500] * 95)
    e = PdfEngine()
    e.open("s", str(source), str(tmp_path / "w"))
    try:
        assert e.archive("s")["blockers"] == {"fonts": ["Arial,Bold"]}
        with pytest.raises(PdfError):
            e.archive_copy("s", str(tmp_path / "archiv.pdf"))
    finally:
        e.close("s")
    assert not (tmp_path / "archiv.pdf").exists()


def test_what_stops_an_archive_copy(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_rect(pymupdf.Rect(72, 72, 200, 200), fill=(0, 0.5, 1, 0))  # CMYK
    page.insert_text((72, 300), "Text")
    font = page.get_fonts()[0][0]
    doc.update_object(font, "<< /Type /Font /Subtype /TrueType /BaseFont /Verdana >>")
    doc.save(tmp_path / "druck.pdf")
    found = pdfa.look(pymupdf.open(tmp_path / "druck.pdf"))
    assert found["blockers"] == {"cmyk": 1, "fonts": ["Verdana"]}

    doc = pymupdf.open(tmp_path / "druck.pdf")
    doc.save(tmp_path / "geheim.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x",
             owner_pw="y")  # fmt: skip
    locked = pymupdf.open(tmp_path / "geheim.pdf")
    locked.authenticate("x")
    assert "encrypted" in pdfa.look(locked)["blockers"]


def test_the_colour_profile():
    data = pdfa.srgb_profile()
    profile = ImageCms.ImageCmsProfile(io.BytesIO(data))
    srgb = ImageCms.createProfile("sRGB")
    move = ImageCms.buildTransform(profile, srgb, "RGB", "RGB")
    for colour in [(255, 0, 0), (0, 128, 0), (20, 40, 200), (128, 128, 128), (255, 255, 255)]:
        out = ImageCms.applyTransform(Image.new("RGB", (1, 1), colour), move).getpixel((0, 0))
        assert all(abs(a - b) <= 2 for a, b in zip(out, colour, strict=True)), (colour, out)


@pytest.mark.parametrize(("name", "code"), [
    ("Helvetica", "helv"), ("Arial,Bold", "hebo"), ("ABCDEF+Arial-BoldItalicMT", "hebi"),
    ("TimesNewRomanPSMT", "tiro"), ("Times-BoldItalic", "tibi"), ("CourierNew,Italic", "coit"),
    ("ZapfDingbats", "zadb"), ("Symbol", "symb"), ("ArialNarrow", None), ("Verdana", None),
])  # fmt: skip
def test_standard_fonts(name, code):
    assert pdfa.standard_font(name) == code


def test_forms_stay_fillable_and_drawn(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    for kind, name, rect, value in [
        (pymupdf.PDF_WIDGET_TYPE_TEXT, "name", (72, 72, 300, 92), "Anna"),
        (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, "ok", (72, 120, 90, 138), True),
    ]:
        widget = pymupdf.Widget()
        widget.field_type, widget.field_name, widget.rect = kind, name, pymupdf.Rect(rect)
        widget.field_value = value
        page.add_widget(widget)
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm/NeedAppearances", "true")
    doc.save(tmp_path / "formular.pdf")
    e = PdfEngine()
    e.open("s", str(tmp_path / "formular.pdf"), str(tmp_path / "w"))
    try:
        assert e.archive("s")["changes"]["form"] == 1
        e.archive_copy("s", str(tmp_path / "archiv.pdf"))
    finally:
        e.close("s")
    copy = pymupdf.open(tmp_path / "archiv.pdf")
    assert {w.field_name: w.field_value for w in copy[0].widgets()} == {"name": "Anna", "ok": "Yes"}
    assert copy.xref_get_key(copy.pdf_catalog(), "AcroForm/NeedAppearances")[0] == "null"
    looks_the_same(pymupdf.open(tmp_path / "formular.pdf"), copy)


def test_colour_spaces_only_listed_do_not_count(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Nur RGB")
    resources = int(doc.xref_get_key(page.xref, "Resources")[1].split()[0])
    doc.xref_set_key(resources, "ColorSpace", "<< /CSpcmyk /DeviceCMYK /CSp /DeviceRGB >>")
    assert "cmyk" not in pdfa.look(doc)["blockers"]
    doc.update_stream(page.get_contents()[0], b"/CSpcmyk cs 0 0 0 1 sc 72 72 50 50 re f")
    assert pdfa.look(doc)["blockers"] == {"cmyk": 1}


def test_text_in_a_font_the_resources_do_not_name_stops_the_copy(tmp_path):
    """Viewers draw it in a font of their own; there is nothing in the file to embed."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Mit Schrift")
    assert "fonts" not in pdfa.look(doc)["blockers"]
    doc.update_stream(page.get_contents()[0], b"BT /F9 12 Tf 72 700 Td (Ohne) Tj ET")
    assert pdfa.look(doc)["blockers"] == {"fonts": ["F9"]}

    form = pymupdf.open()
    form_page = form.new_page()
    form_page.show_pdf_page(form_page.rect, doc, 0)
    assert pdfa.look(form)["blockers"] == {"fonts": ["F9"]}


def test_trapped_is_left_out(tmp_path):
    """veraPDF does not count pdf:Trapped among the PDF/A-2 properties."""
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), "Druck")
    doc.set_metadata({"trapped": "False", "title": "Druck"})
    doc.save(tmp_path / "druck.pdf")
    e = PdfEngine()
    e.open("s", str(tmp_path / "druck.pdf"), str(tmp_path / "w"))
    try:
        e.archive_copy("s", str(tmp_path / "archiv.pdf"))
    finally:
        e.close("s")
    copy = pymupdf.open(tmp_path / "archiv.pdf")
    info = int(copy.xref_get_key(-1, "Info")[1].split()[0])
    assert copy.xref_get_key(info, "Trapped")[0] == "null"
    assert "Trapped" not in copy.get_xml_metadata()
    assert copy.metadata["title"] == "Druck"
