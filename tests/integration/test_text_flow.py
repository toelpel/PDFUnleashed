"""Paragraphs that break anew, and text that is replaced in many places."""

from itertools import pairwise
from pathlib import Path

import pymupdf
import pytest

from pdfunleashed.infrastructure.pdf import system_fonts, text_flow, text_section
from pdfunleashed.infrastructure.pdf.document import PdfDocument
from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.errors import PdfError
from pdfunleashed.infrastructure.pdf.font_codec import FontUnsupported
from pdfunleashed.infrastructure.pdf.resources import PageState
from pdfunleashed.infrastructure.pdf.text_edit import EditRefused, _page_features
from pdfunleashed.infrastructure.pdf.text_flow import NoBlock, NoRoom
from pdfunleashed.infrastructure.pdf.text_model import TextModel

TEXT = (
    "Der Auftraggeber bezahlt die Rechnung innert dreissig Tagen nach Erhalt der Lieferung und "
    "prüft alle Waren sofort auf sichtbare Mängel damit spätere Streitigkeiten vermieden werden "
    "können und beide Seiten wissen woran sie sind"
)
WORDS = TEXT.split()
LEFT, TOP, SIZE, LEAD, WIDTH = 72, 100, 11, 14, 260


def lines_of(font, words=WORDS, width=WIDTH):
    out = [[]]
    for w in words:
        if out[-1] and font.text_length(" ".join([*out[-1], w]), SIZE) > width:
            out.append([])
        out[-1].append(w)
    return [" ".join(ln) for ln in out]


def paragraph(align="left", bold=(), code="figo", top=TOP, doc=None):
    """A page with one paragraph, drawn word by word as a word processor does."""
    doc = doc if doc is not None else pymupdf.open()
    page = doc[0] if doc.page_count else doc.new_page(width=595, height=842)
    font, strong = pymupdf.Font(code), pymupdf.Font("figbo")
    tw = pymupdf.TextWriter(page.rect)
    rows = lines_of(font)
    for n, text in enumerate(rows):
        words = text.split()
        total = sum((strong if w in bold else font).text_length(w, SIZE) for w in words)
        space = font.text_length(" ", SIZE)
        x = LEFT
        if align == "justify" and n < len(rows) - 1 and len(words) > 1:
            space = (WIDTH - total) / (len(words) - 1)
        total += space * (len(words) - 1)
        if align == "center":
            x += (WIDTH - total) / 2
        elif align == "right":
            x += WIDTH - total
        for i, w in enumerate(words):
            f = strong if w in bold else font
            end = "" if align == "justify" or i == len(words) - 1 else " "
            tw.append((x, top + n * LEAD), w + end, font=f, fontsize=SIZE)
            x += f.text_length(w, SIZE) + space
    tw.write_text(page)
    return doc


def reopen(doc):
    """Like a file from somewhere else: the content is one saved stream."""
    return pymupdf.open("pdf", doc.tobytes(garbage=1))


def edit(doc, old, new, x=LEFT + 2, y=TOP - 3, **kw):
    """Replace a word as the editor would, keeping every other character's style."""
    found = text_flow.describe(doc, 0, x, y)
    runs, done = [], False
    for n, part in found["runs"]:
        if not done and old in part:
            part, done = part.replace(old, new, 1), True
        runs.append([n, part])
    assert done, found["text"]
    return text_flow.edit_block(doc, 0, x, y, found["text"], runs, **kw)


def rows(doc):
    out = {}
    for x0, _, _, y1, word, *_ in doc[0].get_text("words"):
        out.setdefault(round(y1), []).append((x0, word))
    return [" ".join(w for _, w in sorted(ws)) for _, ws in sorted(out.items())]


def right_edges(doc):
    out = {}
    for _, _, x1, y1, *_ in doc[0].get_text("words"):
        out[round(y1)] = max(out.get(round(y1), 0), x1)
    return [x for _, x in sorted(out.items())]


# ------------------------------------------------------------------ the model of the page
def test_positions_are_those_of_the_renderer(fixtures):
    checked = 0
    for file in sorted(fixtures.glob("*.pdf")):
        if file.stem in ("encrypted", "damaged", "not_a_pdf"):
            continue
        doc = pymupdf.open(file)
        page = doc[0]
        real = [(x, y) for s in page.get_texttrace() for _, _, (x, y), _ in s["chars"]]
        for s in TextModel(doc, 0).slots:
            if s.char.isspace():
                continue
            near = min((abs(s.x - x) + abs(s.y - y) for x, y in real), default=99)
            assert near < 0.1, (file.stem, s)
            checked += 1
    assert checked > 1500


