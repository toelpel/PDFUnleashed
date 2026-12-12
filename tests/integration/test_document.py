"""Page operations, undo, saving and recovery on real files, always checked after reopening."""

import hashlib
import os
import shutil

import pymupdf
import pypdfium2
import pytest
from PIL import Image, ImageOps

from pdfunleashed.infrastructure.pdf import document as document_module
from pdfunleashed.infrastructure.pdf.document import PdfDocument
from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.errors import PdfError
from pdfunleashed.infrastructure.storage import working_copy
from pdfunleashed.infrastructure.storage.working_copy import WorkingCopy

BAD = {"encrypted", "damaged", "not_a_pdf"}


def shots(doc):
    return [hashlib.md5(p.get_pixmap(dpi=36).samples).hexdigest() for p in doc]


def words(doc):
    return [p.get_text().split() for p in doc]


@pytest.fixture
def make(fixtures, tmp_path):
    """Open a copy of a fixture; returns the document and the path of its 'original'."""
    docs = []

    def go(name, password=None):
        n = len(docs)
        path = tmp_path / f"Übung {n}.pdf"
        shutil.copyfile(fixtures / f"{name}.pdf", path)
        doc = PdfDocument.open(path, tmp_path / f"work{n}", password)
        docs.append(doc)
        return doc, path

    yield go
    for doc in docs:
        doc.close()


@pytest.fixture
def numbered(tmp_path):
    """Eight pages of different sizes showing their number."""
    src = pymupdf.open()
    for i in range(8):
        src.new_page(width=300 + i, height=400).insert_text((50, 80), f"Seite{i}", fontsize=20)
    path = tmp_path / "acht.pdf"
    src.save(path)
    doc = PdfDocument.open(path, tmp_path / "work", None)
    yield doc, path
    doc.close()


def order(doc):
    return [int(p.get_text().strip().removeprefix("Seite") or -1) for p in doc.doc]


# ------------------------------------------------------------------ operations
def test_move_matches_a_plain_list(numbered):
    doc, _ = numbered
    for chosen, before, expected in (
        ([0], 8, [1, 2, 3, 4, 5, 6, 7, 0]),
        ([7], 0, [0, 1, 2, 3, 4, 5, 6, 7]),
        ([1, 3, 6], 4, [0, 2, 1, 3, 6, 4, 5, 7]),
        ([0, 1], 1, [0, 2, 1, 3, 6, 4, 5, 7]),
        ([5, 6, 7], 0, [4, 5, 7, 0, 2, 1, 3, 6]),
    ):
        select = doc.move(chosen, before)
        assert order(doc) == expected
        assert len(select) == len(chosen)


@pytest.mark.parametrize("reverse, expected", [
    (True, [0, 7, 1, 6, 2, 5, 3, 4]),  # the stack was turned over: backs come last to first
    (False, [0, 4, 1, 5, 2, 6, 3, 7]),
])  # fmt: skip
def test_fronts_and_backs_are_interleaved(numbered, tmp_path, reverse, expected):
    doc, _ = numbered
    sizes = [doc.doc[n].rect.width for n in range(8)]
    assert doc.interleave(reverse) == list(range(8))
    assert order(doc) == expected
    assert doc.copy.undo_label == "Vorder- und Rückseiten mischen"
    target = tmp_path / "gemischt.pdf"
    doc.doc.save(target)
    with pymupdf.open(target) as again:  # every page keeps its own size
        assert [int(p.get_text().strip().removeprefix("Seite")) for p in again] == expected
        assert [p.rect.width for p in again] == [sizes[n] for n in expected]
    doc.undo()
    assert order(doc) == list(range(8))


def test_an_odd_number_of_pages_cannot_be_interleaved(numbered):
    doc, _ = numbered
    doc.delete([7])
    with pytest.raises(PdfError, match="gerade Anzahl"):
        doc.interleave(True)
    assert order(doc) == list(range(7))


def test_delete_duplicate_insert_rotate(numbered, fixtures):
    doc, _ = numbered
    doc.delete([1, 2])
    assert order(doc) == [0, 3, 4, 5, 6, 7]
    assert doc.duplicate([0, 2]) == [3, 4]
    assert order(doc) == [0, 3, 4, 0, 4, 5, 6, 7]
    assert doc.insert_blank(8, 200, 100, 2) == [8, 9]
    assert order(doc)[8:] == [-1, -1]
    assert doc.insert_file(0, fixtures / "outline_50_pages.pdf", [4, 2], None) == [0, 1]
    assert [doc.doc[n].get_text()[:9] for n in (0, 1)] == ["Kapitel 5", "Kapitel 3"]
    doc.rotate([2], -90)
    assert doc.doc[2].rotation == 270
    assert doc.doc[3].rotation == 0


