"""Objects, pictures, annotations and text on real pages: edited, saved, reopened, undone."""

import pymupdf
import pytest
from PIL import Image

from pdfunleashed.infrastructure.pdf import fonts, pdfa
from pdfunleashed.infrastructure.pdf.document import PdfDocument
from pdfunleashed.infrastructure.pdf.errors import PdfError
from pdfunleashed.infrastructure.pdf.page_edit import describe

RECT = {"type": "rect", "box": [100, 600, 200, 650], "stroke": "#ff0000", "fill": "#00ff00",
        "width": 2}  # fmt: skip


@pytest.fixture
def open_doc(tmp_path, fixtures):
    docs = []

    def go(name):
        doc = PdfDocument.open(fixtures / f"{name}.pdf", tmp_path / f"w{len(docs)}", None)
        docs.append(doc)
        return doc

    yield go
    for doc in docs:
        doc.close()


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "bild.png"
    Image.new("RGB", (200, 100), (10, 20, 200)).save(path)
    return path


def pixel(page, x, y):
    """Colour at a point in display space."""
    return page.get_pixmap(clip=pymupdf.Rect(x, y, x + 1, y + 1), alpha=False).pixel(0, 0)


def saved(doc, tmp_path):
    target = tmp_path / "saved.pdf"
    doc.save(target, overwrite=True)
    return pymupdf.open(target)


ALL_PAGES = ["base14_text", "rotated_page_90", "rotated_page_180", "rotated_page_270",
             "cropbox_offset", "cropbox_rotated"]  # fmt: skip


@pytest.mark.parametrize("name", ALL_PAGES)
def test_shape_lands_where_it_was_drawn(open_doc, tmp_path, name):
    doc = open_doc(name)
    w, h = doc.doc[0].rect.br
    box = [w * 0.6, h * 0.8, w * 0.6 + 60, h * 0.8 + 30]
    doc.edit(0, "add", {"objects": [{**RECT, "box": box}]})
    page = saved(doc, tmp_path)[0]
    assert pixel(page, box[0] + 30, box[1] + 15) == (0, 255, 0)
    assert pixel(page, box[0] - 5, box[1] - 5) != (0, 255, 0)


@pytest.mark.parametrize("name", ALL_PAGES)
def test_text_reads_upright_and_is_searchable(open_doc, tmp_path, name):
    doc = open_doc(name)
    w, h = doc.doc[0].rect.br
    doc.edit(0, "add", {"objects": [{"type": "text", "text": "Grüezi Žižek Жук",
                                     "box": [w * 0.4, h * 0.85, w * 0.95, h * 0.9]}]})  # fmt: skip
    page = saved(doc, tmp_path)[0]
    assert "Grüezi Žižek Жук" in page.get_text()
    word = next(x for x in page.get_text("words") if x[4] == "Grüezi")
    shown = pymupdf.Rect(word[:4]) * page.rotation_matrix
    shown.normalize()
    assert shown.width > shown.height  # upright for the reader
    assert shown.x0 == pytest.approx(w * 0.4, abs=2)
    assert shown.y0 == pytest.approx(h * 0.85, abs=4)


