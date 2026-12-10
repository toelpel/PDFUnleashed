"""Reading tables (E10)."""

import pymupdf
import pytest

from pdfunleashed.domain import tables as domain
from pdfunleashed.infrastructure.pdf import tables

ROWS = [["Position", "Menge", "Betrag"], ["Beratung und Konzept", "12", "CHF 1'200.00"],
        ["Umsetzung", "", "CHF 3'400.00"]]  # fmt: skip
XS, YS = (72, 220, 290, 400), (100, 120, 140, 160)
BOX = [68, 96, 404, 164]


def page(lines="grid", turn=0):
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    for r, row in enumerate(ROWS):
        for c, text in enumerate(row):
            if text:
                p.insert_text((XS[c] + 4, YS[r] + 14), text, fontsize=10)
    if lines in ("grid", "rows"):
        for y in YS:
            p.draw_line((XS[0], y), (XS[-1], y))
    if lines == "grid":
        for x in XS:
            p.draw_line((x, YS[0]), (x, YS[-1]))
    if lines == "boxes":
        for r in range(3):
            for c in range(3):
                p.draw_rect((XS[c], YS[r], XS[c + 1], YS[r + 1]))
    p.insert_text((72, 300), "Nicht in der Tabelle")
    p.set_rotation(turn)
    p._keep = doc
    return p


def read(p, box=BOX):
    found = tables.describe(p, box)
    return domain.cells([tuple(w) for w in found["words"]], found["xs"], found["ys"]), found


@pytest.mark.parametrize("lines", ["grid", "boxes", "rows", "none"])
def test_kinds_of_tables(lines):
    rows, found = read(page(lines))
    assert rows == ROWS
    assert found["ruled"] == (lines != "none")


def test_turned_page():
    p = page(turn=90)
    r = (pymupdf.Rect(BOX) * p.rotation_matrix).normalize()
    found = tables.describe(p, list(r))
    assert len(found["xs"]) == len(found["ys"]) == 4  # as it is seen: rows upright
    assert any(w[4] == "Umsetzung" for w in found["words"])


def test_empty_area():
    rows, _ = read(page(), [100, 500, 300, 600])
    assert rows == [[""]]


def test_cells_with_several_lines():
    words = [(10, 10, 30, 20, "Eins"), (32, 10, 50, 20, "zwei"), (10, 22, 30, 32, "drei"),
             (60, 10, 80, 20, "Vier")]  # fmt: skip
    assert domain.cells(words, [0, 55, 100], [0, 40]) == [["Eins zwei drei", "Vier"]]


def test_text_for_spreadsheets():
    assert domain.tsv([["a\tb", "c\nd"], ["", "e"]]) == "a b\tc d\n\te"


def test_space_around_the_table_is_no_column():
    rows, _ = read(page(), [20, 60, 500, 280])
    assert rows == ROWS
