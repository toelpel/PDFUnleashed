"""Places to fill in on forms without form fields."""

import pymupdf
import pytest

from pdfunleashed.infrastructure.pdf import blanks


@pytest.fixture
def page(fixtures):
    doc = pymupdf.open(fixtures / "flat_form.pdf")
    yield doc[0]
    doc.close()


def test_the_blank_places_are_found_in_reading_order(page):
    found = blanks.find(page)
    kinds = [(b["kind"], round(b["rect"][1])) for b in found]
    assert [k for k, _ in kinds] == ["text", "text", "check", "check", "text"], kinds
    name, street, ride, bike, remark = (pymupdf.Rect(b["rect"]) for b in found)
    assert name.x0 == pytest.approx(100) and name.x1 == pytest.approx(400)
    assert 140 < name.y1 < 142 and name.height >= 12  # on the line, above it
    assert street.x0 > 100 and street.y1 < 182  # over the underscores, after the label
    assert ride == pymupdf.Rect(60, 250, 72, 262) and bike.y0 == pytest.approx(275)
    assert remark.x0 > 60 and remark.y0 > 352 and remark.y1 < 382
    assert all(b["blank"] and not b["locked"] and b["value"] == "" for b in found)
    assert all(0 < b["size"] <= 11 for b in found if b["kind"] == "text")


def test_ids_stay_the_same_between_two_readings(page):
    assert [b["xref"] for b in blanks.find(page)] == [b["xref"] for b in blanks.find(page)]
    assert len({b["xref"] for b in blanks.find(page)}) == 5
    assert all(b["xref"] < 0 for b in blanks.find(page))  # never mixed up with real fields


def test_filled_places_are_no_longer_offered(page):
    page.insert_text((104, 139), "Anna Muster", fontsize=11)
    page.draw_line((62, 256), (66, 260))  # a tick in the first box
    kinds = [b["kind"] for b in blanks.find(page)]
    assert kinds == ["text", "check", "text"]


def test_a_page_of_text_has_no_blanks(fixtures):
    with pymupdf.open(fixtures / "outline_50_pages.pdf") as doc:
        assert blanks.find(doc[0]) == []


def test_corners_of_drawings_for_measuring(page):
    found = {tuple(p) for p in blanks.corners(page)}
    assert (100.0, 142.0) in found and (400.0, 142.0) in found  # ends of the name line
    assert {(60.0, 250.0), (72.0, 250.0), (72.0, 262.0), (60.0, 262.0)} <= found  # a box


def test_ids_on_a_large_plan_stay_apart():
    a = blanks._blank(pymupdf.Rect(1, 10_050, 50, 10_062), "check")
    b = blanks._blank(pymupdf.Rect(2, 50, 51, 62), "check")
    assert a["xref"] != b["xref"] and -(2**31) < a["xref"] < 0