@pytest.mark.parametrize("family", ["p052", "c059", "bookman", "gothic"])
@pytest.mark.parametrize(("bold", "italic"), [(False, False), (True, True)])
def test_text_in_more_fonts(open_doc, tmp_path, family, bold, italic):
    """The URW fonts beyond the standard 14 are embedded and read back like the others."""
    doc = open_doc("base14_text")
    text = "Grüezi «Müller» – 1'250.00 €"
    doc.edit(0, "add", {"objects": [{"type": "text", "text": text, "family": family,
                                     "bold": bold, "italic": italic, "size": 14,
                                     "box": [100, 600, 400, 640]}]})  # fmt: skip
    page = saved(doc, tmp_path)[0]
    assert text in page.get_text()
    span = next(s for b in page.get_text("dict")["blocks"] for line in b.get("lines", ())
                for s in line["spans"] if "Grüezi" in s["text"])  # fmt: skip
    name = {"p052": "P052", "c059": "C059", "bookman": "URWBookman", "gothic": "URWGothic"}
    assert span["font"].split("+")[-1].startswith(name[family])
    assert bool(span["flags"] & pymupdf.TEXT_FONT_ITALIC) == italic
    code = fonts.font_code(family, bold, italic)
    assert [f[1] for f in page.get_fonts() if f[4] == f"PS{code}"] == ["otf"]  # embedded
    again = describe(page.parent, 0)["objects"][0]
    assert (again["family"], again["bold"], again["italic"]) == (family, bold, italic)
    assert "fonts" not in pdfa.look(page.parent)["blockers"]  # fit for an archive copy


def test_objects_survive_rotation_crop_and_reopening(open_doc, tmp_path):
    doc = open_doc("base14_text")
    made = doc.edit(0, "add", {"objects": [RECT]})["made"]
    doc.rotate([0], 90)
    target = tmp_path / "x.pdf"
    doc.save(target, overwrite=True)
    again = PdfDocument.open(target, tmp_path / "again", None)
    info = describe(again.doc, 0)
    assert [o["id"] for o in info["objects"]] == made
    assert info["objects"][0]["rect"] == pytest.approx([100, 600, 200, 650], abs=0.1)
    again.edit(0, "move", {"ids": made, "dx": 30, "dy": -10})
    moved = describe(again.doc, 0)["objects"][0]["rect"]
    assert moved == pytest.approx([130, 590, 230, 640], abs=0.1)
    again.edit(0, "remove", {"ids": made})
    assert describe(again.doc, 0)["objects"] == []
    again.rotate([0], -90)
    plain = open_doc("base14_text")
    assert again.doc[0].get_pixmap().samples == plain.doc[0].get_pixmap().samples
    again.close()


def test_undo_and_redo_count_as_content_changes(open_doc):
    doc = open_doc("outline_50_pages")
    revs = [doc.describe()["pages"][3]["rev"]]
    doc.edit(3, "add", {"objects": [RECT]})
    revs.append(doc.describe()["pages"][3]["rev"])
    doc.undo()
    revs.append(doc.describe()["pages"][3]["rev"])
    doc.redo()
    revs.append(doc.describe()["pages"][3]["rev"])
    assert len(set(revs)) == 4
    assert doc.describe()["pages"][2]["rev"] == 0


@pytest.mark.parametrize("kind", ["ellipse", "line", "arrow", "ink"])
def test_every_shape_draws(open_doc, kind):
    doc = open_doc("base14_text")
    before = doc.doc[0].get_pixmap().samples
    points = [[[0, 0], [0.5, 0.9], [1, 1]]] if kind == "ink" else [[[0, 0], [1, 1]]]
    doc.edit(0, "add", {"objects": [{"type": kind, "box": [100, 500, 200, 600], "points": points,
                                     "stroke": "#112233", "width": 3, "opacity": 0.5}]})  # fmt: skip
    assert doc.doc[0].get_pixmap().samples != before
    doc.undo()
    assert doc.doc[0].get_pixmap().samples == before


def test_leaking_graphics_state_does_not_move_objects(tmp_path, open_doc, fixtures):
    src = pymupdf.open(fixtures / "base14_text.pdf")
    x = src[0].get_contents()[0]
    src.update_stream(x, b"0.5 0 0 0.5 50 50 cm\n" + src.xref_stream(x))
    path = tmp_path / "leak.pdf"
    src.save(path)
    doc = PdfDocument.open(path, tmp_path / "wleak", None)
    doc.edit(0, "add", {"objects": [RECT]})
    assert pixel(doc.doc[0], 150, 625) == (0, 255, 0)
    doc.close()


