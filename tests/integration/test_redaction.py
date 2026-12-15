"""The security gate of A02: what is blacked out must be gone from the file."""

import contextlib
import io
import re
import zlib

import pymupdf
import pytest
from build_fixtures import HELV, _raw
from PIL import Image, ImageDraw

from pdfunleashed.infrastructure.pdf import redaction
from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.errors import PdfError

AREA = pymupdf.Rect(90, 90, 250, 200)
SECRET = "GEHEIM"


def blank():
    doc = pymupdf.open()
    return doc, doc.new_page(width=595, height=842)


def raw(doc) -> bytes:
    """Everything in the file, unpacked."""
    out = b""
    for xref in range(1, doc.xref_length()):
        out += doc.xref_object(xref).encode("utf-8", "replace")
        if doc.xref_is_stream(xref):
            out += doc.xref_stream(xref) or b""
    return out


@pytest.fixture
def engine(tmp_path):
    made = []

    def go(doc, **save):
        e, n = PdfEngine(), len(made)
        file = tmp_path / f"in{n}.pdf"
        doc.save(file, **save)
        e.open("s", str(file), str(tmp_path / f"w{n}"), save.get("owner_pw"))
        made.append(e)
        return e

    yield go
    for e in made:
        e.close("s")


@pytest.fixture
def redact(engine, tmp_path):
    def go(doc, areas=None, **save):
        e = engine(doc, **save)
        areas = areas or {0: [AREA]}
        e.change("s", "mark", pages=[[n, [list(r) for r in rs]] for n, rs in areas.items()])
        target = tmp_path / f"out{len(list(tmp_path.glob('out*')))}.pdf"
        report = e.redact("s", str(target))
        written = pymupdf.open(target)
        if written.needs_pass:
            written.authenticate(save["owner_pw"])
        data = target.read_bytes()
        for packed in re.findall(rb"stream\r?\n(.*?)endstream", data, re.S):
            with contextlib.suppress(zlib.error):
                data += zlib.decompress(packed)
        return written, report, data + raw(written)

    return go


def ink(page, rect):
    return page.get_pixmap(clip=rect + pymupdf.Rect(2, 2, -2, -2), dpi=100).color_count()


# ------------------------------------------------------------------ text
def test_text_is_gone_and_the_rest_stays(redact):
    doc, page = blank()
    page.insert_text((100, 120), f"{SECRET} 4711")
    page.insert_text((100, 300), "Das bleibt")
    out, report, data = redact(doc)
    assert out[0].get_text().strip() == "Das bleibt"
    assert SECRET.encode() not in data and b"4711" not in data
    assert report["places"] == 1 and not report["elsewhere"] and not report["changed"]
    pix = out[0].get_pixmap()
    assert pix.pixel(150, 150) == (0, 0, 0) and pix.pixel(80, 150) == (255, 255, 255)


def test_every_fixture(redact, fixtures):
    for file in sorted(fixtures.glob("*.pdf")):
        if file.stem in ("encrypted", "damaged", "not_a_pdf", "existing_redaction", "form"):
            continue
        doc = pymupdf.open(file)
        words = doc[0].get_text("words")
        if not words:
            continue
        rect = pymupdf.Rect(words[0][:4])
        before = [w[:5] for w in words if not pymupdf.Rect(w[:4]).intersects(rect)]
        out, _, _ = redact(doc, {0: [rect]})
        assert not redaction._letters_in(out[0], [rect]), file.stem
        pix = out[0].get_pixmap(dpi=144)
        box = redaction._pixels(out[0], rect, pix, inset=2)
        assert redaction._black(pix, box), file.stem
        now = [w[4] for w in out[0].get_text("words")]
        assert all(w[4] in now for w in before), file.stem


def test_letters_of_close_lines_stay(redact, fixtures):
    doc = pymupdf.open(fixtures / "multiline_tight.pdf")
    n = len(doc[0].get_text().split())
    rect = doc[0].search_for("Energieversorgung.")[0]
    out, _, _ = redact(doc, {0: [rect]})
    assert len(out[0].get_text().split()) == n - 1


def form(doc, source: bytes, resources: str = "") -> int:
    xref = doc.get_new_xref()
    doc.update_object(xref, "<</Type/XObject/Subtype/Form/BBox[0 0 600 900]"
                            f"/Resources<<{resources}>>>>")  # fmt: skip
    doc.update_stream(xref, source)
    return xref


TEXT = f"BT /F1 12 Tf 100 700 Td ({SECRET} innen) Tj ET".encode()