def test_a_rewrite_that_takes_nothing_out_is_the_same(fixtures):
    doc = pymupdf.open(fixtures / "styled_runs.pdf")
    model = TextModel(doc, 0)
    assert model.rewrite(set(), {}) == model.stream


# ------------------------------------------------------------------ paragraphs
@pytest.mark.parametrize("align", ["left", "center", "right", "justify"])
def test_the_block_and_its_alignment_are_found(align):
    doc = reopen(paragraph(align))
    found = text_flow.describe(doc, 0, LEFT + 40, TOP + LEAD - 3)
    assert found["text"] == " ".join(WORDS)
    assert found["align"] == align


@pytest.mark.parametrize("align", ["left", "center", "right", "justify"])
def test_longer_text_moves_words_to_the_next_line(align):
    doc = reopen(paragraph(align))
    edit(doc, "bezahlt", "bezahlt und begleicht", x=LEFT + 60)
    expected = WORDS.copy()
    at = expected.index("bezahlt")
    expected[at : at + 1] = ["bezahlt", "und", "begleicht"]
    doc = reopen(doc)
    # Where nothing shows the margin, it is where the longest line ends.
    font = pymupdf.Font("figo")
    margin = WIDTH if align == "justify" else max(font.text_length(t, SIZE) for t in lines_of(font))
    assert rows(doc) == lines_of(font, expected, margin + 0.1)
    edges = right_edges(doc)
    if align in ("right", "justify"):
        full = edges[:-1] if align == "justify" else edges
        assert max(full) - min(full) < 0.5
    assert max(edges) < LEFT + WIDTH + 0.5


def test_lines_that_stay_the_same_are_not_touched():
    doc = reopen(paragraph())
    before = rows(doc)
    page = doc[0]
    top = pymupdf.Rect(0, 0, 595, TOP + LEAD * (len(before) - 2) + 3)
    pix = page.get_pixmap(clip=top, dpi=150).samples
    edit(doc, "sind", "wirklich sind", x=LEFT + 5)
    assert rows(doc)[:-1] == before[:-1]
    assert doc[0].get_pixmap(clip=top, dpi=150).samples == pix


def test_shorter_text_draws_words_up_and_leaves_no_line_behind():
    doc = reopen(paragraph())
    n = len(rows(doc))
    edit(doc, "Der Auftraggeber bezahlt die Rechnung innert dreissig Tagen nach Erhalt", "Man")
    assert len(rows(doc)) == n - 1
    assert "Auftraggeber" not in doc[0].get_text()
    assert b"Auftraggeber" not in doc.tobytes(expand=255)


def test_text_added_at_the_end_stays_on_the_line():
    doc = reopen(paragraph())
    n = len(rows(doc))
    edit(doc, "sind", "sind Punkt")
    assert len(rows(doc)) == n and rows(doc)[-1].endswith("sind Punkt")


def test_styles_inside_the_paragraph_survive():
    doc = reopen(paragraph(bold=("Rechnung", "sofort")))
    edit(doc, "Auftraggeber", "Auftraggeber oder sein Vertreter")
    spans = [s for b in doc[0].get_text("dict")["blocks"] for ln in b["lines"] for s in ln["spans"]]
    strong = "".join(s["text"] for s in spans if "Bold" in s["font"]).split()
    assert strong == ["Rechnung", "sofort"]


def test_line_breaks_of_an_address_are_kept():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for n, text in enumerate(("Muster AG", "Bahnhofstrasse 1", "8001 Zürich")):
        page.insert_text((72, 100 + n * 14), text, fontsize=11)
    doc = reopen(doc)
    edit(doc, "Muster AG", "Muster Handels AG", y=97)
    assert rows(doc) == ["Muster Handels AG", "Bahnhofstrasse 1", "8001 Zürich"]


def test_turned_pages(fixtures):
    for deg in (90, 180, 270):
        doc = paragraph()
        doc[0].set_rotation(deg)
        doc = reopen(doc)
        edit(doc, "bezahlt", "bezahlt und begleicht")
        assert "begleicht" in doc[0].get_text()


