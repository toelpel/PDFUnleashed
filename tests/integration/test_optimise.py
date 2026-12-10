"""Smaller files (X02): no loss where none is promised, readable everywhere."""

import io

import pymupdf
import pytest
from PIL import Image

from pdfunleashed.infrastructure.pdf import optimise
from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.errors import PdfError


def photo(w=1800, h=1200, fmt="JPEG", mode="RGB"):
    im = Image.effect_noise((w // 8, h // 8), 60).resize((w, h)).convert(mode)
    out = io.BytesIO()
    im.save(out, fmt, **({"quality": 95} if fmt == "JPEG" else {}))
    return out.getvalue()


@pytest.fixture
def engine(tmp_path):
    e = PdfEngine()

    def go(doc, **save):
        file = tmp_path / "in.pdf"
        doc.save(file, **save)
        e.open("s", str(file), str(tmp_path / "w"), save.get("owner_pw"))
        return e

    yield go
    e.close("s")


def report():
    doc = pymupdf.open()
    for n in range(2):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 60), f"Seite {n + 1}")
        page.insert_image((50, 100, 400, 333), stream=photo())
    doc.set_metadata({"title": "Titel"})
    doc.set_toc([[1, "Eins", 1]])
    return doc


def test_without_loss_nothing_changes(engine, tmp_path):
    doc = report()
    doc[0].insert_image((50, 400, 400, 633), stream=photo(fmt="BMP"))
    e = engine(doc)  # the bitmap is not compressed
    r = e.optimise("s", "exact")
    out = tmp_path / "out.pdf"
    e.optimise_save("s", "exact", str(out))
    assert out.stat().st_size == r["after"] < r["before"]
    new = pymupdf.open(out)
    for a, b in zip(pymupdf.open(tmp_path / "in.pdf"), new, strict=True):
        assert a.get_pixmap(dpi=100).samples == b.get_pixmap(dpi=100).samples
    assert new.metadata["title"] == "Titel" and new.get_toc() == [[1, "Eins", 1]]


def test_smaller_pictures(engine, tmp_path):
    doc = report()
    e = engine(doc)
    sizes = {lv: e.optimise("s", lv)["after"] for lv in optimise.LEVELS}
    assert sizes["small"] < sizes["good"] < sizes["exact"]
    out = tmp_path / "out.pdf"
    e.optimise_save("s", "small", str(out))
    new = pymupdf.open(out)
    assert new.page_count == 2 and "Seite 2" in new[1].get_text()
    w, h = new.get_page_images(0)[0][2:4]
    assert 500 < w < 1000 and h < 700
    a, b = (d[0].get_pixmap(dpi=72).samples for d in (doc, new))
    assert sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a) < 3


@pytest.mark.parametrize("level", optimise.LEVELS)
def test_every_fixture(fixtures, tmp_path, level):
    """It works, or it refuses; a wrong file never comes out."""
    for k, file in enumerate(sorted(fixtures.glob("*.pdf"))):
        e = PdfEngine()
        try:
            e.open("s", str(file), str(tmp_path / f"w{k}"), None)
        except PdfError:
            continue
        try:
            e.optimise("s", level)
            e.optimise_save("s", level, str(tmp_path / f"{k}.pdf"))
        except PdfError as exc:
            assert exc.code in ("signed", "failed"), (file.name, str(exc))
            continue
        else:
            old, new = pymupdf.open(file), pymupdf.open(tmp_path / f"{k}.pdf")
            if old.needs_pass:
                continue
            assert old.page_count == new.page_count
            assert [p.get_text() for p in old] == [p.get_text() for p in new], file.name
        finally:
            e.close("s")


def test_password_stays(engine, tmp_path):
    e = engine(
        report(), encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="geheim", user_pw="geheim"
    )
    e.optimise("s", "good")
    e.optimise_save("s", "good", str(tmp_path / "out.pdf"))
    doc = pymupdf.open(tmp_path / "out.pdf")
    assert doc.needs_pass and doc.authenticate("geheim")


def test_signed_is_refused(fixtures, tmp_path):
    e = PdfEngine()
    e.open("s", str(fixtures / "signed_flag.pdf"), str(tmp_path / "w"), None)
    with pytest.raises(PdfError) as err:
        e.optimise("s", "exact")
    assert err.value.code == "signed"
    e.close("s")


def test_damage_is_noticed(engine, monkeypatch):
    monkeypatch.setattr(
        pymupdf.Document, "rewrite_images", lambda doc, **_: doc[0].clean_contents() or
        doc.update_stream(doc[0].get_contents()[0], b"")
    )  # fmt: skip
    with pytest.raises(PdfError) as err:
        engine(report()).optimise("s", "good")
    assert err.value.code == "invalid"


def test_original_and_work_stay(engine, tmp_path):
    e = engine(report())
    before = (tmp_path / "in.pdf").read_bytes()
    e.optimise("s", "small")
    with pytest.raises(PdfError):
        e.optimise_save("s", "small", str(tmp_path / "in.pdf"))
    assert (tmp_path / "in.pdf").read_bytes() == before
    e.optimise_drop("s")
    assert not list((tmp_path / "w").glob("small-*"))