def test_text_in_nested_forms(redact):
    doc, page = blank()
    inner = form(doc, TEXT, f"/Font<</F1 {HELV}>>")
    outer = form(doc, b"/X2 Do", f"/XObject<</X2 {inner} 0 R>>")
    doc.xref_set_key(page.xref, "Resources", f"<</XObject<</X1 {outer} 0 R>>>>")
    _raw(doc, page, b"/X1 Do\n")
    _, _, data = redact(doc)
    assert SECRET.encode() not in data


def test_a_form_that_another_page_shows_too(redact):
    doc, page = blank()
    xref = form(doc, TEXT, f"/Font<</F1 {HELV}>>")
    resources = f"<</XObject<</X1 {xref} 0 R>>>>"
    doc.xref_set_key(page.xref, "Resources", resources)
    _raw(doc, page, b"/X1 Do\n")
    page = doc.new_page(width=595, height=842)
    doc.xref_set_key(page.xref, "Resources", resources)
    _raw(doc, page, b"/X1 Do\n")
    out, report, _ = redact(doc)
    assert SECRET not in out[0].get_text()
    assert report["elsewhere"][SECRET.lower()] == [1]  # the user is told


@pytest.mark.parametrize("how", ["inline", "resource"])
def test_the_spoken_text_goes_too(redact, how):
    doc, page = blank()
    tag = f"<</ActualText({SECRET})>>" if how == "inline" else "/P1"
    _raw(doc, page, f"/Span {tag} BDC BT /F1 12 Tf 100 700 Td (xyz abc) Tj ET EMC\n".encode())
    doc.xref_set_key(
        page.xref, "Resources",
        f"<</Font<</F1 {HELV}>>/Properties<</P1<</ActualText({SECRET})>>>>>>",
    )  # fmt: skip
    out, _, data = redact(doc)
    assert SECRET.encode() not in data and not out[0].get_text().strip()


def test_pattern_text(redact):
    doc, page = blank()
    xref = doc.get_new_xref()
    doc.update_object(xref, "<</Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 99 99]"
                            f"/XStep 99/YStep 99/Resources<</Font<</F1 {HELV}>>>>>>")  # fmt: skip
    doc.update_stream(xref, f"BT /F1 20 Tf 5 50 Td ({SECRET}) Tj ET".encode())
    doc.xref_set_key(page.xref, "Resources", f"<</Pattern<</P1 {xref} 0 R>>>>")
    _raw(doc, page, b"/Pattern cs /P1 scn 95 645 100 100 re f\n")
    _, _, data = redact(doc)
    assert SECRET.encode() not in data


def test_text_in_a_transparency_mask(engine, tmp_path):
    doc, page = blank()
    mask = form(doc, TEXT, f"/Font<</F1 {HELV}>>")
    doc.xref_set_key(mask, "Group", "<</S/Transparency/CS/DeviceGray>>")
    doc.xref_set_key(page.xref, "Resources",
                     f"<</ExtGState<</G1<</SMask<</S/Luminosity/G {mask} 0 R>>>>>>>>")  # fmt: skip
    _raw(doc, page, b"q /G1 gs 0 0 1 rg 90 640 200 200 re f Q\n")
    e = engine(doc)
    e.change("s", "mark", pages=[[0, [list(AREA)]]])
    target = tmp_path / "out.pdf"
    # It cannot be removed, so nothing is written; the answer says what and where.
    assert e.redact("s", str(target)) == {"hidden": SECRET, "where": "part"}
    assert not target.exists()


# ------------------------------------------------------------------ pictures and drawings
def picture(mode):
    im = Image.new("RGB", (400, 200), (255, 255, 255))
    ImageDraw.Draw(im).text((20, 20), SECRET, fill=(0, 0, 0), font_size=80)
    if mode == "alpha":  # like a signature: the letters are in the transparency alone
        alpha = Image.new("L", (400, 200), 0)
        ImageDraw.Draw(alpha).text((20, 20), SECRET, fill=255, font_size=80)
        im = Image.new("RGB", (400, 200), (0, 0, 0))
        im.putalpha(alpha)
    elif mode == "bits":
        im = im.convert("1")
    out = io.BytesIO()
    im.save(out, "JPEG" if mode == "jpeg" else "PNG")
    return out.getvalue()


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
@pytest.mark.parametrize("mode", ["png", "jpeg", "bits", "alpha"])
def test_pixels_are_gone(redact, mode, turn):
    doc, page = blank()
    box = pymupdf.Rect(100, 100, 300, 200) if turn % 180 == 0 else pymupdf.Rect(100, 100, 200, 300)
    page.insert_image(box, stream=picture(mode), rotate=turn)
    out, _, _ = redact(doc, {0: [box]})
    for xref, mask, *_ in out[0].get_images(full=True):
        for x in filter(None, (xref, mask)):
            pix = pymupdf.Pixmap(out, x)
            assert pix.is_unicolor or (x == xref and mask), (mode, turn)
            if x == xref:
                assert pix.color_count() == 1 or mode == "alpha"


