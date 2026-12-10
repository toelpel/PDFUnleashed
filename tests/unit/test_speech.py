from pdfunleashed.domain import speech
from pdfunleashed.domain.text_selection import PageText


def page(*lines, gaps=None):
    y, out = 50.0, []
    for n, text in enumerate(lines):
        y += 14 + (gaps or {}).get(n, 0)
        out.append(
            {"t": text, "r": [[10 + 6 * i, y - 10, 16 + 6 * i, y] for i in range(len(text))]}
        )
    return PageText(out).chars


def test_words_belong_together():
    chars = page("Die Donau-", "dampfschiff-", "Fahrt 😀 endet.", "Ende")
    text, places = speech.spoken(chars)
    assert text == "Die Donaudampfschiff- Fahrt endet. Ende"
    assert len(text) == len(places)
    for word in ("Fahrt", "dampf", "Ende"):
        at = text.index(word)
        assert "".join(chars[p].text for p in places[at : at + len(word)]) == word


def test_pauses_and_dots():
    assert speech.spoken(page("Titel", "Absatz", gaps={1: 20}))[0] == "Titel. Absatz"
    assert speech.spoken(page("Kapitel ........... 3"))[0] == "Kapitel ... 3"
    assert speech.spoken(page("Eins zwei"), 5)[0] == "zwei"
    assert speech.spoken([]) == ("", [])


def test_language():
    assert speech.language("Le chat est dans la maison et les enfants") == "fr"
    assert speech.language("Das ist der Text und die Frau") == "de"
    assert speech.language("The house is in the middle of the town") == "en"
    assert speech.language("1234", "it") == "it"
