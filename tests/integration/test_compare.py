"""Comparing documents (X03)."""

from collections import Counter

import pymupdf
import pytest

from pdfunleashed.domain import compare
from pdfunleashed.infrastructure.pdf import comparing

TEXT = "Die Rechnung ist innert dreissig Tagen zu bezahlen"


def doc(*pages):
    out = pymupdf.open()
    for lines in pages:
        page = out.new_page(width=595, height=842)
        for k, line in enumerate(lines):
            page.insert_text((72, 100 + 20 * k), line)
    return out


def test_likeness():
    assert compare.likeness(Counter("ab"), Counter("ab")) == 1
    assert compare.likeness(Counter("ab"), Counter("cd")) == 0
    assert compare.likeness(Counter(), Counter()) == 1


@pytest.mark.parametrize(("a", "b", "pairs"), [
    (["x y z"], ["x y z"], [(0, 0)]),
    (["a b c", "d e f"], ["a b c", "n n n", "d e f"], [(0, 0), (None, 1), (1, 2)]),
    (["a b c", "d e f"], ["d e f"], [(0, None), (1, 0)]),
    (["a b c d", "e f g h"], ["a b c x", "e f g x"], [(0, 0), (1, 1)]),
    (["a b c d", "e f g h"], ["e f g x"], [(0, None), (1, 0)]),
    (["", ""], ["", ""], [(0, 0), (1, 1)]),
    ([""], ["a b"], [(0, 0)]),
    ([], ["a"], [(None, 0)]),
])  # fmt: skip
def test_pages_are_paired(a, b, pairs):
    assert compare.align([p.split() for p in a], [p.split() for p in b]) == pairs


def test_many_changed_pages():
    a = [[f"w{n}", "x"] for n in range(200)]
    b = [[f"v{n}", "x"] for n in range(201)]
    assert len(compare.align(a, b)) == 201


def test_equal_pages():
    a, b = doc([TEXT]), doc([TEXT])
    assert comparing.pair(a[0], b[0]) == []


def test_changed_word():
    a, b = doc([TEXT, "Ende"]), doc([TEXT.replace("dreissig", "zehn"), "Ende"])
    found = comparing.pair(a[0], b[0])
    assert [(d["kind"], d["old"], d["new"]) for d in found] == [("text", "dreissig", "zehn")]
    x0, y0, x1, y1 = found[0]["a"][0]
    assert 72 < x0 < x1 < 400 and 85 < y0 < 100 < y1 < 110


def test_added_and_removed_text():
    a, b = doc(["Eins", "Zwei"]), doc(["Eins", "Neu dazu", "Zwei"])
    (d,) = comparing.pair(a[0], b[0])
    assert (d["old"], d["new"], d["a"]) == ("", "Neu dazu", [])
    assert len(d["b"]) == 1  # one line, one rectangle
    (d,) = comparing.pair(b[0], a[0])
    assert (d["old"], d["new"], d["b"]) == ("Neu dazu", "", [])


def test_moved_text_is_no_difference():
    a, b = doc(["Eins", "Zwei"]), doc(["", "", "Eins", "Zwei"])
    assert comparing.pair(a[0], b[0]) == []


def test_drawing_and_colour():
    a, b = doc([TEXT]), doc([TEXT])
    b[0].draw_rect((300, 400, 380, 450), fill=(1, 0, 0))
    (d,) = comparing.pair(a[0], b[0])
    assert d["kind"] == "look"
    x0, y0, x1, y1 = d["a"][0]
    assert 285 < x0 < 302 and 385 < y0 < 402 and 378 < x1 < 395 and 448 < y1 < 465
    c = pymupdf.open()
    c.new_page(width=595, height=842).insert_text((72, 100), TEXT, color=(1, 0, 0))
    assert [d["kind"] for d in comparing.pair(a[0], c[0])] == ["look"]


def test_other_paper():
    a, b = doc([TEXT]), pymupdf.open()
    b.new_page(width=842, height=595).insert_text((72, 100), TEXT)
    assert any(d["kind"] == "look" for d in comparing.pair(a[0], b[0]))


def test_turned_pages():
    a, b = doc([TEXT]), doc([TEXT.replace("dreissig", "zehn")])
    for d in (a, b):
        d[0].set_rotation(90)
    (d,) = comparing.pair(a[0], b[0])
    x0, y0, x1, y1 = d["a"][0]
    assert x1 > 700 and y1 - y0 > x1 - x0  # as it is seen: upright at the right edge


def test_whole_documents():
    a = doc(
        ["Seite eins bleibt gleich"], ["Seite zwei faellt weg ganz"], ["Schluss der Sache hier"]
    )
    b = doc(["Seite eins bleibt gleich"], ["Schluss der Sache da"])
    assert comparing.pages(a, b) == [[0, 0], [1, None], [2, 1]]
