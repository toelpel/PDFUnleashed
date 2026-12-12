"""Page ranges as people type them: ``1-3, 5, 8-``."""

from __future__ import annotations

import re

_PART = re.compile(r"(\d+)?\s*(-)?\s*(\d+)?")


def parse(text: str, count: int) -> list[int]:
    """Zero-based pages in the order given. Raises ValueError with a message for the user."""
    pages: list[int] = []
    for raw in text.replace(";", ",").replace("–", "-").split(","):
        part = raw.strip()
        if not part:
            continue
        m = _PART.fullmatch(part)
        if not m or part == "-" or (m[1] and m[3] and not m[2]):
            raise ValueError(f"«{part}» ist kein Seitenbereich. Beispiel: 1-3, 5")
        first = int(m[1]) if m[1] else 1
        last = int(m[3]) if m[3] else (count if m[2] else first)
        if not 1 <= first <= last <= count:
            raise ValueError(f"«{part}» liegt ausserhalb der Seiten 1 bis {count}.")
        pages += range(first - 1, last)
    if not pages:
        raise ValueError("Bitte mindestens eine Seite angeben.")
    return pages


def describe(pages: list[int]) -> str:
    """Zero-based pages as people write them: ``1-3, 5``."""
    runs: list[list[int]] = []
    for n in sorted(set(pages)):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ", ".join(f"{a + 1}" if a == b else f"{a + 1}-{b + 1}" for a, b in runs)


def interleaved(count: int, reverse: bool) -> list[int]:
    """New page order when the second half are the backs of the first half.

    ``reverse``: the backs were scanned after turning the stack over, so last to first.
    """
    half = count // 2
    backs = list(range(half, count))[:: -1 if reverse else 1]
    return [n for pair in zip(range(half), backs, strict=True) for n in pair]
