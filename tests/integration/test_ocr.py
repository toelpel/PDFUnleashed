import io

import numpy as np
import pymupdf
import pypdfium2 as pdfium
import pytest

pytest.importorskip("rapidocr")
from pdfunleashed.infrastructure.ocr import provider as p
from pdfunleashed.infrastructure.ocr.provider import RapidOcrProvider, verified_models
from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.page_edit import describe


@pytest.fixture(scope="module")
def ocr():
    return RapidOcrProvider()


@pytest.fixture
def engine():
    engine = PdfEngine()
    yield engine
    for session in list(engine._docs):
        engine.close(session)


def picture(info, data):
    rgb = np.frombuffer(data, np.uint8).reshape(info["h"], info["w"], 3)
    return np.ascontiguousarray(rgb[:, :, ::-1])


def recognise(engine, ocr, session="a", page=0):
    info, data = engine.ocr_image(session, page)
    found = ocr.recognize(picture(info, data))
    for word in found.words:
        word["q"] = [[x * info["sx"], y * info["sy"]] for x, y in word["q"]]
    return found.words


def test_models_match_the_pinned_hashes():
    assert set(verified_models()) == {"det", "rec", "cls"}


def test_tampered_model_is_refused(monkeypatch):
    monkeypatch.setattr(
        p.hashlib, "sha256", lambda _: type("H", (), {"hexdigest": lambda s: "0"})()
    )
    with pytest.raises(p.OcrUnavailable, match="verändert"):
        verified_models()


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_layer_is_searchable_in_two_engines_and_invisible(
    fixtures, engine, ocr, tmp_path, rotation
):
    """The scan is stored turned, /Rotate shows it upright: as many scanners do it."""
    src = pymupdf.open(fixtures / "scan_page.pdf")
    picture_ = src[0].get_pixmap(dpi=200).pil_image().rotate(rotation, expand=True)
    buffer = io.BytesIO()
    picture_.save(buffer, "PNG")
    src = pymupdf.open()
    turned = src.new_page(width=picture_.width * 0.36, height=picture_.height * 0.36)
    turned.insert_image(turned.rect, stream=buffer.getvalue())
    turned.set_rotation(rotation)
    scan = turned.get_images()[0][0]
    path = tmp_path / "scan.pdf"
    src.save(path)
    before, raw = src[0].get_pixmap(dpi=100).samples, src.xref_stream_raw(scan)
    engine.open("a", str(path), str(tmp_path / "w"))
    words = recognise(engine, ocr)
    engine.change("a", "ocr", pages=[[0, words]])
    out = tmp_path / "ocr.pdf"
    engine.save("a", str(out))

    again = pymupdf.open(out)
    assert again[0].get_pixmap(dpi=100).samples == before
    assert again.xref_stream_raw(again[0].get_images()[0][0]) == raw
    assert again[0].search_for("Klimaschutz") and again[0].search_for("Gescannter Brief")
    shown = pdfium.PdfDocument(out)[0].get_textpage().get_text_range()
    assert "Klimaschutz" in shown and "Gescannter Brief" in shown


def test_word_position_matches_the_scan(fixtures, engine, ocr, tmp_path):
    engine.open("a", str(fixtures / "scan_page.pdf"), str(tmp_path / "w"))
    words = recognise(engine, ocr)
    engine.change("a", "ocr", pages=[[0, words]])
    word = next(w for w in words if "Gescannter" in w["t"])
    rect = pymupdf.Rect(*word["q"][0], *word["q"][2])
    found = engine._doc("a").doc[0].search_for("Gescannter")[0]
    assert abs(pymupdf.Rect(found) & rect) / abs(found) > 0.75


def test_undo_and_repeating_never_double_the_text(fixtures, engine, ocr, tmp_path):
    engine.open("a", str(fixtures / "scan_page.pdf"), str(tmp_path / "w"))
    words = recognise(engine, ocr)
    doc, seen = engine._doc("a"), []
    for _ in range(2):  # recognised pages can be recognised again
        engine.change("a", "ocr", pages=[[0, words]])
        seen.append(len(doc.doc[0].search_for("Gescannter")))
    assert seen[0] == seen[1] > 0
    assert engine.ocr_image("a", 0)[0]["kind"] == "scan"
    engine.change("a", "ocr", pages=[[0, []]])
    assert not doc.doc[0].get_text().strip()
    for _ in range(3):
        engine.change("a", "undo")
    assert not doc.doc[0].get_text().strip()


