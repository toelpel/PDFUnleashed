"""Text search on one page: case folding, ligatures, matches across line breaks."""

from __future__ import annotations

import unicodedata
from array import array
from collections.abc import Iterable
from functools import lru_cache

from .text_selection import PageText


class Haystack:
    """A page's text as search sees it, made once and searched for any number of queries.

    Built from the texts of its lines alone, so the positions of the characters need not be
    known until a match is found. Character ``n`` is the n-th character of all lines together.
    """

    __slots__ = ("_case", "_origin", "_text", "size")

    def __init__(self, lines: Iterable[str], case: bool):
        hay: list[str] = []
        origin = array("I")  # ``hay[i]`` came from character ``origin[i]`` of the page

        def put(text: str, i: int) -> None:
            for c in text:
                if c.isspace():
                    if not hay or hay[-1] == " ":
                        continue
                    c = " "
                hay.append(c)
                origin.append(i)

        i = 0
        for line in lines:
            if not line:
                continue
            if i:
                put(" ", i - 1)  # a line break is a space
            for char in line:
                put(_fold_char(char, case), i)
                i += 1
        self._text, self._origin, self._case, self.size = "".join(hay), origin, case, i

    def find(self, query: str, *, words: bool = False) -> list[tuple[int, int]]:
        """Character spans ``(start, end)`` of all matches, in reading order."""
        needle = " ".join(_fold(query, self._case).split())
        if not needle:
            return []
        text, origin = self._text, self._origin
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


def find(page: PageText, query: str, *, case: bool = False, words: bool = False):
    """Character spans ``(start, end)`` of all matches, in reading order."""
    lines: list[str] = []
    for i, char in enumerate(page.chars):
        if i and char.line == page.chars[i - 1].line:
            lines[-1] += char.text
        else:
            lines.append(char.text)
    return Haystack(lines, case).find(query, words=words)


def _fold(text: str, case: bool) -> str:
    text = unicodedata.normalize("NFKC", text).replace("­", "")
    return text if case else text.casefold()


@lru_cache(maxsize=4096)
def _fold_char(char: str, case: bool) -> str:
    if char.isascii():  # most of what is searched; NFKC leaves it as it is
        return char if case else char.lower()
    return _fold(char, case)
