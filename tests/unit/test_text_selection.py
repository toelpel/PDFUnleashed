from pdfunleashed.domain.text_selection import PageText


def line(text, y, x=0):
    return {"t": text, "r": [[x + i * 10, y, x + i * 10 + 10, y + 12] for i in range(len(text))]}


PAGE = PageText([line("Hallo Welt", 0), line("Zeile", 20)])


def test_caret_snaps_to_the_nearest_half_of_a_glyph():
    assert PAGE.caret_at(4, 5) == 0
    assert PAGE.caret_at(6, 5) == 1
    assert PAGE.caret_at(999, 5) == 10


def test_text_across_lines_gets_a_line_break():
    assert PAGE.text(6, 15) == "Welt\nZeile"
    assert len(PAGE.rects(6, 15)) == 2


def test_word_at():
    assert PAGE.word_at(75, 5) == (6, 10)
    assert PAGE.word_at(55, 5) is None  # the space


def test_empty_page():
    empty = PageText([])
    assert empty.caret_at(1, 1) == 0
    assert empty.rects(0, 5) == []