def test_recognised_text_is_edited_as_part_of_the_scan(fixtures, engine, ocr, tmp_path):
    engine.open("a", str(fixtures / "scan_page.pdf"), str(tmp_path / "w"))
    engine.change("a", "ocr", pages=[[0, recognise(engine, ocr)]])
    shown = describe(engine._doc("a").doc, 0)
    assert all("scan" in r for r in shown["runs"]) and not shown["objects"]


def test_a_page_with_real_text_is_left_alone(fixtures, engine, tmp_path):
    engine.open("a", str(fixtures / "base14_text.pdf"), str(tmp_path / "w"))
    info, data = engine.ocr_image("a", 0)
    assert info["kind"] == "text" and not data


def test_only_the_picture_on_a_mixed_page_is_missing(fixtures, engine, ocr, tmp_path):
    from pdfunleashed.domain.ocr import without_native

    scan = pymupdf.open(fixtures / "scan_page.pdf")
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((60, 700), "Echter Text unter dem Scan", fontsize=14)
    page.insert_image(pymupdf.Rect(60, 60, 500, 600), pixmap=scan[0].get_pixmap(dpi=200))
    path = tmp_path / "mixed.pdf"
    doc.save(path)
    engine.open("a", str(path), str(tmp_path / "w"))
    info, _ = engine.ocr_image("a", 0)
    assert info["kind"] == "mixed"
    words = without_native(recognise(engine, ocr), info["native"])
    engine.change("a", "ocr", pages=[[0, words]])
    text = engine._doc("a").doc[0].get_text()
    assert "Klimaschutz" in text and text.count("Echter") == 1


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_a_page_lying_on_its_side_is_recognised(fixtures, ocr, turn):
    pix = pymupdf.open(fixtures / "scan_page.pdf")[0].get_pixmap(dpi=200)
    upright = picture({"h": pix.h, "w": pix.w}, pix.samples)
    found = ocr.recognize(np.ascontiguousarray(np.rot90(upright, turn // 90)))
    assert found.turn == turn and "Klimaschutz" in found.text
    word = next(w for w in found.words if w["t"].startswith("Gescannter"))
    xs = [q[0] for q in word["q"]]
    assert min(xs) >= 0 and max(xs) <= (pix.h if turn % 180 else pix.w)


def small_photos(fixtures, path, turn=0):
    """A report: real text, and two small photos with small print in them."""
    scan = pymupdf.open(fixtures / "scan_page.pdf")[0].get_pixmap(dpi=200)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((60, 60), "Bericht mit Fotos", fontsize=14)
    page.insert_image(pymupdf.Rect(60, 100, 160, 241), pixmap=scan)
    page.insert_image(pymupdf.Rect(300, 100, 400, 241), pixmap=scan)
    page.insert_image(pymupdf.Rect(500, 20, 520, 48), pixmap=scan)  # an icon
    page.set_rotation(turn)
    doc.save(path)


@pytest.mark.parametrize("turn", [0, 90])
def test_small_photos_are_read_one_by_one(fixtures, engine, ocr, tmp_path, turn):
    path = tmp_path / "fotos.pdf"
    small_photos(fixtures, path, turn)
    engine.open("a", str(path), str(tmp_path / "w"))
    info, data = engine.ocr_image("a", 0)
    assert info["kind"] == "mixed" and len(info["pictures"]) == 2 and not data
    clip = info["pictures"][0]
    info, data = engine.ocr_image("a", 0, clip=clip)
    assert info["w"] > 1500  # as sharp as the photo, not as the page
    assert (info["x"], info["y"]) == pytest.approx(clip[:2], abs=0.2)
    if not turn:
        assert "Klimaschutz" in ocr.recognize(picture(info, data)).text
