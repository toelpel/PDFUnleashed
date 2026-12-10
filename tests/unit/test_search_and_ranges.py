import pytest

from pdfunleashed.domain import page_range
from pdfunleashed.domain.search import find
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