def test_only_the_marked_part_of_a_picture_goes(redact):
    doc, page = blank()
    page.insert_image((100, 100, 300, 200), stream=picture("alpha"))
    out, _, _ = redact(doc, {0: [pymupdf.Rect(100, 100, 200, 200)]})
    _, mask, *_ = out[0].get_images(full=True)[0]
    pix = pymupdf.Pixmap(out, mask)
    left = [pix.pixel(x, y)[0] for x in range(0, 195) for y in range(0, 200, 7)]
    right = [pix.pixel(x, y)[0] for x in range(205, 400) for y in range(0, 200, 7)]
    assert set(left) == {255} and len(set(right)) > 1


def test_a_picture_that_another_page_shows_too_stays_there(redact):
    doc, page = blank()
    xref = page.insert_image((100, 100, 300, 200), stream=picture("png"))
    doc.new_page(width=595, height=842).insert_image((100, 100, 300, 200), xref=xref)
    out, _, _ = redact(doc, {0: [pymupdf.Rect(90, 90, 310, 210)]})
    assert ink(out[1], pymupdf.Rect(100, 100, 300, 200)) > 1


def test_letters_made_of_curves(redact):
    doc, page = blank()
    _raw(doc, page, b"0 g 100 650 m 120 720 140 600 150 700 c 250 600 l f\n")
    out, _, _ = redact(doc, {0: [pymupdf.Rect(90, 120, 130, 220)]})  # only a part of it
    assert not out[0].get_drawings() or all(d["items"][0][0] == "re" for d in out[0].get_drawings())


def test_a_code_made_of_squares_in_one_path(redact):
    doc, page = blank()
    dots = b" ".join(
        b"%d %d 4 4 re" % (100 + x * 8, 650 + y * 8) for x in range(9) for y in range(9)
    )
    _raw(doc, page, b"0 g " + dots + b" f\n")
    out, report, _ = redact(doc, {0: [pymupdf.Rect(100, 110, 140, 200)]})
    dots = [item[1] for d in out[0].get_drawings() for item in d["items"] if item[1].width < 5]
    assert len(dots) == 36 and all(dot.x0 >= 140 for dot in dots)
    assert not report["changed"]


def test_table_lines_stay(redact, fixtures):
    doc = pymupdf.open(fixtures / "table_cells.pdf")
    rect = doc[0].search_for("Teil 1")[0]
    before = len(doc[0].get_drawings())
    out, report, _ = redact(doc, {0: [rect]})
    assert len(out[0].get_drawings()) == before + 1 and not report["changed"]


# ------------------------------------------------------------------ what does not show
def test_hidden_things_go(redact):
    doc, page = blank()
    page.insert_text((100, 120), SECRET)
    page.insert_text((100, 400), "Rest")
    doc.set_metadata({"title": SECRET, "author": "Wer", "keywords": SECRET})
    doc.set_xml_metadata(f"<x>{SECRET}</x>")
    doc.embfile_add("a.txt", SECRET.encode())
    doc.set_toc([[1, f"Kapitel {SECRET}", 1], [1, "Rest", 1]])
    page.add_text_annot((300, 300), SECRET)
    page.add_freetext_annot(pymupdf.Rect(100, 450, 300, 480), "Sichtbar")
    catalog = doc.pdf_catalog()
    doc.xref_set_key(catalog, "OpenAction", f"<</S/JavaScript/JS({SECRET})>>")
    doc.xref_set_key(catalog, "PieceInfo", f"<</A<</B({SECRET})>>>>")
    doc.xref_set_key(catalog, "StructTreeRoot", f"<</K<</Alt({SECRET})>>>>")
    doc.xref_set_key(page.xref, "PieceInfo", f"<</A({SECRET})>>")
    doc.xref_set_key(page.xref, "Thumb", f"<</A({SECRET})>>")
    out, _, data = redact(doc)
    assert SECRET.encode() not in data
    assert SECRET.encode("utf-16-be") not in data
    assert out.embfile_count() == 0 and not out[0].first_annot
    assert [t[1] for t in out.get_toc()] == ["Geschwärzt", "Rest"]
    assert "Sichtbar" in out[0].get_text()  # what could be seen can still be seen


