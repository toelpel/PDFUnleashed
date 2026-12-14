"""Crop, paper size, repeating text and new files, checked on reopened PDFs."""

import shutil

import pymupdf
import pytest

from pdfunleashed.infrastructure.pdf import export, page_layout
from pdfunleashed.infrastructure.pdf.document import PdfDocument
from pdfunleashed.infrastructure.pdf.errors import PdfError
from pdfunleashed.infrastructure.pdf.page_edit import describe

LINE = {"place": "bc", "text": "Seite {seite} von {seiten}", "size": 10, "family": "sans",
        "color": "#000000", "opacity": 1.0}  # fmt: skip


@pytest.fixture
def make(tmp_path):
    """A document with ``count`` pages: text in the middle, a box, a link and a comment."""
    opened = []

    def go(count=3, rotation=0, size=(595, 842), crop=None, **save):
        path = tmp_path / f"d{len(opened)}.pdf"
        doc = pymupdf.open()
        for n in range(count):
            page = doc.new_page(width=size[0], height=size[1])
            page.insert_text((100, 200), f"Inhalt {n + 1}", fontsize=20)
            page.draw_rect((100, 300, 300, 400), fill=(1, 0, 0))
            page.add_highlight_annot(page.search_for("Inhalt"))
            if crop:
                page.set_cropbox(crop)
            page.set_rotation(rotation)
        doc.save(path, **save)
        doc.close()
        pdf = PdfDocument.open(path, tmp_path / f"s{len(opened)}", save.get("user_pw"))
        opened.append(pdf)
        return pdf

    yield go
    for pdf in opened:
        pdf.close()


def red(page) -> pymupdf.Rect:
    """Where the red box is, in points as seen."""
    pix = page.get_pixmap()
    hits = [
        (x, y) for y in range(0, pix.height, 2) for x in range(0, pix.width, 2)
        if pix.pixel(x, y) == (255, 0, 0)
    ]  # fmt: skip
    xs, ys = [x for x, _ in hits], [y for _, y in hits]
    return pymupdf.Rect(min(xs), min(ys), max(xs), max(ys))


# ------------------------------------------------------------------ crop
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("inner", [None, (20, 30, 560, 800)])
def test_crop_is_relative_to_what_is_seen(make, rotation, inner):
    pdf = make(1, rotation, crop=inner)
    before, size = red(pdf.doc[0]), pdf.doc[0].rect
    pdf.crop([0], [40, 20, 10, 30])
    page = pdf.doc[0]
    assert page.rect.width == pytest.approx(size.width - 50, abs=0.1)
    assert page.rect.height == pytest.approx(size.height - 50, abs=0.1)
    after = red(page)
    assert after.x0 == pytest.approx(before.x0 - 40, abs=3)
    assert after.y0 == pytest.approx(before.y0 - 20, abs=3)
    assert pdf.describe()["pages"][0]["rev"] == 1
    pdf.undo()
    assert pdf.doc[0].rect == size
    assert pdf.describe()["pages"][0]["rev"] == 2


def test_crop_can_be_taken_back_and_has_limits(make):
    pdf = make(2)
    pdf.crop([0, 1], [100, 100, 100, 100])
    pdf.crop([0], [-30, 0, 0, -500])  # wider again, but never beyond the sheet
    assert pdf.doc[0].rect.height == pytest.approx(742, abs=1)
    pdf.crop([0, 1], None)
    assert [p.rect.width for p in pdf.doc] == [595, 595]
    with pytest.raises(PdfError, match="zu klein"):
        pdf.crop([0], [300, 0, 300, 0])
    assert "Inhalt 1" in pdf.doc[0].get_text()


def test_margins_are_found(make):
    left, top, right, bottom = page_layout.content_margins(make(1).doc[0])
    assert left == pytest.approx(99, abs=3)
    assert 170 < top < 200
    assert right == pytest.approx(595 - 300, abs=4)
    assert bottom == pytest.approx(842 - 400, abs=4)