def test_duplicate_is_independent(numbered):
    doc, _ = numbered
    doc.duplicate([0])
    doc.rotate([0], 90)
    assert [doc.doc[n].rotation for n in (0, 1)] == [90, 0]


def test_last_page_cannot_be_deleted(numbered):
    doc, _ = numbered
    with pytest.raises(PdfError) as e:
        doc.delete(range(8))
    assert e.value.code == "last_page"
    assert order(doc) == list(range(8))


@pytest.mark.parametrize("call", [
    lambda d: d.rotate([99], 90), lambda d: d.rotate([0], 45), lambda d: d.delete([]),
    lambda d: d.move([0], 99), lambda d: d.insert_blank(0, 1, 1), lambda d: d.delete([-1]),
])  # fmt: skip
def test_invalid_requests_change_nothing(numbered, call):
    doc, _ = numbered
    with pytest.raises(PdfError):
        call(doc)
    assert not doc.copy.dirty
    assert order(doc) == list(range(8))


def test_links_outline_forms_and_attachments_survive(make):
    doc, path = make("links_and_widgets")
    doc.move([0], 2)
    doc.duplicate([1])
    doc.save(path, overwrite=False)
    again = pymupdf.open(path)
    assert [t[2] for t in again.get_toc()] == [2, 1]
    assert again[1].get_links()[0]["uri"] == "https://example.org"
    assert again.embfile_names() == ["notiz.txt"]
    assert again.metadata["title"] == "Testdokument"
    names = [w.field_name for p in again for w in p.widgets()]
    assert len(names) == 2
    assert len(set(names)) == 2, "a copied form field must not share its name"


def test_page_labels_stay_with_their_page(tmp_path):
    src = pymupdf.open()
    for _ in range(4):
        src.new_page()
    rules = f"<</Nums[0<</S/r>>2<</S/D/P{pymupdf.get_pdf_str('A-')}>>]>>"
    src.xref_set_key(src.pdf_catalog(), "PageLabels", rules)
    src.save(tmp_path / "l.pdf")
    doc = PdfDocument.open(tmp_path / "l.pdf", tmp_path / "w", None)
    assert [p.get_label() for p in doc.doc] == ["i", "ii", "A-1", "A-2"]
    doc.move([2], 0)
    doc.delete([1])
    doc.insert_blank(0, 100, 100)
    assert [p.get_label() for p in doc.doc] == ["1", "A-1", "ii", "A-2"]
    doc.close()


def test_unreadable_page_labels_are_refused(tmp_path):
    src = pymupdf.open()
    src.new_page()
    src.xref_set_key(src.pdf_catalog(), "PageLabels", r"<</Nums[0<</S/D/P(A-\()>>]>>")
    src.save(tmp_path / "l.pdf")
    doc = PdfDocument.open(tmp_path / "l.pdf", tmp_path / "w", None)
    with pytest.raises(PdfError) as e:
        doc.duplicate([0])
    assert e.value.code == "unsupported"
    doc.close()


def test_inherited_page_attributes_survive(tmp_path):
    """MediaBox, Rotate and Resources may live on a parent node of the page tree."""
    src = pymupdf.open()
    for i in range(4):
        src.new_page(width=300, height=500).insert_text((50, 80), f"Seite{i}")
    root = int(src.xref_get_key(src.pdf_catalog(), "Pages")[1].split()[0])
    kids = [src.page_xref(i) for i in range(4)]
    node = src.get_new_xref()
    src.update_object(
        node,
        f"<</Type/Pages/Parent {root} 0 R/Count 2/MediaBox[0 0 300 500]/Rotate 90"
        f"/Kids[{kids[0]} 0 R {kids[1]} 0 R]>>",
    )
    for x in kids[:2]:
        src.xref_set_key(x, "MediaBox", "null")
        src.xref_set_key(x, "Rotate", "null")
        src.xref_set_key(x, "Parent", f"{node} 0 R")
    src.xref_set_key(root, "Kids", f"[{node} 0 R {kids[2]} 0 R {kids[3]} 0 R]")
    src.save(tmp_path / "n.pdf")
    doc = PdfDocument.open(tmp_path / "n.pdf", tmp_path / "w", None)
    before = shots(doc.doc)
    doc.move([0], 4)
    doc.duplicate([0])
    assert shots(doc.doc) == [before[1], before[1], before[2], before[3], before[0]]
    doc.save(tmp_path / "out.pdf", overwrite=True)
    assert shots(pymupdf.open(tmp_path / "out.pdf"))[-1] == before[0]
    doc.close()