def test_named_places_become_pages(redact):
    """Web browsers name places after headings; links keep working without the names."""
    doc = pymupdf.open()
    toc = doc.new_page(width=595, height=842)
    toc.insert_text((100, 120), "Inhalt")
    target = doc.new_page(width=595, height=842)
    target.insert_text((100, 120), SECRET)
    target.insert_text((100, 400), "Anhang")
    toc_xref, target_xref = doc.page_xref(0), doc.page_xref(1)
    where = f"[{target_xref} 0 R /XYZ 0 700 0]"
    catalog = doc.pdf_catalog()
    doc.xref_set_key(catalog, "Dests", f"<</Kapitel-{SECRET} {where}>>")
    doc.xref_set_key(catalog, "Names", f"<</Dests<</Names[(Anhang-{SECRET}) <</D {where}>>]>>>>")
    annots = []
    for y, link in [(110, f"/Dest/Kapitel-{SECRET}"), (140, f"/A<</S/GoTo/D(Anhang-{SECRET})>>"),
                    (170, "/Dest/Fehlt")]:  # fmt: skip
        annots.append(doc.get_new_xref())
        doc.update_object(
            annots[-1], f"<</Type/Annot/Subtype/Link/Rect[100 {y} 200 {y + 10}]{link}>>"
        )
    doc.xref_set_key(toc_xref, "Annots", "[" + " ".join(f"{a} 0 R" for a in annots) + "]")
    out, _, data = redact(doc, {1: [AREA]})
    assert SECRET.encode() not in data and SECRET.lower().encode() not in data.lower()
    links = out[0].get_links()
    assert [(link["kind"], link["page"], round(link["to"].y)) for link in links[:2]] == [
        (pymupdf.LINK_GOTO, 1, 142), (pymupdf.LINK_GOTO, 1, 142)]  # fmt: skip
    assert len(links) == 2 or links[2]["kind"] == pymupdf.LINK_NONE  # a name that leads nowhere


def test_form_fields_become_plain(redact, fixtures):
    doc = pymupdf.open(fixtures / "links_and_widgets.pdf")
    page = doc[0]
    field = next(page.widgets())
    field.field_value = SECRET
    field.update()
    rect = field.rect
    out, _, data = redact(doc, {0: [rect]})
    assert SECRET.encode() not in data and not list(out[0].widgets() or [])


def test_earlier_versions_go(redact, tmp_path):
    doc, page = blank()
    page.insert_text((100, 120), SECRET)
    file = tmp_path / "v.pdf"
    doc.save(file)
    doc = pymupdf.open(file)
    doc[0].insert_text((100, 300), "Nachtrag")
    doc.saveIncr()
    out, _, data = redact(pymupdf.open(file), incremental=False)
    assert SECRET.encode() not in data and "Nachtrag" in out[0].get_text()


def test_own_objects_and_recognised_text(engine, tmp_path):
    doc, _ = blank()
    e = engine(doc)
    box = {"type": "text", "box": [100, 100, 240, 130], "text": SECRET, "family": "sans",
           "bold": False, "italic": False, "size": 12, "color": "#000000", "align": "left"}  # fmt: skip
    e.change("s", "edit", page=0, action="add", args={"objects": [box]})
    e.change("s", "ocr", pages=[[0, [{"t": "VERTRAULICH", "c": 1.0, "l": 0,
             "q": [[100, 150], [200, 150], [200, 165], [100, 165]]}]]])  # fmt: skip
    e.change("s", "mark", pages=[[0, [list(AREA)]]])
    report = e.redact("s", str(tmp_path / "out.pdf"))
    data = raw(pymupdf.open(tmp_path / "out.pdf"))
    assert SECRET.encode() not in data and b"VERTRAULICH" not in data
    assert report["places"] == 1
    assert len(e.contents("s", 0)["objects"]) == 1  # this document keeps everything


def test_hidden_layers_are_refused(engine, tmp_path):
    doc, page = blank()
    layer = doc.add_ocg("Entwurf", on=False)
    page.insert_text((100, 120), SECRET, oc=layer)
    e = engine(doc)
    e.change("s", "mark", pages=[[0, [list(AREA)]]])
    assert "Ebenen" in e.redaction("s")["problem"]
    with pytest.raises(PdfError, match="Ebenen"):
        e.redact("s", str(tmp_path / "out.pdf"))
    assert not (tmp_path / "out.pdf").exists()


