"""Passwords, document properties and cutting, on files that are opened again."""

import pymupdf
import pytest

from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.errors import PdfError

PW = {"user": "öffnen1", "owner": "", "rights": ["print", "copy", "change"]}


@pytest.fixture
def opened(tmp_path):
    engines = []

    def go(**save):
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), "Oben bleibt")
        page.insert_text((72, 140), "Mitte verschwindet")
        page.insert_text((72, 180), "Unten bleibt")
        doc.set_metadata({"title": "Alt", "author": "Muster"})
        file = tmp_path / "in.pdf"
        doc.save(file, **save)
        e = PdfEngine()
        e.open("s", str(file), str(tmp_path / "work"), save.get("user_pw"))
        engines.append(e)
        return e

    yield go
    for e in engines:
        e.close("s")


def test_protected_copy_needs_the_password(opened, tmp_path):
    e, out = opened(), tmp_path / "out.pdf"
    e.protect("s", str(out), PW)
    doc = pymupdf.open(out)
    assert doc.needs_pass and not doc.authenticate("falsch")
    assert doc.authenticate("öffnen1")
    assert "AES" in doc.metadata["encryption"] and "256" in doc.metadata["encryption"]
    assert "Oben bleibt" in doc[0].get_text()
    assert b"Muster" not in out.read_bytes()


def test_limited_rights_need_the_owner_password(opened, tmp_path):
    e, out = opened(), tmp_path / "out.pdf"
    e.protect("s", str(out), {"user": "lesen1", "owner": "alles1", "rights": ["print"]})
    doc = pymupdf.open(out)
    assert doc.authenticate("lesen1") == 2
    assert doc.permissions & pymupdf.PDF_PERM_PRINT
    assert not doc.permissions & pymupdf.PDF_PERM_MODIFY
    assert not doc.permissions & pymupdf.PDF_PERM_COPY
    assert doc.authenticate("alles1") == 4


def test_limited_user_cannot_remove_the_protection(tmp_path, opened):
    e = opened(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="lesen1", owner_pw="alles1",
               permissions=pymupdf.PDF_PERM_PRINT)  # fmt: skip
    for values in (None, PW):
        with pytest.raises(PdfError) as err:
            e.protect("s", str(tmp_path / "out.pdf"), values)
        assert err.value.code == "protected"
    assert not (tmp_path / "out.pdf").exists()


def test_password_removed(tmp_path, opened):
    e = opened(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="geheim", owner_pw="geheim")
    out = tmp_path / "out.pdf"
    e.protect("s", str(out), None)
    doc = pymupdf.open(out)
    assert not doc.needs_pass and "Oben bleibt" in doc[0].get_text()


def test_nothing_to_remove(tmp_path, opened):
    with pytest.raises(PdfError) as err:
        opened().protect("s", str(tmp_path / "out.pdf"), None)
    assert err.value.code == "nothing"


def test_original_is_never_the_target(tmp_path, opened):
    e = opened()
    before = (tmp_path / "in.pdf").read_bytes()
    with pytest.raises(PdfError):
        e.protect("s", str(tmp_path / "in.pdf"), PW)
    assert (tmp_path / "in.pdf").read_bytes() == before


def test_failed_copy_leaves_the_old_one(tmp_path, opened, monkeypatch):
    e, out = opened(), tmp_path / "out.pdf"
    out.write_bytes(b"alt")
    monkeypatch.setattr("pdfunleashed.infrastructure.pdf.document.is_encrypted", lambda _d: False)
    with pytest.raises(PdfError):
        e.protect("s", str(out), PW)
    assert out.read_bytes() == b"alt"
    assert not list(tmp_path.glob("*.tmp"))


def test_properties_change_undo_and_save(tmp_path, opened):
    e = opened()
    found = e.properties("s")
    assert (found["title"], found["author"]) == ("Alt", "Muster")
    values = {"title": "Neu – ä", "author": "", "subject": "Thema", "keywords": ""}
    e.change("s", "properties", values=values)
    out = tmp_path / "out.pdf"
    e.save("s", str(out), overwrite=True)
    meta = pymupdf.open(out).metadata
    assert (meta["title"], meta["subject"], meta["author"]) == ("Neu – ä", "Thema", "")
    assert b"Muster" not in out.read_bytes()
    e.change("s", "undo")
    assert e.properties("s")["title"] == "Alt"


def test_save_tells_about_marks(tmp_path, opened):
    e, out = opened(), str(tmp_path / "out.pdf")
    assert not e.save("s", out, overwrite=True)["marked"]
    e.change("s", "mark", pages=[[0, [[60, 120, 300, 150]]]])
    assert e.save("s", out, overwrite=True)["marked"]


def cut(e, rect):
    return e.change("s", "edit", page=0, action="cut", args={"rect": rect})


def test_cut_really_removes(tmp_path, opened):
    e, out = opened(), tmp_path / "out.pdf"
    cut(e, [60, 120, 300, 150])
    e.save("s", str(out), overwrite=True)
    doc = pymupdf.open(out)
    text = doc[0].get_text()
    assert "Oben bleibt" in text and "Unten bleibt" in text and "verschwindet" not in text
    for xref in range(1, doc.xref_length()):
        assert b"verschwindet" not in (doc.xref_stream(xref) or b"")
    pix = doc[0].get_pixmap()
    assert all(pix.pixel(x, y) == (255, 255, 255) for x in range(60, 300, 3) for y in (130, 140))
    doc.close()
    e.change("s", "undo")
    e.save("s", str(out), overwrite=True)
    assert "verschwindet" in pymupdf.open(out)[0].get_text()


def test_cut_of_nothing_and_next_to_marks(opened):
    e = opened()
    with pytest.raises(PdfError) as err:
        cut(e, [60, 400, 300, 450])
    assert err.value.code == "nothing"
    e.change("s", "mark", pages=[[0, [[60, 80, 300, 110]]]])
    with pytest.raises(PdfError) as err:
        cut(e, [60, 120, 300, 150])
    assert err.value.code == "refused"