def test_pages_come_from_another_session(numbered, fixtures, tmp_path):
    engine = PdfEngine()
    for s, name in (("a", "base14_text"), ("b", "outline_50_pages")):
        engine.open(s, str(fixtures / f"{name}.pdf"), str(tmp_path / s))
    out = engine.change("a", "session", at=1, source="b", pages=[9])
    assert out["select"] == [1]
    assert engine.text("a", 1)[0]["t"] == "Kapitel 10"
    out = engine.change("b", "session", at=0, source="b", pages=[1, 0])
    assert len(out["pages"]) == 52
    assert engine.text("b", 0)[0]["t"] == "Kapitel 2"
    for s in "ab":
        engine.close(s)


@pytest.mark.parametrize("orientation", [1, 3, 6, 8])
def test_photos_appear_upright(numbered, tmp_path, orientation):
    doc, _ = numbered
    img = Image.new("RGB", (80, 40), "white")
    img.paste((255, 0, 0), (0, 0, 20, 20))
    exif = Image.Exif()
    exif[0x0112] = orientation
    path = tmp_path / "foto.jpg"
    img.save(path, exif=exif, quality=95)
    doc.insert_images(0, [path], None)
    page = doc.doc[0]
    expected = ImageOps.exif_transpose(Image.open(path))
    assert (page.rect.width > page.rect.height) == (expected.width > expected.height)
    pix = page.get_pixmap()
    got = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).resize(expected.size)
    for x, y in ((8, 8), (-8, 8), (8, -8), (-8, -8)):
        at = (x % expected.width, y % expected.height)
        assert (
            sum(abs(a - b) for a, b in zip(got.getpixel(at), expected.getpixel(at), strict=True))
            < 60
        )
    # The JPEG itself is embedded unchanged, not recompressed.
    xref = page.get_images()[0][0]
    assert doc.doc.xref_stream_raw(xref) == path.read_bytes()


def test_images_fit_the_paper_and_bad_ones_change_nothing(numbered, tmp_path):
    doc, _ = numbered
    good, bad = tmp_path / "a.png", tmp_path / "b.png"
    Image.new("RGBA", (200, 100), (0, 0, 255, 128)).save(good)
    bad.write_bytes(b"kein Bild")
    doc.insert_images(8, [good], (595, 842))
    assert doc.doc[8].rect[2:] == (842, 595)
    with pytest.raises(PdfError) as e:
        doc.insert_images(0, [good, bad], None)
    assert e.value.code == "bad_image"
    assert doc.doc.page_count == 9


# ------------------------------------------------------------------ undo
def edit_steps(fixtures):
    return (
        lambda d: d.rotate([0], 90),
        lambda d: d.duplicate([0]),
        lambda d: d.insert_blank(0, 300, 300),
        lambda d: d.move([0], 2),
        lambda d: d.insert_file(1, fixtures / "links_and_widgets.pdf", None, None),
        lambda d: d.delete([0]),
    )


def test_every_fixture_undoes_redoes_and_saves(make, fixtures):
    """The central promise: every step of every document can be taken back exactly."""
    names = [f.stem for f in fixtures.glob("*.pdf") if f.stem != "not_a_pdf"]
    assert len(names) >= 30
    for name in names:
        doc, path = make(name, "geheim" if name == "encrypted" else None)
        seen = [shots(doc.doc)]
        for step in edit_steps(fixtures):
            step(doc)
            seen.append(shots(doc.doc))
        for expected in reversed(seen[:-1]):
            doc.undo()
            assert shots(doc.doc) == expected, name
        assert doc.copy.undo_label is None
        for expected in seen[1:]:
            doc.redo()
            assert shots(doc.doc) == expected, name
        assert doc.copy.redo_label is None
        doc.save(path, overwrite=False)
        again = pymupdf.open(path)
        assert bool(again.needs_pass) == (name == "encrypted")
        if again.needs_pass:
            again.authenticate("geheim")
        assert shots(again) == seen[-1], name
        assert not again.is_repaired
        other = pypdfium2.PdfDocument(path, password="geheim" if name == "encrypted" else None)
        assert len(other) == len(again)
        other[0].render(scale=0.2)
        other.close()
        doc.undo()  # still possible after saving
        assert doc.copy.dirty
        assert shots(doc.doc) == seen[-2], name