# ------------------------------------------------------------------ paper size
@pytest.mark.parametrize("rotation", [0, 90, 270])
def test_scaled_to_another_paper(make, rotation):
    pdf = make(1, rotation)
    pdf.edit(0, "add", {"objects": [{"type": "rect", "box": [10, 10, 60, 60]}]})
    pdf.resize([0], (420, 595), scale=True, turn=True)
    page = pdf.doc[0]
    portrait = rotation % 180 == 0
    assert (round(page.rect.width), round(page.rect.height)) == (
        (420, 595) if portrait else (595, 420)
    )
    assert red(page).width == pytest.approx(200 * 0.705 if portrait else 100 * 0.705, abs=5)
    assert "Inhalt 1" in page.get_text()
    annot = next(page.annots())
    word = page.search_for("Inhalt")[0]
    assert (annot.rect & word).get_area() > 0
    found = describe(pdf.doc, 0)
    assert len(found["objects"]) == 1  # still an object
    pdf.edit(0, "move", {"ids": [found["objects"][0]["id"]], "dx": 5, "dy": 5})


def test_larger_sheet_keeps_content_size_and_hidden_parts_hidden(make):
    pdf = make(1, crop=(90, 90, 500, 350))  # cuts the red box in half
    before = red(pdf.doc[0])
    pdf.resize([0], (842, 1191), scale=False, turn=True)
    after = red(pdf.doc[0])
    assert pdf.doc[0].rect.width == pytest.approx(1191, abs=1)
    assert (after.width, after.height) == (
        pytest.approx(before.width, abs=3), pytest.approx(before.height, abs=3),
    )  # fmt: skip
    pdf.undo()
    assert red(pdf.doc[0]) == before


# ------------------------------------------------------------------ repeating text
@pytest.mark.parametrize("rotation", [0, 90])
def test_page_numbers(make, rotation):
    pdf = make(3, rotation)
    pdf.repeat([1, 2], "number", [LINE], start=5)
    texts = [p.get_text() for p in pdf.doc]
    assert "Seite" not in texts[0]
    assert "Seite 5 von 6" in texts[1]
    assert "Seite 6 von 6" in texts[2]
    box = pymupdf.Rect(pdf.doc[1].search_for("Seite 5")[0]) * pdf.doc[1].rotation_matrix
    box.normalize()
    assert box.y0 > pdf.doc[1].rect.height * 0.9
    assert red(pdf.doc[1]).width > 50
    pdf.repeat([0, 1, 2], "number", [{**LINE, "text": "- {seite} -"}])
    texts = [p.get_text() for p in pdf.doc]
    assert "- 2 -" in texts[1]
    assert "Seite" not in texts[1]  # replaced, not stacked
    pdf.repeat([0], "number", [])
    assert all("- " not in p.get_text() for p in pdf.doc)
    with pytest.raises(PdfError, match="nichts vorhanden"):
        pdf.repeat([0], "number", [])


def test_watermark_lies_slanted_and_text_stays_editable(make, tmp_path):
    pdf = make(2)
    mark = {"place": "diagonal", "text": "ENTWURF", "opacity": 0.2, "color": "#ff0000",
            "bold": True, "family": "sans"}  # fmt: skip
    pdf.repeat([0, 1], "watermark", [mark])
    pdf.repeat([0], "header", [{**LINE, "place": "tl", "text": "{datei} {datum}"}])
    found = describe(pdf.doc, 0)
    assert [r["text"] for r in found["runs"]] == ["Inhalt 1"]
    assert {o["role"] for o in found["objects"]} == {"watermark", "header"}
    target = tmp_path / "out.pdf"
    pdf.save(target, overwrite=True)
    with pymupdf.open(target) as saved:
        assert "ENTWURF" in saved[0].get_text()
        assert "d0" in saved[0].get_text()
    pdf.repeat([0], "watermark", [])
    assert "ENTWURF" not in pdf.doc[1].get_text()
    assert "d0" in pdf.doc[0].get_text()