def test_image_keeps_its_bytes_and_goes_when_deleted(open_doc, tmp_path, photo):
    doc = open_doc("base14_text")
    made = doc.edit(0, "add", {"objects": [{"type": "image", "path": str(photo),
                                            "box": [300, 600, 300, 600]}]})["made"]  # fmt: skip
    out = saved(doc, tmp_path)
    img = out[0].get_images()[0]
    assert img[2:4] == (200, 100)
    rect = describe(doc.doc, 0)["objects"][0]["rect"]
    assert (rect[2] - rect[0]) / (rect[3] - rect[1]) == pytest.approx(2, rel=0.01)
    assert pixel(out[0], 300, 600) == (10, 20, 200)
    out.close()
    doc.edit(0, "update", {"id": made[0], "values": {"crop": [0, 0, 0.5, 1]}})
    doc.edit(0, "remove", {"ids": made})
    out = saved(doc, tmp_path)
    assert out[0].get_images() == []
    assert not any(
        out.xref_get_key(x, "Subtype")[1] == "/Image" for x in range(1, out.xref_length())
    )


def test_transparent_picture_lets_the_page_show_through(open_doc, tmp_path):
    """A signature on transparent paper: placing it must not be refused, nor hide the page."""
    path = tmp_path / "unterschrift.png"
    ink = Image.new("RGBA", (300, 100), (0, 0, 0, 0))
    for x in range(20, 280):
        for y in range(45, 55):
            ink.putpixel((x, y), (16, 48, 110, 255))
    ink.save(path)
    doc = open_doc("base14_text")
    words = doc.doc[0].get_text("words")
    first = words[0]
    box = [first[0], first[1] - 10, first[0] + 150, first[1] + 40]  # over the first word
    doc.edit(0, "add", {"objects": [{"type": "image", "path": str(path), "box": box}]})
    out = saved(doc, tmp_path)
    assert out[0].get_text("words")[: len(words)] == words
    assert out.xref_get_key(out[0].get_images()[0][0], "SMask")[0] == "xref"
    assert pixel(out[0], box[0] + 1, box[1] + 1) == (255, 255, 255)  # the paper, not black
    out.close()


@pytest.mark.parametrize("orientation", [1, 3, 6, 8])
def test_photo_orientation(open_doc, tmp_path, orientation):
    im = Image.new("RGB", (80, 40), (255, 255, 255))
    im.paste((255, 0, 0), (0, 0, 20, 20))
    upright = {1: im, 3: im.rotate(180), 6: im.rotate(90, expand=True),
               8: im.rotate(-90, expand=True)}[orientation]  # fmt: skip
    exif = Image.Exif()
    exif[0x0112] = orientation
    path = tmp_path / "foto.jpg"
    upright.save(path, exif=exif, quality=95)
    doc = open_doc("base14_text")
    doc.edit(0, "add", {"objects": [{"type": "image", "path": str(path),
                                     "box": [300, 600, 380, 640]}]})  # fmt: skip
    r, g, _ = pixel(doc.doc[0], 308, 608)
    assert r > 200 and g < 60
    assert pixel(doc.doc[0], 365, 630)[1] > 200


def test_one_occurrence_of_a_shared_image(open_doc, tmp_path):
    doc = open_doc("reused_image")
    count = len(describe(doc.doc, 0)["images"])
    assert count >= 2
    before = [i["rect"] for i in describe(doc.doc, 0)["images"]]
    doc.edit(0, "remove", {"pictures": [0]})
    assert [i["rect"] for i in describe(doc.doc, 0)["images"]] == before[1:]
    doc.undo()
    doc.edit(0, "move", {"pictures": [0], "dx": 5, "dy": 5})
    info = describe(doc.doc, 0)
    assert len(info["images"]) == count - 1
    assert info["objects"][0]["rect"] == pytest.approx([v + 5 for v in before[0]], abs=0.1)


