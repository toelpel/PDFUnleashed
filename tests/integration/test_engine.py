import pymupdf
import pytest

from pdfunleashed.infrastructure.pdf.engine import PdfEngine as _Engine
from pdfunleashed.infrastructure.pdf.errors import PdfError


class PdfEngine(_Engine):
    """Every open gets a fresh working copy."""

    def __init__(self, root):
        super().__init__()
        self._root, self._n = root, 0

    def open(self, session, path, password=None):
        self._n += 1
        return super().open(session, path, str(self._root / str(self._n)), password)


@pytest.fixture
def engine(tmp_path):
    e = PdfEngine(tmp_path / "work")
    yield e
    e.close("s")


def test_every_valid_fixture_opens_and_renders(engine, fixtures):
    for pdf in sorted(fixtures.glob("*.pdf")):
        if pdf.stem in ("encrypted", "damaged", "not_a_pdf"):
            continue
        info = engine.open("s", str(pdf))
        assert info["pages"], pdf.stem
        meta, data = engine.render("s", 0, 1.0)
        assert len(data) == meta["stride"] * meta["h"], pdf.stem
        engine.text("s", 0)


@pytest.mark.parametrize(
    ("name", "code"), [("not_a_pdf.pdf", "damaged"), ("fehlt.pdf", "not_found")]
)
def test_bad_files_give_a_clear_error(engine, fixtures, name, code):
    with pytest.raises(PdfError) as e:
        engine.open("s", str(fixtures / name))
    assert e.value.code == code


def test_truncated_file_is_either_flagged_or_refused(engine, fixtures):
    try:
        assert engine.open("s", str(fixtures / "damaged.pdf"))["repaired"]
    except PdfError as exc:
        assert exc.code == "damaged"


def test_password(engine, fixtures):
    path = str(fixtures / "encrypted.pdf")
    for password, code in ((None, "password_required"), ("falsch", "password_wrong")):
        with pytest.raises(PdfError) as e:
            engine.open("s", path, password)
        assert e.value.code == code
    assert engine.open("s", path, "geheim")["pages"]


def test_unicode_path(engine, fixtures, tmp_path):
    target = tmp_path / "Ünï çödé 文件 & Co.pdf"
    target.write_bytes((fixtures / "base14_text.pdf").read_bytes())
    assert engine.open("s", str(target))["pages"]


@pytest.mark.parametrize("name", ["cropbox_rotated", "rotated_page_90", "base14_text"])
@pytest.mark.parametrize("scale", [1.0, 1.7333, 2.6667])
@pytest.mark.parametrize("once", [False, True])
def test_tiles_join_seamlessly(engine, fixtures, name, scale, once):
    """Tiles must equal the same area of a full render, or zooming would show seams.
    ``once``: the full one drawn straight from the page, the tiles from its display list."""
    engine.open("s", str(fixtures / f"{name}.pdf"))
    meta, full = engine.render("s", 0, scale, once=once)
    clip = [100, 130, min(356, meta["w"]), min(386, meta["h"])]
    tmeta, tile = engine.render("s", 0, scale, clip)
    assert (tmeta["w"], tmeta["h"]) == (clip[2] - clip[0], clip[3] - clip[1])
    for y in range(tmeta["h"]):
        start = (y + clip[1]) * meta["stride"] + clip[0] * 3
        row = tile[y * tmeta["stride"] : y * tmeta["stride"] + tmeta["w"] * 3]
        assert row == full[start : start + tmeta["w"] * 3], y


def test_render_size_is_limited(engine, fixtures):
    engine.open("s", str(fixtures / "base14_text.pdf"))
    with pytest.raises(PdfError) as e:
        engine.render("s", 0, 50)
    assert e.value.code == "too_large"


def test_text_positions_are_in_unrotated_page_space(engine, fixtures):
    boxes = []
    for rot in (90, 180, 270):
        engine.open("s", str(fixtures / f"rotated_page_{rot}.pdf"))
        line = next(ln for ln in engine.text("s", 0) if ln["t"].startswith("Kontroll"))
        boxes.append(line["r"][0])
    assert boxes[0] == boxes[1] == boxes[2]