# ------------------------------------------------------------------ what is below
def with_neighbour(gap):
    doc = paragraph()
    n = len(lines_of(pymupdf.Font("figo")))
    doc[0].insert_text((LEFT, TOP + (n - 1) * LEAD + gap), "Nächster Titel", fontsize=15)
    return reopen(doc)


MORE = "sind und noch viel mehr Wörter damit es ganz sicher eine neue Zeile gibt"


def test_no_room_is_said_and_text_below_can_be_moved():
    doc = with_neighbour(22)
    state = PageState(doc, 0)
    last = TOP + LEAD * (len(lines_of(pymupdf.Font("figo"))) - 1) - 3
    with pytest.raises(NoRoom):
        edit(doc, "sind", MORE, y=last)
    state.restore()
    old = doc[0].search_for("Nächster Titel")[0]
    made = edit(doc, "sind", MORE, y=last, push=True)
    assert made["pushed"] == 1
    new = doc[0].search_for("Nächster Titel")[0]
    assert new.y0 - old.y0 == pytest.approx(made["grown"], abs=0.2)
    assert new.x0 == pytest.approx(old.x0, abs=0.05)


def test_pictures_below_do_not_move_and_are_not_covered(fixtures):
    doc = with_neighbour(22)
    doc[0].draw_rect((60, 190, 400, 260), fill=(0.9, 0.9, 0.5))
    doc = reopen(doc)
    last = TOP + LEAD * (len(lines_of(pymupdf.Font("figo"))) - 1) - 3
    for push in (False, True):
        with pytest.raises(EditRefused):
            edit(doc, "sind", MORE * 4, y=last, push=push)


def test_table_cells_do_not_grow_into_each_other(fixtures):
    doc = pymupdf.open(fixtures / "table_cells.pdf")
    x, y = 80, 141
    assert text_flow.describe(doc, 0, x, y)["text"] == "Teil 1"
    edit(doc, "Teil 1", "Teil 11", x=x, y=y)
    with pytest.raises(EditRefused):
        edit(doc, "Teil 11", "Ein viel zu langer Text für so eine kleine Zelle", x=x, y=y)


# ------------------------------------------------------------------ what is refused
def test_links_and_underlines_would_not_move_along():
    doc = paragraph()
    doc[0].insert_link({"kind": pymupdf.LINK_URI, "uri": "https://example.org",
                        "from": pymupdf.Rect(LEFT, TOP - 10, LEFT + 60, TOP + 3)})  # fmt: skip
    with pytest.raises(EditRefused, match="Link"):
        edit(reopen(doc), "bezahlt", "zahlt", x=LEFT + 2)
    doc = paragraph()
    doc[0].draw_line((LEFT, TOP + 2), (LEFT + 60, TOP + 2), width=0.5)
    with pytest.raises(EditRefused, match="unterstrichen"):
        edit(reopen(doc), "bezahlt", "zahlt", x=LEFT + 2)


def test_places_without_a_block(fixtures):
    doc = pymupdf.open(fixtures / "base14_text.pdf")
    with pytest.raises(NoBlock):
        text_flow.describe(doc, 0, 590, 840)
    doc = pymupdf.open(fixtures / "overlapping_text.pdf")
    page = doc[0]
    for x0, y0, x1, y1, *_ in page.get_text("words"):
        with pytest.raises(EditRefused, match="übereinander"):
            text_flow.describe(doc, 0, (x0 + x1) / 2, (y0 + y1) / 2)


def test_every_fixture_is_edited_safely_or_refused(fixtures):
    """Whatever the page is made of: either only the block changes, or nothing at all."""
    edited = refused = 0
    for file in sorted(fixtures.glob("*.pdf")):
        if file.stem in ("encrypted", "damaged", "not_a_pdf"):
            continue
        doc = pymupdf.open(file)
        page = doc[0]
        features = _page_features(page)
        for x0, y0, x1, y1, *_ in page.get_text("words")[:40:6]:
            doc = pymupdf.open(file)
            try:
                x, y = (x0 + x1) / 2, (y0 + y1) / 2
                found = text_flow.describe(doc, 0, x, y)
                runs = [list(r) for r in found["runs"]]
                runs[0][1] = runs[0][1][1:]
                old = doc[0].get_text("words")
                text_flow.edit_block(doc, 0, x, y, found["text"], runs)
            except EditRefused, FontUnsupported:
                refused += 1
                continue
            edited += 1
            assert _page_features(doc[0]) == features, file.stem
            block = pymupdf.Rect(found["rect"]) + pymupdf.Rect(-3, -3, 3, 3)
            outside = [w[:5] for w in old if not block.intersects(w[:4])]
            now = [w[:5] for w in doc[0].get_text("words")]
            assert all(w in now for w in outside), file.stem
    assert edited > 40 and refused > 5


