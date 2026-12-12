"""Scales that plans state themselves."""

import pymupdf
import pytest

from pdfunleashed.infrastructure.pdf import viewports
from pdfunleashed.infrastructure.pdf.engine import PdfEngine


def test_each_area_of_a_plan_has_its_scale(fixtures):
    with pymupdf.open(fixtures / "scaled_plan.pdf") as doc:
        main, detail = viewports.scales(doc[0])
    assert main["factor"] == pytest.approx(50, rel=1e-4) and main["label"] == "1 : 50"
    assert main["r"] == pytest.approx([40, 40, 560, 590])  # in page space, y from the top
    assert detail["factor"] == pytest.approx(10, rel=1e-4)
    assert detail["r"] == pytest.approx([340, 590, 560, 810])


def test_pages_without_or_with_broken_scales(fixtures):
    with pymupdf.open(fixtures / "base14_text.pdf") as doc:
        assert viewports.scales(doc[0]) == []
        page = doc[0]
        for broken in ("12", "[7 <</Measure 5>>]", "[<</Measure<</X[<</U(furlong)/C 1>>]>>>>]",
                       "[<</Measure<</Subtype/GEO/X[<</U(m)/C 1>>]>>>>]"):  # fmt: skip
            doc.xref_set_key(page.xref, "VP", broken)
            assert viewports.scales(page) == [], broken


def test_through_the_engine(fixtures, tmp_path):
    engine = PdfEngine()
    engine.open("s", str(fixtures / "scaled_plan.pdf"), str(tmp_path / "work"))
    try:
        assert len(engine.scales("s", 0)) == 2
    finally:
        engine.close("s")


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_turned_and_cropped_plans_keep_their_areas(turn):
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=800)
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, b"100 200 150 80 re S")  # the area drawn, in PDF coordinates
    doc.xref_set_key(page.xref, "Contents", f"{xref} 0 R")
    doc.xref_set_key(page.xref, "CropBox", "[50 40 550 740]")
    doc.xref_set_key(
        page.xref, "VP", "[<</BBox[100 200 250 280]/Measure<</X[<</U(m)/C 0.01>>]>>>>]"
    )
    page.set_rotation(turn)
    page = doc.reload_page(page)
    drawn = page.get_cdrawings()[0]["items"][0][1]  # page space, as measuring uses it
    (found,) = viewports.scales(page)
    assert found["r"] == pytest.approx(list(drawn))