def test_page_operations_round_trip(fixtures, tmp_path):
    """PRD 13.4 spike: reorder, insert, rotate, delete, save, reopen; text and links survive."""
    doc = pymupdf.open(fixtures / "links_and_widgets.pdf")
    doc.move_page(0, -1)
    doc.insert_pdf(pymupdf.open(fixtures / "base14_text.pdf"), start_at=0)
    doc[0].set_rotation(90)
    doc.new_page(1)
    doc.delete_page(1)
    out = tmp_path / "ops.pdf"
    doc.save(out, garbage=3, deflate=True)
    again = pymupdf.open(out)
    assert [p.get_text().split("\n")[0][:8] for p in again] == ["Rechnung", "Zweite S", "Siehe We"]
    assert again[0].rotation == 90
    assert again[2].get_links()[0]["uri"] == "https://example.org"
    assert [w.field_value for w in again[2].widgets()] == ["Muster"]
    assert again.embfile_names() == ["notiz.txt"]
    assert {t[1]: t[2] for t in again.get_toc()} == {"Anfang": 3, "Zweite": 2}


SEARCHED = ["ligatures", "unicode_text", "rtl_text", "two_columns", "outline_50_pages",
            "rotated_page_90", "multiline_tight", "type3_font"]  # fmt: skip


@pytest.mark.parametrize("name", SEARCHED)
def test_search_finds_where_the_page_text_has_it(engine, fixtures, name):
    """What search marks are exactly the matches in the text the page shows, words of it found."""
    from pdfunleashed.domain.search import find
    from pdfunleashed.domain.text_selection import PageText

    engine.open("s", str(fixtures / f"{name}.pdf"))
    pages = list(range(len(engine._doc("s").describe()["pages"])))
    words = {w for n in pages[:3] for ln in engine.text("s", n) for w in ln["t"].split()}
    for query in [*sorted(words)[:12], "zzz kein Treffer"]:
        for case, whole in ((False, False), (True, True)):
            expected = []
            for n in pages:
                text = PageText(engine.text("s", n))
                if spans := find(text, query, case=case, words=whole):
                    expected.append([n, [text.rects(*s) for s in spans]])
            for _ in range(2):  # the second time from what the first one kept
                assert engine.search("s", query, pages, case, whole) == expected, query


def test_search_follows_changes_and_undo(engine, fixtures):
    engine.open("s", str(fixtures / "outline_50_pages.pdf"))

    def where(query):
        pages = list(range(engine._doc("s").doc.page_count))
        return [n for n, _ in engine.search("s", query, pages, False, True)]

    assert where("Kapitel 7") == [6]
    engine.change("s", "delete", pages=[0])
    assert where("Kapitel 7") == [5]
    assert where("Kapitel 1") == []  # its page is gone
    engine.change("s", "undo")
    assert where("Kapitel 7") == [6]
    assert where("Kapitel 1") == [0]


def test_thumbnails_do_not_push_the_tiles_of_another_page_out(engine, fixtures):
    """Thumbnails come between the tiles of the page in view; they must not cost it its list."""
    engine.open("s", str(fixtures / "outline_50_pages.pdf"))
    engine.render("s", 3, 2.0, [0, 0, 256, 256])
    kept = engine._display_list
    engine.render("s", 10, 0.2, once=True)
    assert engine._display_list is kept
    _, again = engine.render("s", 10, 0.2, once=True)
    assert again == engine._pixels(engine._page("s", 10).get_displaylist(), 0.2, None)[1]


def test_search_files_of_open_documents_and_on_disk_agree(engine, fixtures):
    path = str(fixtures / "outline_50_pages.pdf")
    engine.open("s", path)
    for query in ("erneuerbarer", "Kapitel 4"):
        on_disk = engine.search_file(query, path=path)
        assert engine.search_file(query, session="s") == on_disk
        assert engine.search_file(query, session="s") == on_disk