def test_covered_picture_is_not_moved_but_may_be_replaced(open_doc, photo):
    doc = open_doc("text_over_image")
    with pytest.raises(PdfError, match="verbunden"):
        doc.edit(0, "move", {"pictures": [0], "dx": 5, "dy": 5})
    assert doc.copy.undo_label is None
    doc.edit(0, "image_replace", {"index": 0, "path": str(photo)})
    assert len(describe(doc.doc, 0)["images"]) == 1
    doc.edit(0, "remove", {"pictures": [0]})
    assert describe(doc.doc, 0)["images"] == []


def test_replace_text_next_to_objects(open_doc, tmp_path):
    doc = open_doc("base14_text")
    made = doc.edit(0, "add", {"objects": [RECT]})["made"]
    run = next(r for r in describe(doc.doc, 0)["runs"] if "Zahlbar" in r["text"])
    new = run["text"].replace("Zahlbar", "Bezahlt")
    doc.edit(0, "text", {"needle": run["text"], "replacement": new,
                         "x": run["origin"][0], "y": run["origin"][1]})  # fmt: skip
    info = describe(doc.doc, 0)
    assert [o["id"] for o in info["objects"]] == made
    out = saved(doc, tmp_path)
    raw = b"".join(
        out.xref_stream(x) or b"" for x in range(1, out.xref_length()) if out.xref_is_stream(x)
    )
    assert b"Zahlbar" not in raw and b"Zahlbar".hex().encode() not in raw
    assert "Bezahlt" in out[0].get_text()


def test_missing_glyph_needs_agreement_to_another_font(open_doc):
    doc = open_doc("subset_font")
    run = next(r for r in describe(doc.doc, 0)["runs"] if "Juni" in r["text"])
    args = {"needle": run["text"], "replacement": run["text"].replace("Juni", "XQYZ"),
            "x": run["origin"][0], "y": run["origin"][1]}  # fmt: skip
    with pytest.raises(PdfError) as e:
        doc.edit(0, "text", dict(args))
    assert e.value.code == "font"
    with doc.trial(0, "text", {**args, "substitute": True, "code": run["code"]}) as (page, _):
        assert "XQYZ" in page.get_text()
    assert "Juni" in doc.doc[0].get_text()
    doc.edit(0, "text", {**args, "substitute": True, "code": run["code"]})
    assert "XQYZ" in doc.doc[0].get_text()


def test_words_never_run_together(open_doc):
    """Regression: with positioned words, 'Hello World' -> 'Hi Moon' could become 'HiMoon'."""
    doc = open_doc("spacing_tc_tj")
    for run in describe(doc.doc, 0)["runs"]:
        words = run["text"].split()
        if len(words) < 2:
            continue
        try:
            doc.edit(0, "text", {"needle": run["text"], "replacement": "Ab Xy",
                                 "x": run["origin"][0], "y": run["origin"][1]})  # fmt: skip
        except PdfError:
            continue
        assert "Ab Xy" in " ".join(doc.doc[0].get_text().split())


@pytest.mark.parametrize("name", ALL_PAGES)
def test_annotations(open_doc, tmp_path, name):
    doc = open_doc(name)
    word = doc.doc[0].get_text("words")[0]
    doc.edit(0, "markup", {"kind": "highlight", "rects": [list(word[:4])], "colour": "#ffe066"})
    doc.edit(0, "note", {"x": 50, "y": 60, "text": "Bitte prüfen"})
    doc.edit(0, "stamp", {"x": 200, "y": 200, "text": "Genehmigt", "colour": "#167a42"})
    out = saved(doc, tmp_path)
    kinds = [a.type[1] for a in out[0].annots()]
    assert kinds == ["Highlight", "Text", "Stamp"]
    items = describe(doc.doc, 0)["annots"]
    assert pymupdf.Rect(items[0]["rect"]).contains(
        (pymupdf.Rect(word[:4]).tl + pymupdf.Rect(word[:4]).br) / 2
    )
    assert items[1]["text"] == "Bitte prüfen"
    assert pymupdf.Rect(items[2]["rect"]).contains((200, 200))
    shown = pymupdf.Rect(items[2]["rect"]) * doc.doc[0].rotation_matrix
    shown.normalize()
    assert shown.width > shown.height
    doc.edit(0, "move", {"annots": [items[2]["xref"]], "dx": 10, "dy": 5})
    assert pymupdf.Rect(describe(doc.doc, 0)["annots"][2]["rect"]).contains((210, 205))
    doc.edit(0, "annot_text", {"xref": items[1]["xref"], "text": "Erledigt"})
    doc.edit(0, "remove", {"annots": [items[0]["xref"]]})
    left = describe(doc.doc, 0)["annots"]
    assert [a["kind"] for a in left] == ["Text", "Stamp"]
    assert left[0]["text"] == "Erledigt"