# ------------------------------------------------------------------ characters that are missing
def subset_paragraph():
    doc = paragraph()
    doc.subset_fonts()
    return reopen(doc)


@pytest.fixture
def no_system_fonts(monkeypatch):
    monkeypatch.setattr(system_fonts, "find", lambda _name: None)


def test_missing_characters_are_never_drawn_invisibly(no_system_fonts):
    doc = subset_paragraph()
    with pytest.raises(FontUnsupported, match="enthält nicht: X"):
        edit(doc, "bezahlt", "beXzahlt")
    doc = subset_paragraph()
    made = edit(doc, "bezahlt", "beXzahlt", substitute=True)
    assert made["how"] == "font"
    doc = reopen(doc)
    assert "beXzahlt" in doc[0].get_text()
    box = doc[0].search_for("X", quads=False)[0]
    assert min(doc[0].get_pixmap(clip=box, dpi=150, colorspace=pymupdf.csGRAY).samples) < 100


def test_line_edit_refuses_characters_the_subset_lacks(no_system_fonts):
    """Regression: a subset lists missing characters with no width; they came out invisible."""
    from pdfunleashed.infrastructure.pdf.text_edit import edit_text

    with pytest.raises((FontUnsupported, EditRefused)):
        edit_text(subset_paragraph(), 0, "bezahlt", "beXzahlt")


def test_the_same_typeface_from_windows():
    arial = Path(r"C:\Windows\Fonts\arial.ttf")
    if not arial.exists():
        pytest.skip("Arial ist nicht installiert")
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    tw = pymupdf.TextWriter(page.rect)
    tw.append((72, 100), "Die Rechnung ist bezahlt", font=pymupdf.Font(fontfile=str(arial)),
              fontsize=12)  # fmt: skip
    tw.write_text(page)
    doc.subset_fonts()
    doc.xref_set_key(page.get_fonts()[0][0], "BaseFont", "/ABCDEF+ArialMT")  # as Word names it
    doc = reopen(doc)
    with pytest.raises(FontUnsupported, match="auf diesem PC installiert"):
        edit(doc, "bezahlt", "bezahlt XY", x=74, y=97)
    doc = reopen(doc)
    size = len(doc.tobytes())
    edit(doc, "bezahlt", "bezahlt XY", x=74, y=97, substitute=True)
    doc = reopen(doc)
    assert rows(doc) == ["Die Rechnung ist bezahlt XY"]
    assert len(doc.tobytes()) < size + 30_000  # only the characters that are needed


# ------------------------------------------------------------------ as a step of a document
@pytest.fixture
def document(tmp_path):
    def go(doc):
        file = tmp_path / "a.pdf"
        doc.save(file)
        return PdfDocument.open(file, tmp_path / "w", None)

    made = []

    def keep(doc):
        made.append(go(doc))
        return made[-1]

    yield keep
    for d in made:
        d.close()


def test_undo_redo_save_and_stale_editors(document, tmp_path):
    doc = document(paragraph())
    before = doc.doc[0].get_text()
    found = text_flow.describe(doc.doc, 0, LEFT + 2, TOP - 3)
    new = [[n, t.replace("bezahlt", "bezahlt und begleicht")] for n, t in found["runs"]]
    args = {"x": LEFT + 2, "y": TOP - 3, "text": found["text"], "runs": new}
    doc.edit(0, "paragraph", args)
    after = doc.doc[0].get_text()
    with pytest.raises(PdfError, match="inzwischen"):
        doc.edit(0, "paragraph", args)
    assert doc.doc[0].get_text() == after
    doc.undo()
    assert doc.doc[0].get_text() == before
    doc.redo()
    doc.save(tmp_path / "b.pdf", overwrite=True)
    assert pymupdf.open(tmp_path / "b.pdf")[0].get_text() == after


