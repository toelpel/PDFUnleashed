"""What is said when a page is read aloud."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Protocol

_COMMON = {
    "de": {"der", "die", "und", "das", "ist", "nicht", "von", "mit", "den", "für", "ein", "eine"},
    "fr": {"le", "la", "les", "et", "des", "est", "une", "pour", "dans", "que", "du", "qui"},
    "it": {"il", "di", "che", "è", "per", "una", "gli", "con", "non", "della", "sono", "del"},
    "en": {"the", "and", "of", "to", "is", "in", "that", "for", "with", "are", "this", "be"},
    "es": {"el", "los", "las", "y", "que", "por", "una", "con", "para", "del", "es", "se"},
}


class _Char(Protocol):
    text: str
    rect: tuple[float, float, float, float]
    line: int


def spoken(chars: Sequence[_Char], start: int = 0) -> tuple[str, list[int]]:
    """The text to say, and for each of its characters which one on the page it is."""
    out: list[str] = []
    places: list[int] = []

    def add(text: str, place: int) -> None:
        out.append(text)
        places.append(place)

    for i in range(start, len(chars)):
        c = chars[i]
        if i > start and c.line != chars[i - 1].line and out:
            before = chars[i - 1]
            if (
                out[-1] in "-­" and len(out) > 1 and out[-2].isalpha() and c.text.islower()
            ):  # a word broken at the end of the line
                out.pop()
                places.pop()
            else:
                gap = c.rect[1] - before.rect[3]
                height = max(1.0, before.rect[3] - before.rect[1])
                if gap > 0.6 * height and out[-1].isalnum():  # a heading: take a breath
                    add(".", i - 1)
                add(" ", i - 1)
        text = c.text if len(c.text) == 1 and 32 <= ord(c.text) <= 0xFFFF else " "
        if text == " " and out and out[-1] == " ":
            continue
        if text in "._-" and "".join(out[-3:]) == text * 3:
            continue  # the dots of a table of contents
        add(text, i)
    return "".join(out), places


def language(text: str, fallback: str = "de") -> str:
    words = re.findall(r"[^\W\d_]+", text.lower())[:600]
    scores = {code: sum(w in common for w in words) for code, common in _COMMON.items()}
    best = max(scores, key=scores.__getitem__)
    return best if scores[best] > 2 and scores[best] > scores.get(fallback, 0) else fallback
