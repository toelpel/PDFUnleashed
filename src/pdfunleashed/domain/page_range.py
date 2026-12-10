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