def test_no_author_name_is_written(open_doc):
    doc = open_doc("base14_text")
    doc.edit(0, "note", {"x": 50, "y": 60, "text": "x"})
    assert doc.doc[0].first_annot.info["title"] == ""


def test_copies_of_objects_and_pictures(open_doc, photo):
    doc = open_doc("reused_image")
    made = doc.edit(0, "add", {"objects": [RECT]})["made"][0]
    doc.edit(0, "add", {"objects": [{"clone": {"page": 0, "id": made}, "box": [10, 700, 60, 750]}]})
    assert len(describe(doc.doc, 0)["objects"]) == 2
    doc.edit(0, "add", {"objects": [{"clone": {"page": 0, "picture": 0}}]})
    assert [o["type"] for o in describe(doc.doc, 0)["objects"]] == ["rect", "rect", "image"]


def test_bad_objects_change_nothing(open_doc):
    doc = open_doc("base14_text")
    size = doc.copy.path.stat().st_size
    for bad in ({**RECT, "type": "script"}, {**RECT, "box": [0, 0, 1e9, 1]},
                {"type": "text", "text": "漢", "box": [0, 0, 50, 50]}):  # fmt: skip
        with pytest.raises(PdfError):
            doc.edit(0, "add", {"objects": [bad]})
    assert doc.copy.path.stat().st_size == size
    assert not doc.copy.dirty


def _three_pages(tmp_path):
    src = pymupdf.open()
    for i in range(3):
        src.new_page(width=595, height=842).insert_text((72, 100), f"Vertrag Seite {i + 1}")
    src[2].set_rotation(90)  # a page turned for reading still gets them bottom right
    path = tmp_path / "vertrag.pdf"
    src.save(path)
    return PdfDocument.open(path, tmp_path / "work", None)


def test_initials_on_every_page_but_the_last(tmp_path):
    path = tmp_path / "kuerzel.png"
    ink = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    for x in range(10, 190):
        ink.putpixel((x, 50), (16, 48, 110, 255))
    ink.save(path)
    doc = _three_pages(tmp_path)
    obj = {"type": "image", "path": str(path), "ratio": 0.5}
    doc.on_every_page([0, 1], obj, 51.0, "bottom_right")
    assert doc.copy.undo_label == "Kürzel auf allen Seiten"
    out = saved(doc, tmp_path)
    xrefs = [{i[0] for i in out[n].get_images(full=True)} for n in range(3)]
    assert xrefs[0] and xrefs[0] == xrefs[1] and not xrefs[2]  # stored once, shared
    for n in (0, 1):
        box = out[n].get_image_rects(next(iter(xrefs[n])))[0]
        assert box.x1 == pytest.approx(595 - 28.35, abs=0.5)
        assert box.y1 == pytest.approx(842 - 28.35, abs=0.5)
        assert box.width == pytest.approx(51, abs=0.5)
    out.close()
    doc.undo()
    assert not any(doc.doc[n].get_images() for n in range(3))
    doc.close()