# ------------------------------------------------------------------ replacing
@pytest.fixture
def engine(tmp_path):
    e, n = PdfEngine(), 0

    def go(doc):
        nonlocal n
        n += 1
        file = tmp_path / f"r{n}.pdf"
        doc.save(file)
        e.open("s", str(file), str(tmp_path / f"w{n}"))
        return e

    yield go
    e.close("s")


def all_hits(e, query):
    count = e._doc("s").doc.page_count
    return [[p, h] for p, h in e.hits("s", query, list(range(count)), False, False)]


def test_replace_everywhere_is_one_step(engine):
    doc = paragraph()
    doc.new_page(width=595, height=842).insert_text((72, 100), "Der Auftraggeber", fontsize=12)
    e = engine(doc)
    pages = all_hits(e, "Auftraggeber")
    steps = []
    e.progress = steps.append
    r = e.change("s", "replace", pages=pages, replacement="Besteller")
    assert [len(p) for p in r["answers"]] == [1, 1]
    assert all("how" in a for p in r["answers"] for a in p)
    assert steps == [1, 2]
    text = "".join(p.get_text() for p in e._doc("s").doc)
    assert text.count("Besteller") == 2 and "Auftraggeber" not in text
    e.change("s", "undo")
    assert "Besteller" not in "".join(p.get_text() for p in e._doc("s").doc)


def test_several_hits_in_one_paragraph(engine):
    e = engine(paragraph())
    n = e._doc("s").doc[0].get_text().count("e")
    r = e.change("s", "replace", pages=all_hits(e, "en"), replacement="EEN")
    answers = r["answers"][0]
    assert len(answers) > 5 and all("how" in a for a in answers)
    text = e._doc("s").doc[0].get_text()
    assert text.count("EEN") == len(answers) and text.count("e") == n - len(answers)


def test_a_hit_across_two_lines(engine):
    e = engine(paragraph())
    lines = rows(e._doc("s").doc)
    query = f"{lines[0].split()[-1]} {lines[1].split()[0]}"
    hits = all_hits(e, query)
    assert hits[0][1][0]["before"].endswith(" ") and hits[0][1][0]["after"].startswith(" ")
    e.change("s", "replace", pages=hits, replacement="X Y")
    assert "X Y" in " ".join(rows(e._doc("s").doc))


def test_hits_that_cannot_be_replaced_are_reported(engine, no_system_fonts):
    doc = paragraph()
    doc.subset_fonts()
    doc.new_page(width=595, height=842).insert_text((72, 100), "Erhalt", fontsize=12)
    e = engine(doc)
    before = e._doc("s").doc[0].get_text()
    r = e.change("s", "replace", pages=all_hits(e, "Erhalt"), replacement="XX")
    assert r["answers"][0][0]["code"] == "font" and r["answers"][1] == [{"how": "same"}]
    assert e._doc("s").doc[0].get_text() == before
    e.change("s", "undo")
    with pytest.raises(PdfError, match="enthält nicht"):
        e.change("s", "replace", pages=all_hits(e, "Erhalt")[:1], replacement="XX")


def test_own_text_boxes_and_furniture(engine):
    e = engine(paragraph())
    box = {"type": "text", "box": [72, 400, 300, 460], "text": "Notiz zum Auftrag\nNotiz zwei",
           "family": "sans", "bold": False, "italic": False, "size": 12, "color": "#000000",
           "align": "left"}  # fmt: skip
    e.change("s", "edit", page=0, action="add", args={"objects": [box]})
    r = e.change("s", "replace", pages=all_hits(e, "Notiz"), replacement="Hinweis")
    assert [a.get("how") for a in r["answers"][0]] == ["object", "object"]
    objects = e.contents("s", 0)["objects"]
    assert objects[0]["text"] == "Hinweis zum Auftrag\nHinweis zwei"


def test_preview_keeps_nothing(engine):
    e = engine(paragraph())
    before = e._doc("s").doc[0].get_text()
    page, hits = all_hits(e, "bezahlt")[0]
    args = {"hits": hits, "replacement": "zahlt"}
    e.preview("s", page, scale=1.0, clip=[0, 0, 100, 100], action="replace", args=args)
    assert e._doc("s").doc[0].get_text() == before
    assert not e._doc("s").describe()["undo"]


