"""Finds personal data by its pattern: accounts, cards, e-mail addresses, phone and AHV numbers."""

from __future__ import annotations

import re

from .text_selection import PageText

KINDS = ("email", "phone", "iban", "ahv", "card")

_PATTERNS = {
    "email": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    # International or Swiss national numbers; plain digit groups are too often something else.
    "phone": re.compile(r"(?<![\w+.])(?:\+|00)[1-9]\d{0,2}[ \u00a0./()-]*(?:\d[ \u00a0./()-]*){7,11}\d(?!\w)"
                        r"|(?<![\w+.])0[1-9]\d[ \u00a0./-]?\d{3}[ \u00a0./-]?\d{2}[ \u00a0./-]?\d{2}(?![\w.])"),
    "iban": re.compile(r"(?<!\w)[A-Z]{2}\d{2}(?:[ \u00a0]?[A-Z0-9]{4}){2,7}(?:[ \u00a0]?[A-Z0-9]{1,3})?(?!\w)"),
    "ahv": re.compile(r"(?<!\w)756[. \u00a0]?\d{4}[. \u00a0]?\d{4}[. \u00a0]?\d{2}(?!\w)"),
    "card": re.compile(r"(?<![\w.])[3-6](?:[ \u00a0-]?\d){12,18}(?![\w.])"),
}  # fmt: skip


def _joined(page: PageText) -> tuple[str, list[int]]:
    """The page as one text, lines joined by a space, and for each letter its character."""
    text, origin = [], []
    for i, char in enumerate(page.chars):
        if i and char.line != page.chars[i - 1].line:
            text.append(" ")
            origin.append(i - 1)
        for c in char.text:
            text.append(c)
            origin.append(i)
    return "".join(text), origin


WORD = re.compile(r"\w+(?:[-_]\w+)*|\S")  # as the name finder of ADR-0012 splits text


def words(page: PageText) -> list[tuple[str, int, int]]:
    """The words of a page, each with its character span ``(start, end)``."""
    whole, origin = _joined(page)
    return [(m[0], origin[m.start()], origin[m.end() - 1] + 1) for m in WORD.finditer(whole)]


def find(page: PageText, kinds) -> list[tuple[int, int]]:
    """Character spans ``(start, end)``; longer ones win where patterns overlap."""
    whole, origin = _joined(page)
    spans = []
    for kind in kinds:
        for m in _PATTERNS[kind].finditer(whole):
            if _valid(kind, m[0]):
                spans.append((origin[m.start()], origin[m.end() - 1] + 1))
    out: list[tuple[int, int]] = []
    for a, b in sorted(spans, key=lambda s: s[0] - s[1]):
        if all(b <= x or a >= y for x, y in out):
            out.append((a, b))
    return sorted(out)


def _valid(kind: str, text: str) -> bool:
    compact = re.sub(r"[^A-Za-z0-9]", "", text)
    if kind == "iban":
        moved = compact[4:] + compact[:4]
        return 15 <= len(compact) <= 34 and int("".join(str(int(c, 36)) for c in moved)) % 97 == 1
    if kind == "ahv":
        digits = [int(c) for c in compact]
        return sum(d * (1 + 2 * (i % 2)) for i, d in enumerate(digits)) % 10 == 0
    if kind == "card":
        doubled = [int(c) * (1 + i % 2) for i, c in enumerate(reversed(compact))]
        return sum(d - 9 * (d > 9) for d in doubled) % 10 == 0 and len(set(compact)) > 1
    return True
