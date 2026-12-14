"""A page cut into passages for the search by meaning (ADR-0012)."""

from pdfunleashed.domain.passages import FEWEST_WORDS, MOST_WORDS, passages
from pdfunleashed.domain.text_selection import PageText


def page(lines):
    """``lines``: (text, y) with letters 6 wide and lines 10 high."""
    return PageText([{"t": t, "r": [[72 + 6 * i, y, 78 + 6 * i, y + 10] for i in range(len(t))]}
                     for t, y in lines])  # fmt: skip


def texts(p):
    return [" ".join(p.text(a, b).split()) for a, b in passages(p)]


def test_a_heading_goes_with_its_paragraph_and_gaps_part_paragraphs():
    first = "eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf"
    second = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda my"
    p = page([("Titel", 100), (first, 130), ("Weiter", 170), (second, 182)])
    assert texts(p) == [f"Titel {first}", f"Weiter {second}"]


def test_long_paragraphs_are_cut_between_lines():
    line = " ".join(["wort"] * 10)
    p = page([(line, 100 + 11 * n) for n in range(30)])
    found = texts(p)
    assert len(found) > 1
    assert all(FEWEST_WORDS <= len(t.split()) <= MOST_WORDS for t in found)
    assert sum(len(t.split()) for t in found) == 300


def test_a_short_end_goes_with_the_passage_before():
    body = " ".join(["wort"] * 20)
    assert texts(page([(body, 100), ("Seite 3", 700)])) == [f"{body} Seite 3"]
    assert texts(page([("Nur kurz", 100)])) == ["Nur kurz"]
    assert texts(page([])) == []