def test_drawn_initials_and_a_turned_page(tmp_path):
    doc = _three_pages(tmp_path)
    strokes = [[[0, 0.5], [0.5, 1], [1, 0]]]
    obj = {"type": "ink", "points": strokes, "stroke": "#10306e", "width": 1.0, "ratio": 0.6}
    doc.on_every_page([0, 1, 2], obj, 40.0, "bottom_left")
    out = saved(doc, tmp_path)
    for n in range(3):
        shown = out[n].rect  # rotated page: as it is seen
        drawn = [d["rect"] * out[n].rotation_matrix for d in out[n].get_drawings()]
        assert drawn, n
        r = drawn[-1]
        assert r.x0 < 0.25 * shown.width and r.y1 > 0.75 * shown.height, (n, r)
    out.close()
    with pytest.raises(PdfError):
        doc.on_every_page([0], {**obj, "ratio": 0.6}, 40.0, "middle")
    doc.close()


def test_flat_initials_keep_their_size_on_every_page(tmp_path):
    path = tmp_path / "flach.png"
    ink = Image.new("RGBA", (400, 60), (0, 0, 0, 0))
    for x in range(10, 390):
        ink.putpixel((x, 30), (16, 48, 110, 255))
    ink.save(path)
    doc = _three_pages(tmp_path)
    width = 15 * 72 / 25.4  # 15 mm: only 6.4 points high at this ratio
    doc.on_every_page([0, 1, 2], {"type": "image", "path": str(path), "ratio": 0.15}, width,
                      "bottom_right")  # fmt: skip
    out = saved(doc, tmp_path)
    boxes = [out[n].get_image_rects(out[n].get_images()[0][0])[0] * out[n].rotation_matrix
             for n in range(3)]  # fmt: skip
    sizes = [(round(b.width, 1), round(b.height, 1)) for b in boxes]
    assert sizes == [sizes[0]] * 3, sizes  # the first page like the others
    assert boxes[0].height == pytest.approx(9, abs=0.5)
    assert boxes[0].width == pytest.approx(60, abs=0.5)  # grown in proportion
    out.close()
    with pytest.raises(PdfError):
        doc.on_every_page([0], {"type": "image", "path": str(path), "ratio": 0.0}, 40, "top_right")
    doc.close()


@pytest.mark.parametrize("name", ALL_PAGES)
def test_measurements_are_kept_as_annotations(open_doc, tmp_path, name):
    doc = open_doc(name)
    items = [
        {"kind": "length", "points": [[100, 300], [300, 300]], "text": "5 m"},
        {"kind": "path", "points": [[100, 400], [200, 400], [200, 450]], "text": "3.5 m"},
        {"kind": "area", "points": [[320, 300], [400, 300], [400, 380]], "text": "4 m² · 9.66 m"},
        {"kind": "angle", "points": [[100, 500], [150, 500], [150, 550]], "text": "90°"},
    ]
    made = doc.edit(0, "measure", {"items": items, "colour": "#d1366f"})
    assert len(made["annots"]) == 8
    assert doc.describe()["undo"] == "Messung ins PDF übernehmen"
    out = saved(doc, tmp_path)
    page = out[0]
    annots = list(page.annots())
    assert [a.type[1] for a in annots] == [
        "Line",
        "FreeText",
        "PolyLine",
        "FreeText",
        "Polygon",
        "FreeText",
        "PolyLine",
        "FreeText",
    ]
    assert [a.info["content"] for a in annots[::2]] == [i["text"] for i in items]
    assert all(a.info["subject"] == "Messung" for a in annots)
    intents = [out.xref_get_key(a.xref, "IT")[1] for a in annots[::2]]
    assert intents == ["/LineDimension", "/PolyLineDimension", "/PolygonDimension", "null"]
    line = annots[0].vertices
    assert [tuple(round(v) for v in p) for p in line] == [(100, 300), (300, 300)]
    for label, item in zip(annots[1::2], items, strict=True):
        assert label.info["content"] == item["text"]
        shown = label.rect * page.rotation_matrix
        shown.normalize()
        assert shown.width > shown.height  # reads upright on a turned page too
    # They are ordinary annotations: they can be selected and removed.
    listed = describe(doc.doc, 0)["annots"]
    doc.edit(0, "remove", {"annots": [a["xref"] for a in listed[:2]]})
    assert [a["kind"] for a in describe(doc.doc, 0)["annots"]][:1] == ["PolyLine"]


