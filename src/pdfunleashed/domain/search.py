"""Text search on one page: case folding, ligatures, matches across line breaks."""

from __future__ import annotations

import unicodedata

from .text_selection import PageText


def find(page: PageText, query: str, *, case: bool = False, words: bool = False):
    """Character spans ``(start, end)`` of all matches, in reading order."""
    needle = " ".join(_fold(query, case).split())
    if not needle:
        return []
    # ``hay[i]`` came from character ``origin[i]`` of the page.
    hay: list[str] = []
    origin: list[int] = []

    def put(text: str, i: int) -> None:
        for c in text:
            if c.isspace():
                if not hay or hay[-1] == " ":
                    continue
                c = " "
            hay.append(c)
            origin.append(i)

    for i, char in enumerate(page.chars):
        if i and char.line != page.chars[i - 1].line:
            put(" ", i - 1)
        put(_fold(char.text, case), i)
    text = "".join(hay)
    spans, at = [], text.find(needle)
    while at >= 0:
        end = at + len(needle)
        free = (at == 0 or not text[at - 1].isalnum()) and not text[end : end + 1].isalnum()
        if free or not words:
            spans.append((origin[at], origin[end - 1] + 1))
            at = text.find(needle, end)
        else:
            at = text.find(needle, at + 1)
    return spans


def _fold(text: str, case: bool) -> str:
    text = unicodedata.normalize("NFKC", text).replace("­", "")
    return text if case else text.casefold()