# ------------------------------------------------------------------ rewriting a section freely
def test_a_section_becomes_a_box_of_its_own(tmp_path):
    doc = paragraph()
    doc[0].insert_text((72, 60), "Titel bleibt", fontsize=18)
    doc[0].insert_text((72, 400), "Fuss bleibt", fontsize=9)
    rect = [40, 85, 500, 300]
    found = text_section.describe(doc, 0, rect)
    assert found["text"] == TEXT and found["style"]["size"] == SIZE
    made = text_section.rewrite(doc, 0, rect, TEXT, "Kurz.\n\nUnd lang. " + "Wort " * 100)
    assert len(made["made"]) == 1 and not made["over"]
    file = tmp_path / "neu.pdf"
    doc.save(file, garbage=3)
    text = pymupdf.open(file)[0].get_text()
    assert "Auftraggeber" not in text and "Kurz." in text
    assert "Titel bleibt" in text and "Fuss bleibt" in text
    assert b"Auftraggeber" not in file.read_bytes()


def test_a_long_section_says_that_it_covers_text():
    doc = paragraph()
    doc[0].insert_text((72, 230), "Steht darunter", fontsize=11)
    made = text_section.rewrite(doc, 0, [40, 85, 500, 200], TEXT, TEXT + " mehr" * 200)
    assert made["over"]


def test_a_section_can_be_emptied_and_side_by_side_is_refused():
    doc = paragraph()
    doc[0].insert_text((400, TOP), "Andere Spalte", fontsize=11)
    with pytest.raises(EditRefused, match="nebeneinander"):
        text_section.describe(doc, 0, [40, 85, 580, 300])
    text_section.rewrite(doc, 0, [40, 85, 340, 300], TEXT, "")
    assert doc[0].get_text().split() == ["Andere", "Spalte"]


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_a_section_of_a_turned_page(turn):
    doc = paragraph()
    doc[0].set_rotation(turn)
    with pytest.raises(EditRefused, match="waagrecht"):
        text_section.describe(doc, 0, [40, 85, 500, 300])


def test_a_section_of_a_page_that_stands_upright_by_rotation():
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    page.insert_text((100, 400), "Steht richtig", fontsize=12, rotate=90)
    page.set_rotation(90)
    found = text_section.describe(doc, 0, [60, 100, 200, 500])
    assert found["text"] == "Steht richtig"
    at = page.get_text("words")[0]
    before = pymupdf.Rect(at[:4]) * page.rotation_matrix
    text_section.rewrite(doc, 0, [60, 100, 200, 500], found["text"], "Steht noch richtig")
    page = doc[0]
    after = pymupdf.Rect(page.get_text("words")[0][:4]) * page.rotation_matrix
    assert abs(after.x0 - before.x0) < 2 and abs(after.y1 - before.y1) < 4


@pytest.mark.parametrize("name", ["form_xobject", "type3_font", "htmlbox", "ligatures"])
def test_a_section_of_text_the_model_cannot_read(name, fixtures):
    source = fixtures / f"{name}.pdf"
    doc = pymupdf.open(source)
    area = text_section.paragraphs(doc, 0)[0]
    area = [area[0] - 2, area[1] - 2, area[2] + 2, area[3] + 2]
    found = text_section.describe(doc, 0, area)
    others = doc[0].get_text().count("\n")
    text_section.rewrite(doc, 0, area, found["text"], "Neu")
    data = pymupdf.open(stream=doc.tobytes(garbage=3))
    assert "Neu" in data[0].get_text()
    assert found["text"].split()[-1] not in data[0].get_text() or others > 3