def test_a_measurement_must_make_sense(open_doc):
    doc = open_doc("base14_text")
    for item in (
        {"kind": "length", "points": [[1, 1]], "text": "1 m"},
        {"kind": "angle", "points": [[1, 1], [2, 2]], "text": "1°"},
        {"kind": "area", "points": [[1, 1], [2, 2]], "text": "1 m²"},
        {"kind": "circle", "points": [[1, 1], [2, 2]], "text": "1 m"},
        {"kind": "length", "points": [[1, 1], [2, 2]], "text": " "},
    ):
        with pytest.raises(PdfError):
            doc.edit(0, "measure", {"items": [item], "colour": "#d1366f"})
    assert not list(doc.doc[0].annots())


@pytest.mark.parametrize("name", ["base14_text", "rotated_page_90", "cropbox_offset"])
def test_objects_and_pictures_get_exact_places(open_doc, tmp_path, name):
    """One step for all: aligning, or typing a position and size."""
    doc = open_doc(name)
    made = doc.edit(0, "add", {"objects": [RECT, {**RECT, "box": [300, 500, 340, 520]}]})["made"]
    before = [o["rect"] for o in describe(doc.doc, 0)["objects"]]
    rects = [[50, 60, 150, 110], [50, 200, 130, 260]]
    doc.edit(0, "place", {"ids": made, "rects": rects})
    assert doc.copy.undo_label == "Position und Grösse ändern"
    page = saved(doc, tmp_path)
    again = describe(page, 0)["objects"]
    assert [o["rect"] for o in again] == [pytest.approx(r, abs=0.1) for r in rects]
    doc.undo()
    back = [o["rect"] for o in describe(doc.doc, 0)["objects"]]
    assert back == [pytest.approx(r, abs=0.1) for r in before]


def test_a_turned_object_keeps_its_size_when_lined_up(open_doc):
    doc = open_doc("base14_text")
    turn = pymupdf.Matrix(30) * pymupdf.Matrix(1, 0, 0, -1, 200, 600)
    made = doc.edit(0, "add", {"objects": [{**RECT, "m": list(turn)}]})["made"]
    before = describe(doc.doc, 0)["objects"][0]
    x0, y0, x1, y1 = before["rect"]
    assert x1 - x0 > 110  # turned: the outline is wider than the 100 pt box
    doc.edit(0, "place", {"ids": made, "rects": [[x0 + 40, y0 - 25, x1 + 40, y1 - 25]]})
    after = describe(doc.doc, 0)["objects"][0]
    assert after["rect"] == pytest.approx([x0 + 40, y0 - 25, x1 + 40, y1 - 25], abs=0.1)
    width, height = before["box"][2] - before["box"][0], before["box"][3] - before["box"][1]
    assert after["box"][2] - after["box"][0] == pytest.approx(width, abs=0.01)
    assert after["box"][3] - after["box"][1] == pytest.approx(height, abs=0.01)


def test_a_picture_of_the_page_gets_an_exact_place(open_doc):
    doc = open_doc("reused_image")
    doc.edit(0, "place", {"pictures": [0], "rects": [[40, 40, 140, 90]]})
    info = describe(doc.doc, 0)
    assert info["objects"][0]["rect"] == pytest.approx([40, 40, 140, 90], abs=0.1)
    with pytest.raises(PdfError, match="passen nicht"):
        doc.edit(0, "place", {"ids": [info["objects"][0]["id"]], "rects": []})