def test_new_change_discards_redo(numbered):
    doc, _ = numbered
    doc.rotate([0], 90)
    doc.rotate([1], 90)
    doc.undo()
    doc.delete([7])
    assert doc.copy.redo_label is None
    doc.undo()
    assert [doc.doc[n].rotation for n in (0, 1)] == [90, 0]
    assert len(list(doc.copy.folder.glob("step-*.bin"))) == 2


def test_dirty_follows_the_saved_state(numbered):
    doc, path = numbered
    assert not doc.copy.dirty
    doc.rotate([0], 90)
    assert doc.copy.dirty
    doc.undo()
    assert not doc.copy.dirty
    doc.redo()
    doc.save(path, overwrite=False)
    assert not doc.copy.dirty
    doc.undo()
    assert doc.copy.dirty
    doc.rotate([3], 180)  # the saved state is now out of reach
    doc.undo()
    assert doc.copy.dirty


def test_history_is_bounded(numbered, monkeypatch):
    monkeypatch.setattr(working_copy, "MAX_STEPS", 3)
    doc, _ = numbered
    for _ in range(5):
        doc.rotate([0], 90)
    for _ in range(9):
        doc.undo()
    assert doc.doc[0].rotation == 180
    assert doc.copy.dirty
    assert len(list(doc.copy.folder.glob("step-*.bin"))) == 3


def test_failed_change_is_rolled_back(numbered, monkeypatch):
    doc, _ = numbered
    doc.rotate([0], 90)
    before = doc.copy.path.read_bytes()
    monkeypatch.setattr(
        pymupdf.Document, "saveIncr", lambda _s: (_ for _ in ()).throw(RuntimeError)
    )
    with pytest.raises(PdfError) as e:
        doc.delete([0])
    assert e.value.code == "failed"
    assert doc.copy.path.read_bytes() == before
    assert order(doc) == list(range(8))
    assert doc.copy.undo_label == "Seiten drehen"


# ------------------------------------------------------------------ recovery
@pytest.mark.parametrize(
    "damage", ["none", "half_written_step", "cut_too_early", "stale_state_tmp"]
)
def test_recovery_after_a_crash(numbered, damage):
    doc, path = numbered
    original = path.read_bytes()
    doc.rotate([0], 90)
    doc.delete([7])
    expected = shots(doc.doc)
    folder = doc.copy.folder
    doc.close()
    work = folder / "work.pdf"
    if damage == "half_written_step":
        with work.open("ab") as f:
            f.write(b"12 0 obj << /Type /Pa")
    elif damage == "cut_too_early":
        os.truncate(work, doc.copy.state.base)
    elif damage == "stale_state_tmp":
        (folder / "state.tmp").write_text("{", "utf-8")
    again = PdfDocument.open(path, folder, None)
    assert shots(again.doc) == expected
    assert again.copy.dirty
    again.undo()
    again.undo()
    assert order(again) == list(range(8))
    assert path.read_bytes() == original
    again.close()


def test_unreadable_recovery_is_reported(numbered):
    doc, path = numbered
    folder = doc.copy.folder
    doc.close()
    (folder / "state.json").write_text("kaputt", "utf-8")
    with pytest.raises(PdfError) as e:
        PdfDocument.open(path, folder, None)
    assert e.value.code == "recovery"


# ------------------------------------------------------------------ save
def test_opening_neither_locks_nor_touches_the_original(numbered):
    doc, path = numbered
    doc.rotate([0], 90)
    path.rename(path.with_name("umbenannt.pdf"))


def test_unchanged_document_is_saved_byte_for_byte(numbered, tmp_path):
    doc, path = numbered
    doc.save(tmp_path / "kopie.pdf", overwrite=False)
    assert (tmp_path / "kopie.pdf").read_bytes() == path.read_bytes()


def test_save_as_leaves_the_original_alone(numbered, tmp_path):
    doc, path = numbered
    original = path.read_bytes()
    doc.delete([0])
    target = tmp_path / "Neu & Grösse.pdf"
    doc.save(target, overwrite=True)
    assert path.read_bytes() == original
    assert doc.copy.state.source == str(target)
    assert pymupdf.open(target).page_count == 7


def test_foreign_change_is_not_overwritten(numbered):
    doc, path = numbered
    doc.rotate([0], 90)
    path.write_bytes(path.read_bytes() + b"\n% fremd")
    foreign = path.read_bytes()
    with pytest.raises(PdfError) as e:
        doc.save(path, overwrite=False)
    assert e.value.code == "changed"
    assert path.read_bytes() == foreign
    doc.save(path, overwrite=True)
    assert pymupdf.open(path)[0].rotation == 90