def test_our_objects_and_comments_survive_mupdfs_removal(monkeypatch):
    doc = paragraph()
    text_section.rewrite(doc, 0, [40, 85, 500, 300], TEXT, "Kasten eins")
    page = doc[0]
    page.insert_text((72, 500), "Zweiter Text", fontsize=11)
    doc = pymupdf.open(stream=doc.tobytes())
    from pdfunleashed.infrastructure.pdf.page_edit import apply, describe

    made = apply(doc, 0, "add", {"objects": [
        {"type": "text", "text": "Eigener Kasten", "box": [300, 600, 500, 620]}]})  # fmt: skip
    doc[0].add_highlight_annot((72, 700, 100, 710))

    def fails(*_args):
        raise EditRefused("nein")

    monkeypatch.setattr(text_section, "_without", fails)
    text_section.rewrite(doc, 0, [60, 485, 300, 510], "Zweiter Text", "Dritter Text")
    found = describe(doc, 0)
    assert made["made"][0] in [o["id"] for o in found["objects"]]
    assert any(o["text"] == "Dritter Text" for o in found["objects"])
    assert len(found["annots"]) == 1
    text = doc[0].get_text()
    assert "Zweiter" not in text and "Eigener Kasten" in text and "Kasten eins" in text


def test_a_paragraph_is_moved_in_its_own_font(tmp_path):
    doc = paragraph()
    doc[0].insert_text((72, 400), "Bleibt hier", fontsize=9)
    area = min(text_section.paragraphs(doc, 0), key=lambda r: r[1])
    fonts_before = {f[3] for f in doc[0].get_fonts()}
    old = doc[0].search_for("Auftraggeber")[0]
    text_section.move(doc, 0, area, 60, 200)
    doc.save(tmp_path / "x.pdf")
    page = pymupdf.open(tmp_path / "x.pdf")[0]
    new = page.search_for("Auftraggeber")[0]
    assert abs(new.x0 - old.x0 - 60) < 0.1 and abs(new.y0 - old.y0 - 200) < 0.1
    assert {f[3] for f in page.get_fonts()} == fonts_before
    assert page.search_for("Bleibt hier")[0].y1 < 405


def test_bullets_belong_to_their_line():
    doc = pymupdf.open()
    page = doc.new_page()
    for n, text in enumerate(("Erster Punkt", "Zweiter Punkt")):
        page.insert_text((72, 100 + 16 * n), "-", fontsize=11)
        page.insert_text((108, 100 + 16 * n), text, fontsize=11)
    found = text_section.describe(doc, 0, [60, 80, 300, 130])
    assert found["text"] == "- Erster Punkt\n- Zweiter Punkt"


@pytest.mark.parametrize(("state", "mixed"), [("<</Type/ExtGState/BM/Normal/ca 1>>", False),
                                              ("<</ca 0.5>>", True)])  # fmt: skip
def test_states_that_change_nothing_are_ignored(state, mixed):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Erste Zeile des Titels")
    page.insert_text((72, 114), "zweite Zeile des Titels")
    page.clean_contents()
    xref = page.get_contents()[0]
    doc.xref_set_key(page.xref, "Resources/ExtGState", f"<</GS7 {state}>>")
    stream = doc.xref_stream(xref)
    at = stream.rindex(b"BT")
    doc.update_stream(xref, stream[:at] + b"/GS7 gs " + stream[at:])
    states = {s.style.gs for s in TextModel(doc, 0).slots}
    assert len(states) == (2 if mixed else 1)
    text_section.move(doc, 0, text_section.paragraphs(doc, 0)[0], 30, 200)
    assert doc[0].search_for("zweite Zeile")[0].y0 > 300


def test_widths_of_a_font_inside_its_parent_are_read():
    """As "Microsoft Print to PDF" writes them."""
    import re

    doc = paragraph()
    for xref in {f[0] for f in doc[0].get_fonts() if f[2] == "Type0"}:
        ref = int(re.search(r"([0-9]+) 0 R", doc.xref_get_key(xref, "DescendantFonts")[1])[1])
        inner = doc.xref_object(ref)
        if inner.lstrip().startswith("["):
            inner = doc.xref_object(int(re.search(r"([0-9]+) 0 R", inner)[1]))
        info = doc.get_new_xref()
        doc.update_object(info, "(Identity)")
        inner = inner.replace("/CIDSystemInfo", f"/Other {info} 0 R /CIDSystemInfo", 1)
        doc.xref_set_key(xref, "DescendantFonts", f"[{inner}]")
    doc = pymupdf.open(stream=doc.tobytes())
    real = text_flow._Trace(doc[0])
    slots = TextModel(doc, 0).slots
    assert slots and all(real.has(s.x, s.y, s.style.points) for s in slots)
    assert text_flow.describe(doc, 0, LEFT + 20, TOP - 3)["text"] == TEXT
    text_section.move(doc, 0, text_section.paragraphs(doc, 0)[0], 20, 300)


