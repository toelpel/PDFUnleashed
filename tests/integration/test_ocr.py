import pymupdf
import pypdfium2 as pdfium
import pytest

pytest.importorskip("rapidocr")
from pdfunleashed.infrastructure.ocr import provider as p
from pdfunleashed.infrastructure.ocr.provider import OcrToken, RapidOcrProvider, verified_models
from pdfunleashed.infrastructure.ocr.text_layer import add_text_layer


@pytest.fixture(scope="module")
def ocr():
    return RapidOcrProvider()


def test_models_match_the_pinned_hashes():
    assert set(verified_models()) == {"det", "rec", "cls"}


def test_tampered_model_is_refused(monkeypatch):
    monkeypatch.setattr(
        p.hashlib, "sha256", lambda _: type("H", (), {"hexdigest": lambda s: "0"})()
    )
    with pytest.raises(p.OcrUnavailable, match="verändert"):
        verified_models()


def ocr_page(doc, ocr, dpi=200):
    page = doc[0]
    pix = page.get_pixmap(dpi=dpi)
    tokens = ocr.recognize(pix.tobytes("png"))
    add_text_layer(page, tokens, (pix.width, pix.height))
    return tokens


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_layer_is_searchable_in_two_engines_and_invisible(fixtures, ocr, tmp_path, rotation):
    doc = pymupdf.open(fixtures / "scan_page.pdf")
    doc[0].set_rotation(rotation)
    scan = doc[0].get_images()[0][0]
    raw_before = doc.xref_stream_raw(scan)
    pixels_before = doc[0].get_pixmap(dpi=100).samples
    page = doc[0]
    # Recognise upright, then map through the page rotation as the app would.
    page.set_rotation(0)
    pix = page.get_pixmap(dpi=200)
    tokens = ocr.recognize(pix.tobytes("png"))
    add_text_layer(page, tokens, (pix.width, pix.height))
    page.set_rotation(rotation)
    out = tmp_path / "ocr.pdf"
    doc.save(out, garbage=3, deflate=True)

    again = pymupdf.open(out)
    assert again[0].get_pixmap(dpi=100).samples == pixels_before
    assert again.xref_stream_raw(again[0].get_images()[0][0]) == raw_before
    hits = again[0].search_for("Klimaschutz")
    assert hits
    pdfium_text = pdfium.PdfDocument(out)[0].get_textpage().get_text_range()
    assert "Klimaschutz" in pdfium_text


def test_word_position_matches_the_scan(fixtures, ocr, tmp_path):
    doc = pymupdf.open(fixtures / "scan_page.pdf")
    tokens = ocr_page(doc, ocr)
    tok = next(t for t in tokens if "Gescannter" in t.text)
    rect = pymupdf.Rect(*(v * 72 / 200 for v in (*tok.polygon[0], *tok.polygon[2])))
    found = doc[0].search_for("Gescannter Brief")[0]
    inter = pymupdf.Rect(found) & rect
    assert abs(inter) / abs(found) > 0.75


def test_existing_text_is_never_duplicated(fixtures):
    page = pymupdf.open(fixtures / "base14_text.pdf")[0]
    tok = OcrToken("x", ((0, 0), (9, 0), (9, 9), (0, 9)), 1.0, 0, "m")
    with pytest.raises(ValueError, match="doppelte"):
        add_text_layer(page, [tok], (100, 100))