def test_bates_numbers_saved_and_replaced(make, tmp_path):
    pdf = make(3, 90)
    bates = {**LINE, "place": "br", "text": "MUSTER-{bates}", "digits": 6}
    pdf.repeat([0, 1, 2], "bates", [bates], start=41)
    pdf.repeat([0], "number", [LINE])  # another kind beside it stays
    target = tmp_path / "bates.pdf"
    pdf.save(target, overwrite=True)
    with pymupdf.open(target) as saved:
        texts = [p.get_text() for p in saved]
    assert ["MUSTER-000041" in texts[0], "MUSTER-000042" in texts[1]] == [True, True]
    assert "MUSTER-000043" in texts[2] and "Seite 1 von 1" in texts[0]
    box = pymupdf.Rect(pdf.doc[2].search_for("MUSTER")[0]) * pdf.doc[2].rotation_matrix
    box.normalize()
    assert box.x0 > pdf.doc[2].rect.width / 2 and box.y0 > pdf.doc[2].rect.height * 0.9
    pdf.repeat([0, 1, 2], "bates", [{**bates, "text": "A{bates}", "digits": 3}], start=1)
    assert "A001" in pdf.doc[0].get_text() and "MUSTER" not in pdf.doc[0].get_text()
    pdf.undo()
    assert "MUSTER-000041" in pdf.doc[0].get_text()


def test_bates_numbers_too_long_are_refused(make):
    pdf = make(2)
    with pytest.raises(PdfError):
        pdf.repeat([0, 1], "bates", [{**LINE, "text": "{bates}", "digits": 13}])
    with pytest.raises(PdfError):
        pdf.repeat([0, 1], "bates", [{**LINE, "text": "{bates}", "digits": 12}],
                   start=999_999_999_999)  # fmt: skip
    assert pdf.copy.undo_label is None


# ------------------------------------------------------------------ new files
def test_extract_leaves_nothing_of_other_pages(make, tmp_path):
    pdf = make(4)
    target = tmp_path / "teil.pdf"
    export.extract(pdf, [2, 0], target)
    with pymupdf.open(target) as doc:
        assert [p.get_text().split()[1] for p in doc] == ["3", "1"]
        for x in range(1, doc.xref_length()):
            if doc.xref_is_stream(x):
                assert b"Inhalt 2" not in doc.xref_stream(x)
    assert not list(tmp_path.glob(".*"))
    with pytest.raises(PdfError):
        export.extract(pdf, [9], target)
    assert target.exists()


def test_extract_keeps_the_password(make, tmp_path):
    pdf = make(2, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="geheim", owner_pw="chef")
    pdf.password = "geheim"
    with pytest.raises(PdfError):  # opened without the right to copy
        pdf._restricted, real = True, pdf.doc
        pdf.doc = type("D", (), {"permissions": 0, "page_count": 2})()
        try:
            export.extract(pdf, [0], tmp_path / "x.pdf")
        finally:
            pdf.doc, pdf._restricted = real, False
    export.extract(pdf, [1], tmp_path / "x.pdf")
    with pymupdf.open(tmp_path / "x.pdf") as doc:
        assert doc.needs_pass
        assert doc.authenticate("geheim")


def test_merge(make, fixtures, tmp_path):
    a, b = make(2), make(3)
    target = tmp_path / "alles.pdf"
    items = [{"path": p.copy.state.source} for p in (a, b)]
    items.append({"path": str(fixtures / "outline_50_pages.pdf")})
    assert export.merge(items, target) == 55
    with pymupdf.open(target) as doc:
        assert doc.page_count == 55
        assert doc.get_toc()[0] == [1, "d0", 1]
        assert doc.get_toc()[2][0] == 1
        assert any(entry[0] == 2 for entry in doc.get_toc())
        assert "Inhalt 3" in doc[4].get_text()
    with pytest.raises(PdfError, match=r"fehlt\.pdf"):
        export.merge([{"path": str(tmp_path / "fehlt.pdf")}], target)
    assert pymupdf.open(target).page_count == 55  # a failure keeps the old file


def test_pictures_and_text(make, tmp_path):
    pdf = make(1)
    for name in ("seite.png", "seite.jpg"):
        export.picture(pdf, 0, tmp_path / name, 144)
        pix = pymupdf.Pixmap(str(tmp_path / name))
        assert (pix.width, pix.height, pix.xres) == (1190, 1684, 144)
    with pytest.raises(PdfError, match="zu gross"):
        export.picture(pdf, 0, tmp_path / "x.png", 1200 + 1)
    assert export.plain_text(pdf, [0], tmp_path / "text.txt") == len("Inhalt 1")
    assert (tmp_path / "text.txt").read_text(encoding="utf-8").strip() == "Inhalt 1"
    folder = tmp_path / "weg"
    folder.mkdir()
    shutil.rmtree(folder)
    with pytest.raises(PdfError, match="geschrieben"):
        export.plain_text(pdf, [0], folder / "t.txt")