# ------------------------------------------------------------------ the gate itself
def test_a_failed_removal_is_noticed(engine, tmp_path, monkeypatch):
    doc, page = blank()
    page.insert_text((100, 120), SECRET)
    e = engine(doc)
    e.change("s", "mark", pages=[[0, [list(AREA)]]])
    target = tmp_path / "out.pdf"
    monkeypatch.setattr(pymupdf.Page, "apply_redactions", lambda *_a, **_k: False)
    with pytest.raises(PdfError):
        e.redact("s", str(target))
    monkeypatch.undo()
    with monkeypatch.context() as m:  # removed on the page, but a copy stays in the file
        clean = redaction._clean

        def leak(doc, *rest):
            clean(doc, *rest)
            doc.xref_set_key(doc.pdf_catalog(), "Leck", f"({SECRET})")

        m.setattr(redaction, "_clean", leak)
        assert e.redact("s", str(target)) == {"hidden": SECRET, "where": "data"}
        assert not target.exists() and not list(tmp_path.glob(".out*"))
        # The user chose to keep the word: written, the marked place is still black.
        report = e.redact("s", str(target), keep=["Geheim"])
    assert report["places"] == 1
    written = pymupdf.open(target)
    assert SECRET not in written[0].get_text()
    assert written.xref_get_key(written.pdf_catalog(), "Leck")[1] == SECRET


def test_links_naming_a_removed_word_go(redact):
    doc, page = blank()
    page.insert_text((100, 120), "Anna Muster")
    for y, uri in [(300, "mailto:anna.muster@example.org"), (330, "https://example.org/team")]:
        page.insert_link({"kind": pymupdf.LINK_URI, "uri": uri,
                          "from": pymupdf.Rect(100, y, 300, y + 12)})  # fmt: skip
    out, report, data = redact(doc)
    assert report["links"] == 1 and b"muster" not in data.lower()
    assert [link["uri"] for link in out[0].get_links()] == ["https://example.org/team"]


def test_original_and_history_stay(engine, tmp_path):
    doc, page = blank()
    page.insert_text((100, 120), SECRET)
    e = engine(doc)
    source = tmp_path / "in0.pdf"
    before = source.read_bytes()
    with pytest.raises(PdfError, match="nichts"):
        e.redact("s", str(tmp_path / "out.pdf"))
    state = e.change("s", "mark", pages=[[0, [list(AREA)]]])
    assert state["undo"] == "Zum Schwärzen markieren"
    assert SECRET in e._doc("s").doc[0].get_text()  # marking removes nothing
    with pytest.raises(PdfError):
        e.redact("s", str(source))
    e.redact("s", str(tmp_path / "out.pdf"))
    assert source.read_bytes() == before and SECRET in e._doc("s").doc[0].get_text()
    e.change("s", "undo")
    assert e.redaction("s")["marks"] == []


def test_password_stays(redact):
    doc, page = blank()
    page.insert_text((100, 120), SECRET)
    out, _, _ = redact(doc, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="b", user_pw="a")
    assert out.needs_pass and SECRET not in out[0].get_text()


# ------------------------------------------------------------------ finding
def test_personal_data_is_found(engine):
    doc, page = blank()
    lines = ("Konto CH93 0076 2011 6238 5295 7 bei der Bank", "AHV 756.9217.0769.85",
             "Mail hans.muster@example.org, Tel. 044 668 18 00 oder +41 44 668 18 00",
             "Karte 4111 1111 1111 1111", "Rechnung 2025-0417 vom 15.05.2025, CHF 1234.50",
             "Falsch: CH93 8076 2011 6238 5295 8, 756.9217.0769.84")  # fmt: skip
    for n, text in enumerate(lines):
        page.insert_text((72, 100 + 20 * n), text)
    e = engine(doc)
    from pdfunleashed.domain.sensitive import KINDS

    found = [
        text for _, hits in e.sensitive("s", "", list(KINDS), False, False) for _, text in hits
    ]
    assert found == ["CH93 0076 2011 6238 5295 7", "756.9217.0769.85", "hans.muster@example.org",
                     "044 668 18 00", "+41 44 668 18 00", "4111 1111 1111 1111"]  # fmt: skip


def test_password_fields_are_refused(engine, fixtures):
    e = engine(pymupdf.open(fixtures / "form.pdf"))
    e.change("s", "mark", pages=[[0, [[60, 90, 120, 120]]]])
    with pytest.raises(PdfError, match="Passwortfeld"):
        e.redact("s", str(fixtures / "never.pdf"))
    assert not (fixtures / "never.pdf").exists()
