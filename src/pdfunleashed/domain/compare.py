"""What is different between two texts: which pages belong together, and which words changed."""

from __future__ import annotations

from collections import Counter
from difflib import SequenceMatcher

SAME_PAGE = 0.3  # share of common words from which two pages count as versions of each other
MAX_BLOCK = 80  # longer runs of changed pages are simply paired in order


def likeness(a: Counter, b: Counter) -> float:
    total = a.total() + b.total()
    return 2 * (a & b).total() / total if total else 1.0


def align(a: list[list[str]], b: list[list[str]]) -> list[tuple[int | None, int | None]]:
    """Pairs of pages (lists of words). None: the page has no counterpart."""
    out: list[tuple[int | None, int | None]] = []
    keys_a, keys_b = [tuple(p) for p in a], [tuple(p) for p in b]
    for tag, a0, a1, b0, b1 in SequenceMatcher(None, keys_a, keys_b, False).get_opcodes():
        if tag == "equal":
            out += zip(range(a0, a1), range(b0, b1), strict=True)
        else:
            out += _align_block(a, b, range(a0, a1), range(b0, b1))
    return out


def _align_block(a, b, rows: range, cols: range) -> list[tuple[int | None, int | None]]:
    if not rows or not cols:
        return [(i, None) for i in rows] + [(None, j) for j in cols]
    if max(len(rows), len(cols)) > MAX_BLOCK:
        n = min(len(rows), len(cols))
        pairs = list(zip(rows[:n], cols[:n], strict=True))
        return [*pairs, *((i, None) for i in rows[n:]), *((None, j) for j in cols[n:])]
    bags_a, bags_b = [Counter(a[i]) for i in rows], [Counter(b[j]) for j in cols]
    # The pairing in order that has most in common. A page alone costs nothing but gains nothing.
    best = [[0.0] * (len(cols) + 1) for _ in range(len(rows) + 1)]
    for r in range(len(rows) - 1, -1, -1):
        for c in range(len(cols) - 1, -1, -1):
            like = likeness(bags_a[r], bags_b[c])
            # Scans have no words; their pages are paired in order.
            match = like if like >= SAME_PAGE else (0.01 if len(rows) == len(cols) == 1 else -1.0)
            best[r][c] = max(best[r + 1][c], best[r][c + 1], match + best[r + 1][c + 1])
    out: list[tuple[int | None, int | None]] = []
    r = c = 0
    while r < len(rows) and c < len(cols):
        if best[r][c] == best[r + 1][c]:
            out.append((rows[r], None))
            r += 1
        elif best[r][c] == best[r][c + 1]:
            out.append((None, cols[c]))
            c += 1
        else:
            out.append((rows[r], cols[c]))
            r, c = r + 1, c + 1
    out += [(i, None) for i in rows[r:]] + [(None, j) for j in cols[c:]]
    return out


def words(a: list[str], b: list[str]) -> list[tuple[range, range]]:
    """Runs of words that differ: which of ``a`` became which of ``b``."""
    return [
        (range(a0, a1), range(b0, b1))
        for tag, a0, a1, b0, b1 in SequenceMatcher(None, a, b, False).get_opcodes()
        if tag != "equal"
    ]
