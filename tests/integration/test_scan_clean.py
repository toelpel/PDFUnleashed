"""Tidying up scans (O03)."""

import io
import math

import pymupdf
import pytest
from PIL import Image, ImageDraw

from pdfunleashed.infrastructure.pdf import scan_clean, text_layer
from pdfunleashed.infrastructure.pdf.document import PdfDocument
from pdfunleashed.infrastructure.pdf.errors import PdfError


def scan(angle=0.0, paper=255, empty=False, kind="JPEG"):
    """A picture of a page of text, turned clockwise by ``angle``."""
    im = Image.new("L", (1240, 1754), paper)
    if not empty:
        d = pymupdf.open()
        p = d.new_page()
        p.insert_htmlbox((60, 60, 535, 780), "<p>" + "Ein Scan mit Text in Zeilen. " * 110 + "</p>")
        x = p.get_pixmap(dpi=150, colorspace="gray")
        text = Image.frombytes("L", (x.w, x.h), x.samples).resize(im.size)
        text = text.rotate(-angle, fillcolor=255, resample=Image.Resampling.BICUBIC)
        im = text.point(lambda v: v * paper // 255)
    buf = io.BytesIO()
    im.convert("RGB").save(buf, kind)
    return buf.getvalue()


def document(tmp_path, *pictures, rotation=0):
    doc = pymupdf.open()
    for data in pictures:
        p = doc.new_page()
        p.insert_image(p.rect, stream=data, keep_proportion=False)
        p.set_rotation(rotation)
    doc.save(tmp_path / "a.pdf")
    return PdfDocument.open(tmp_path / "a.pdf", tmp_path / "w", None)


@pytest.mark.parametrize("angle", [-3.0, -0.7, 0.0, 1.5, 5.0])
def test_angle(tmp_path, angle):
    d = document(tmp_path, scan(angle))
    found = scan_clean.examine(d.doc, 0)
    assert found["scan"] and not found["blank"]
    assert found["angle"] == pytest.approx(angle, abs=0.2)
    d.close()


@pytest.mark.parametrize("rotation", [0, 90])
def test_straighten(tmp_path, rotation):
    d = document(tmp_path, scan(2.5), rotation=rotation)
    before = d.doc[0].get_images(full=True)[0][0]
    raw = d.doc.xref_stream_raw(before)
    if rotation:  # lines run upwards there; the angle is the same
        d.clean([[0, 2.5, False]])
        d.rotate([0], -90)
    else:
        d.clean([[0, scan_clean.examine(d.doc, 0)["angle"], False]])
    assert abs(scan_clean.examine(d.doc, 0)["angle"]) <= 0.25
    assert d.doc.xref_stream_raw(before) == raw  # not a pixel touched
    d.close()


def test_recognised_text_turns_too(tmp_path):
    d = document(tmp_path, scan(3))
    d.recognise([[0, [{"t": "Wort", "q": [[400, 100], [440, 102], [440, 114], [400, 112]],
                       "c": 1.0, "l": 0, "ok": False}]]])  # fmt: skip
    x0, y0, *_ = d.doc[0].get_text("words")[0]
    d.clean([[0, 3.0, False]])
    x1, y1, *_ = d.doc[0].get_text("words")[0]
    a = math.radians(-3)
    dx, dy = x0 - 297.5, y0 - 421
    assert x1 == pytest.approx(297.5 + dx * math.cos(a) - dy * math.sin(a), abs=2)
    assert y1 == pytest.approx(421 + dx * math.sin(a) + dy * math.cos(a), abs=2)
    assert text_layer.own_words(d.doc, 0)
    d.undo()
    assert d.doc[0].get_text("words")[0][0] == pytest.approx(x0, abs=0.1)
    d.close()


def test_white_background(tmp_path):
    d = document(tmp_path, scan(paper=215))
    assert scan_clean.examine(d.doc, 0)["grey"]
    d.clean([[0, 0.0, True]])
    pix = d.doc[0].get_pixmap(colorspace="gray")
    assert scan_clean._paper(pix.samples) >= 253 and min(pix.samples) < 60
    assert not scan_clean.examine(d.doc, 0)["grey"]
    assert len(d.doc[0].get_images()) == 1
    d.save(tmp_path / "b.pdf", overwrite=True)
    size = (tmp_path / "b.pdf").stat().st_size
    assert size < 2.5 * (tmp_path / "a.pdf").stat().st_size
    d.close()


def test_blank_pages(tmp_path):
    d = document(tmp_path, scan(), scan(empty=True, paper=240), scan(1))
    found = [scan_clean.examine(d.doc, n) for n in range(3)]
    assert [f["blank"] for f in found] == [False, True, False]
    d.clean([[2, 1.0, False]], drop=[1])
    assert d.doc.page_count == 2
    assert abs(scan_clean.examine(d.doc, 1)["angle"]) < 0.3
    d.undo()
    assert d.doc.page_count == 3
    with pytest.raises(PdfError):
        d.clean([], drop=[0, 1, 2])
    d.close()


def test_ordinary_pages(tmp_path):
    doc = pymupdf.open()
    doc.new_page().insert_text((60, 60), "Text")
    doc.new_page()
    found = [scan_clean.examine(doc, n) for n in range(2)]
    assert found[0] == {"scan": False, "blank": False, "angle": 0.0, "grey": False}
    assert found[1]["blank"]


def test_lines_at_an_angle_are_not_a_skewed_scan(tmp_path):
    im = Image.new("L", (1000, 1400), 255)
    draw = ImageDraw.Draw(im)
    draw.ellipse((200, 300, 800, 900), fill=40)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    d = document(tmp_path, buf.getvalue())
    assert scan_clean.examine(d.doc, 0)["angle"] == 0
    d.close()


def test_turning_by_any_angle(tmp_path):
    d = document(tmp_path, scan(1.5), scan())
    d.turn([0], -1.5)
    assert abs(scan_clean.examine(d.doc, 0)["angle"]) <= 0.25
    assert scan_clean.examine(d.doc, 1)["angle"] == 0
    d.turn([1], 3)  # clockwise
    assert scan_clean.examine(d.doc, 1)["angle"] == pytest.approx(3, abs=0.25)
    assert d.doc[1].rect.width == 595
    d.undo()
    assert scan_clean.examine(d.doc, 1)["angle"] == 0
    d.close()


def test_form_fields_do_not_turn(tmp_path):
    doc = pymupdf.open()
    w = pymupdf.Widget()
    w.field_name, w.field_type, w.rect = (
        "a",
        pymupdf.PDF_WIDGET_TYPE_TEXT,
        pymupdf.Rect(50, 50, 200, 80),
    )
    doc.new_page().add_widget(w)
    doc.save(tmp_path / "f.pdf")
    d = PdfDocument.open(tmp_path / "f.pdf", tmp_path / "w", None)
    with pytest.raises(PdfError, match="90"):
        d.turn([0], 2)
    d.close()


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("angle", [0, 0.6, -6.9, 14])
def test_tilt_of_real_text(rotation, angle):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox((72, 72, 500, 700), "Eine Seite mit richtigem Text. " * 30, fontsize=11)
    page.set_rotation(rotation)
    if angle:
        scan_clean.straighten(doc, 0, -angle)  # turns clockwise
    found = scan_clean.tilt(doc, 0)
    assert found == pytest.approx(0 if rotation in (90, 270) and not angle else angle, abs=0.11)
    if angle:
        scan_clean.straighten(doc, 0, found)
        assert abs(scan_clean.tilt(doc, 0)) <= 0.1


def test_tilt_of_nothing_is_unknown():
    doc = pymupdf.open()
    doc.new_page()
    assert scan_clean.tilt(doc, 0) is None