def test_touched_but_identical_file_can_be_saved(numbered):
    doc, path = numbered
    doc.rotate([0], 90)
    os.utime(path, (1, 1))
    doc.save(path, overwrite=False)


@pytest.mark.parametrize("failure", ["locked", "readonly", "invalid", "write"])
def test_failed_save_keeps_the_original(numbered, monkeypatch, failure):
    doc, path = numbered
    doc.rotate([0], 90)
    original, handle = path.read_bytes(), None
    if failure == "locked":
        import ctypes

        handle = ctypes.windll.kernel32.CreateFileW(str(path), 0x80000000, 1, None, 3, 0, None)
    elif failure == "readonly":
        path.chmod(0o444)
    elif failure == "invalid":
        monkeypatch.setattr(document_module, "_strip_unreachable_pages", lambda d: d.delete_page(0))
    else:
        monkeypatch.setattr(document_module, "_replace", lambda *_: (_ for _ in ()).throw(OSError))
    with pytest.raises(PdfError) as e:
        doc.save(path, overwrite=False)
    if handle:
        ctypes.windll.kernel32.CloseHandle(handle)
    path.chmod(0o666)
    assert e.value.code == {"readonly": "locked", "write": "io"}.get(failure, failure)
    assert path.read_bytes() == original
    assert not list(path.parent.glob(".*.tmp"))
    assert doc.copy.dirty


def test_encryption_is_kept(make):
    doc, path = make("encrypted", "geheim")
    doc.rotate([0], 90)
    doc.save(path, overwrite=False)
    again = pymupdf.open(path)
    assert again.needs_pass
    assert again.authenticate("geheim")
    assert again[0].rotation == 90


def test_restrictions_are_respected(tmp_path):
    src = pymupdf.open()
    src.new_page()
    src.new_page()
    path = tmp_path / "geschuetzt.pdf"
    src.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="chef", user_pw="gast",
             permissions=pymupdf.PDF_PERM_PRINT)  # fmt: skip
    doc = PdfDocument.open(path, tmp_path / "w1", "gast")
    assert doc.blocked()
    with pytest.raises(PdfError) as e:
        doc.rotate([0], 90)
    assert e.value.code == "protected"
    doc.close()
    doc = PdfDocument.open(path, tmp_path / "w2", "chef")
    doc.rotate([0], 90)
    doc.close()


def test_xfa_forms_are_refused(tmp_path):
    src = pymupdf.open()
    src.new_page()
    src.xref_set_key(src.pdf_catalog(), "AcroForm", "<</Fields[]/XFA(x)>>")
    src.save(tmp_path / "x.pdf")
    doc = PdfDocument.open(tmp_path / "x.pdf", tmp_path / "w", None)
    assert "XFA" in doc.blocked()
    doc.close()


def test_shared_page_objects_are_refused(tmp_path):
    src = pymupdf.open()
    src.new_page()
    src.copy_page(0)
    src.save(tmp_path / "s.pdf")
    doc = PdfDocument.open(tmp_path / "s.pdf", tmp_path / "w", None)
    with pytest.raises(PdfError) as e:
        doc.rotate([0], 90)
    assert e.value.code == "unsupported"
    assert len({p["id"] for p in doc.describe()["pages"]}) == 2
    doc.close()


def test_deleted_pages_are_gone_from_the_saved_file(tmp_path):
    """Also when something else in the file still points at the deleted page."""
    src = pymupdf.open()
    for text in ("behalten", "GEHEIMNIS"):
        src.new_page().insert_text((50, 80), text)
    extra = src.get_new_xref()
    src.update_object(extra, f"<</Type/StructElem/Pg {src.page_xref(1)} 0 R>>")
    src.xref_set_key(src.pdf_catalog(), "StructTreeRoot", f"<</K {extra} 0 R>>")
    path = tmp_path / "g.pdf"
    src.save(path)
    doc = PdfDocument.open(path, tmp_path / "w", None)
    doc.delete([1])
    doc.save(path, overwrite=False)
    doc.close()
    again = pymupdf.open(path)
    for xref in range(1, again.xref_length()):
        if again.xref_is_stream(xref):
            assert b"GEHEIMNIS" not in again.xref_stream(xref)
            assert b"47454845494d" not in again.xref_stream(xref).lower()


def test_working_copy_state_survives_a_round_trip(numbered):
    doc, _ = numbered
    doc.rotate([0], 90)
    assert WorkingCopy.read_state(doc.copy.folder) == doc.copy.state
