"""Changing the text inside a scan."""

import io

import pymupdf
import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")
from PIL import Image  # noqa: E402

from pdfunleashed.infrastructure.pdf.engine import PdfEngine  # noqa: E402
from pdfunleashed.infrastructure.pdf.errors import PdfError  # noqa: E402

LINES = ("Rechnung 2025", "Betrag CHF 185.00", "Vielen Dank")
SIZE, LEFT = 14, 60
F = pymupdf.Font("tiro")


def baseline(n):
    return 120 + 40 * n


def words():
    out = []
    for n, line in enumerate(LINES):
        x = LEFT
        for w in line.split():
            width = F.text_length(w, SIZE)
            y0, y1 = baseline(n) - 13, baseline(n) + 5
            out.append({"t": w, "c": 1.0, "l": n,
                        "q": [[x, y0], [x + width, y0], [x + width, y1], [x, y1]]})  # fmt: skip
            x += width + F.text_length(" ", SIZE)
    return out


def page_image(noise=6, rule=False, busy=False):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    tw = pymupdf.TextWriter(page.rect)
    for n, line in enumerate(LINES):
        tw.append((LEFT, baseline(n)), line, font=F, fontsize=SIZE)
    tw.write_text(page)
    if rule:
        page.draw_line((50, baseline(1) - 4), (300, baseline(1) - 4), width=1)
    pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    grey = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w).astype(np.int16)
    rng = np.random.default_rng(1)
    if busy:
        grey = np.minimum(grey, rng.integers(0, 255, grey.shape))
    grey = np.clip(grey - 12 + rng.normal(0, noise, grey.shape), 0, 255).astype(np.uint8)
    return Image.fromarray(grey)


def data(kind, **kw):
    image, out = page_image(**kw), io.BytesIO()
    if kind == "jpeg":
        image.convert("RGB").save(out, "JPEG", quality=75)
    elif kind == "bits":
        image.point(lambda v: 255 * (v > 128)).convert("1").save(out, "PNG")
    else:
        image.save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def scan(tmp_path):
    engine = PdfEngine()

    def go(kind="jpeg", pages=1, **kw):
        doc, xref = pymupdf.open(), 0
        for _ in range(pages):
            page = doc.new_page(width=595, height=842)
            xref = page.insert_image(
                page.rect, stream=data(kind, **kw) if not xref else None, xref=xref
            )
        path = tmp_path / "scan.pdf"
        doc.save(path)
        engine.open("a", str(path), str(tmp_path / "w"))
        engine.change("a", "ocr", pages=[[n, words()] for n in range(pages)])
        return engine

    yield go
    engine.close("a")


def edit(engine, line, text, **kw):
    args = {"line": line, "text": text, **kw}
    return engine.change("a", "edit", page=0, action="scan_text", args=args)


def pixels(engine, page=0):
    pix = engine._doc("a").doc[page].get_pixmap(dpi=144, colorspace=pymupdf.csGRAY)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride).astype(int)


@pytest.mark.parametrize("kind", ["jpeg", "png", "bits"])
def test_a_line_is_replaced(scan, kind):
    engine = scan(kind)
    before = pixels(engine)
    edit(engine, 1, "Betrag CHF 210.00")
    after, doc = pixels(engine), engine._doc("a").doc
    text = doc[0].get_text()
    assert "210.00" in text and "185.00" not in text and "Rechnung" in text
    away = np.abs(after - before)
    away[2 * (baseline(1) - 30) : 2 * (baseline(1) + 20)] = 0
    assert away.max() <= 10
    # The picture itself no longer holds the letters.
    image = doc.extract_image(doc[0].get_images()[0][0])
    grey = np.array(Image.open(io.BytesIO(image["image"])).convert("L"))
    s = grey.shape[0] / 842
    strip = grey[round((baseline(1) - 12) * s) : round((baseline(1) + 4) * s), : round(200 * s)]
    assert strip.min() > 150
    made = next(o for o in engine.contents("a", 0)["objects"])
    assert made["family"] == "serif" and not made["bold"]
    assert made["size"] == pytest.approx(SIZE, rel=0.04)
    x, y = doc[0].search_for("Betrag")[0].tl
    assert x == pytest.approx(LEFT, abs=1.5) and y == pytest.approx(baseline(1) - 13, abs=4)


def test_undo_brings_the_scan_back(scan):
    engine = scan()
    before = pixels(engine)
    edit(engine, 0, "")
    assert (pixels(engine) != before).any()
    engine.change("a", "undo")
    assert (pixels(engine) == before).all()


def test_other_pages_with_the_same_picture_keep_it(scan):
    engine = scan(pages=2)
    other = pixels(engine, 1)
    edit(engine, 0, "Offerte 2026")
    assert (pixels(engine, 1) == other).all()


def test_several_lines_one_after_the_other(scan):
    engine = scan()
    for n, text in enumerate(("Offerte 2026", "Betrag CHF 7.00", "Danke")):
        edit(engine, n, text)
    assert engine._doc("a").doc[0].get_text().split() == [
        "Offerte", "2026", "Betrag", "CHF", "7.00", "Danke",
    ]  # fmt: skip
    runs = engine.contents("a", 0)["runs"]
    assert not runs  # all of it is real text now


@pytest.mark.parametrize("kw", [{"rule": True}, {"busy": True}])
def test_unsafe_lines_are_refused(scan, kw):
    engine = scan("png", **kw)
    before = pixels(engine)
    with pytest.raises(PdfError) as error:
        edit(engine, 1, "Neu")
    assert error.value.code == "refused"
    assert (pixels(engine) == before).all()


def test_too_long_text_is_refused(scan):
    with pytest.raises(PdfError, match="zu lang"):
        edit(scan(), 1, "Sehr lang " * 20)


def test_the_font_can_be_chosen(scan):
    engine = scan()
    edit(engine, 1, "Neu", family="mono", bold=True)
    made = engine.contents("a", 0)["objects"][0]
    assert (made["family"], made["bold"]) == ("mono", True)


def test_recognised_lines_are_offered_like_text(scan):
    runs = scan().contents("a", 0)["runs"]
    assert [r["text"] for r in runs] == list(LINES) and all("scan" in r for r in runs)