def test_text_that_cannot_be_moved_becomes_a_box(fixtures):
    from pdfunleashed.infrastructure.pdf.page_edit import apply

    source = fixtures / "form_xobject.pdf"
    doc = pymupdf.open(source)
    area = text_section.paragraphs(doc, 0)[0]
    with pytest.raises(PdfError) as error:
        apply(doc, 0, "move_text", {"rect": area, "dx": 30, "dy": 200})
    assert error.value.code == "unmovable"
    doc = pymupdf.open(source)
    text = text_section.describe(doc, 0, area)["text"]
    made = apply(doc, 0, "move_text", {"rect": area, "dx": 30, "dy": 200, "as_box": True})
    assert len(made["made"]) == 1
    hits = doc[0].search_for(text.split()[0])
    assert any(abs(h.y0 - area[1] - 200) < 8 for h in hits)


# ------------------------------------------------------------------ formatting
def split_at(found, word, n=None, colour=None):
    """The runs with one word in another style or colour."""
    text = found["text"]
    i = text.index(word)
    style = found["runs"][0][0] if n is None else n
    middle = [style, word, colour] if colour else [style, word]
    return [[0, text[:i]], middle, [0, text[i + len(word) :]]]


def spans_of(doc):
    return [s for b in doc[0].get_text("dict")["blocks"] for ln in b["lines"] for s in ln["spans"]]


def test_a_word_gets_the_bold_font_of_the_page():
    doc = paragraph()
    doc[0].insert_text((LEFT, 400), "Wichtig", fontname="figbo", fontsize=9)
    doc = reopen(doc)
    found = text_flow.describe(doc, 0, LEFT + 2, TOP - 3)
    extra = [n for n, s in enumerate(found["styles"]) if s["page"]]
    assert len(extra) == 1 and found["styles"][extra[0]]["bold"]
    assert found["styles"][extra[0]]["size"] == SIZE  # in the size of the paragraph
    text_flow.edit_block(doc, 0, LEFT + 2, TOP - 3, found["text"],
                         split_at(found, "bezahlt", extra[0]))  # fmt: skip
    doc = reopen(doc)
    strong = [s["text"].strip() for s in spans_of(doc) if "Bold" in s["font"]]
    assert strong == ["bezahlt", "Wichtig"]
    assert " ".join(rows(doc)).startswith(TEXT[:60])
    assert {round(s["size"]) for s in spans_of(doc)} == {SIZE, 9}


def test_a_word_gets_another_colour():
    doc = reopen(paragraph())
    found = text_flow.describe(doc, 0, LEFT + 2, TOP - 3)
    text_flow.edit_block(doc, 0, LEFT + 2, TOP - 3, found["text"],
                         split_at(found, "Rechnung", colour="#CC1100"))  # fmt: skip
    doc = reopen(doc)
    colours = {s["text"].strip(): s["color"] for s in spans_of(doc) if s["text"].strip()}
    assert colours.pop("Rechnung") == 0xCC1100
    assert set(colours.values()) == {0}
    assert rows(doc) == lines_of(pymupdf.Font("figo"))


def test_the_whole_paragraph_gets_another_size():
    doc = reopen(paragraph())
    found = text_flow.describe(doc, 0, LEFT + 2, TOP - 3)
    assert found["size"] == SIZE
    made = text_flow.edit_block(doc, 0, LEFT + 2, TOP - 3, found["text"], found["runs"], size=14)
    doc = reopen(doc)
    assert {round(s["size"], 1) for s in spans_of(doc)} == {14}
    assert " ".join(rows(doc)) == TEXT and made["grown"] > 0
    tops = sorted({round(s["origin"][1], 1) for s in spans_of(doc)})
    assert all(abs(b - a - LEAD * 14 / SIZE) < 0.2 for a, b in pairwise(tops))


def test_sizes_out_of_reach_are_refused():
    doc = reopen(paragraph())
    found = text_flow.describe(doc, 0, LEFT + 2, TOP - 3)
    with pytest.raises(EditRefused, match="Schriftgrösse"):
        text_flow.edit_block(doc, 0, LEFT + 2, TOP - 3, found["text"], found["runs"], size=500)
