import pymupdf
import pytest

from pdfunleashed.domain.geometry import Matrix, zoom_to_scale

CROPS = [(0, 0, 595, 842), (50, 100, 400, 700), (10, 20, 110, 900)]


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("crop", CROPS)
def test_matches_pymupdf_and_round_trips(rotation, crop):
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=1000)
    page.set_cropbox(pymupdf.Rect(crop))
    page.set_rotation(rotation)
    cb = page.cropbox
    ours = Matrix.rotation(rotation, cb.width, cb.height)
    for x, y in ((0, 0), (12.5, 40), (cb.width, cb.height)):
        assert ours.apply(x, y) == pytest.approx(tuple(pymupdf.Point(x, y) * page.rotation_matrix))
        for zoom in (0.1, 1, 3.7):
            for dpr in (1, 1.25, 1.5, 2):
                full = ours.then(Matrix.scale(zoom_to_scale(zoom) * dpr))
                assert full.inverted().apply(*full.apply(x, y)) == pytest.approx((x, y))


@pytest.mark.parametrize("crop", CROPS)
def test_pdf_user_space(crop):
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=1000)
    page.set_cropbox(pymupdf.Rect(crop))
    raw = [float(v) for v in doc.xref_get_key(page.xref, "CropBox")[1].strip("[]").split()]
    ours = Matrix.pdf_to_page(tuple(raw))
    expected = pymupdf.Point(100, 300) * page.transformation_matrix
    assert ours.apply(100, 300) == pytest.approx(tuple(expected))


def test_rejects_odd_rotation():
    with pytest.raises(ValueError):
        Matrix.rotation(45, 1, 1)
