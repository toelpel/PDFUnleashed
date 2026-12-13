import unicodedata

import pytest

from pdfunleashed.domain import page_range
from pdfunleashed.domain.search import Haystack, find
from pdfunleashed.domain.text_selection import PageText
from pdfunleashed.infrastructure.storage.settings import Settings


def page(*lines):
    return PageText([{"t": t, "r": [[i, n, i + 1, n + 1] for i in range(len(t))]}
                     for n, t in enumerate(lines)])  # fmt: skip


def texts(p, query, **kw):
    return [p.text(*span) for span in find(p, query, **kw)]


@pytest.mark.parametrize(("lines", "query", "expected"), [
    (["Haus und HAUS"], "haus", ["Haus", "HAUS"]),
    (["Straße"], "STRASSE", ["Straße"]),
    (["Größe ÄÖÜ"], "grösse", ["Größe"]),
    (["Über"], "über", ["Über"]),
    (["oﬃziell"], "offiziell", ["oﬃziell"]),
    (["eine neue", "Zeile"], "neue zeile", ["neue\nZeile"]),
    (["a  b"], "a b", ["a  b"]),
    (["aaaa"], "aa", ["aa", "aa"]),
    (["abc"], "", []),
    (["abc"], "   ", []),
    ([], "x", []),
])  # fmt: skip
def test_find(lines, query, expected):
    assert texts(page(*lines), query) == expected


def test_find_options():
    p = page("Hausbau Haus haus")
    assert texts(p, "Haus", case=True) == ["Haus", "Haus"]
    assert texts(p, "haus", words=True) == ["Haus", "haus"]
    assert texts(p, "Haus", case=True, words=True) == ["Haus"]


CASES = [
    ["Haus und HAUS"], ["Straße"], ["Größe ÄÖÜ"], ["oﬃziell"], ["eine neue", "Zeile"], ["a  b"],
    ["aaaa"], ["Ab-", "", "satz Trenn­ung"], ["  ", "x "], ["İstanbul ǅ"], [],
]  # fmt: skip


@pytest.mark.parametrize("lines", CASES)
@pytest.mark.parametrize("query", ["haus", "STRASSE", "grösse", "offiziell", "neue zeile", "a b",
                                   "aa", "satz trennung", "x", "i̇stanbul", "ǆ", "Ab"])  # fmt: skip
@pytest.mark.parametrize(("case", "words"), [(False, False), (True, False), (False, True)])
def test_search_finds_what_it_always_found(lines, query, case, words):
    """Searching a page's lines alone gives the very same character spans as its full text."""
    expected = _reference(page(*lines), query, case, words)
    assert Haystack(lines, case).find(query, words=words) == expected
    assert find(page(*lines), query, case=case, words=words) == expected


def _reference(page, query, case, words):
    """Search as it was before ``Haystack``: one character after the other."""

    def fold(text):
        text = unicodedata.normalize("NFKC", text).replace("­", "")
        return text if case else text.casefold()

    needle = " ".join(fold(query).split())
    if not needle:
        return []
    hay, origin = [], []
    for i, char in enumerate(page.chars):
        pieces = [(" ", i - 1)] if i and char.line != page.chars[i - 1].line else []
        for text, at in [*pieces, (fold(char.text), i)]:
            for c in text:
                if c.isspace():
                    if not hay or hay[-1] == " ":
                        continue
                    c = " "
                hay.append(c)
                origin.append(at)
    text, spans, at = "".join(hay), [], "".join(hay).find(needle)
    while at >= 0:
        end = at + len(needle)
        free = (at == 0 or not text[at - 1].isalnum()) and not text[end : end + 1].isalnum()
        if free or not words:
            spans.append((origin[at], origin[end - 1] + 1))
            at = text.find(needle, end)
        else:
            at = text.find(needle, at + 1)
    return spans


def test_haystack_counts_characters():
    assert Haystack(["abc", "", "de"], False).size == 5


@pytest.mark.parametrize(("text", "expected"), [
    ("1-3, 5", [0, 1, 2, 4]), ("8-", [7, 8, 9]), ("-2", [0, 1]), ("3", [2]),
    ("5;1", [4, 0]), (" 2 – 3 ", [1, 2]), ("1,1", [0, 0]),
])  # fmt: skip
def test_page_ranges(text, expected):
    assert page_range.parse(text, 10) == expected


@pytest.mark.parametrize("text", ["", "0", "11", "3-1", "a", "-", "1-2-3", "1 2", ",,", "9-12"])
def test_bad_page_ranges(text):
    with pytest.raises(ValueError, match=r"Seite"):
        page_range.parse(text, 10)


def test_settings_survive_and_tolerate_damage(tmp_path):
    path = tmp_path / "a" / "settings.json"
    s = Settings(path)
    for n in range(12):
        s.add_recent(tmp_path / f"{n}.pdf")
    s.add_recent(tmp_path / "5.pdf")
    again = Settings(path)
    assert again.recent[0].name == "5.pdf"
    assert len(again.recent) == 10
    for broken in ("{", "[]", '{"recent": 5, "theme": null}'):
        path.write_text(broken, "utf-8")
        assert Settings(path)["theme"] == "system"
        assert Settings(path).recent == []
