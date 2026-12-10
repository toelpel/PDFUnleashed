"""Recognised text: reading order, which words need a look, and what is worth keeping.

A word is a plain dict, because it travels between processes and is stored in the PDF:
``t`` text, ``q`` corners (x, y clockwise from top left), ``c`` the model's score, ``l`` line
number, and ``ok`` once the user has confirmed it. Scores are not probabilities; see
``docs/phase-3-report.md`` for how the limits below were chosen.
"""

from __future__ import annotations

import re
from statistics import median

UNSURE, DOUBTFUL = 0.975, 0.90  # below: worth a look / probably wrong
UNSURE_NUMBER = 0.985  # a wrong digit hurts more than a wrong letter

_GLUED = re.compile(r"[^\W\d_]{3,}\W?\d")  # "Nr.2025": most likely a lost space

Rect = tuple[float, float, float, float]


def bounds(quad) -> Rect:
    xs, ys = [p[0] for p in quad], [p[1] for p in quad]
    return min(xs), min(ys), max(xs), max(ys)


def level(word: dict) -> str:
    """ "good", "unsure" or "doubtful"."""
    if word.get("ok"):
        return "good"
    if word["c"] < DOUBTFUL:
        return "doubtful"
    if _GLUED.search(word["t"]):
        return "unsure"
    limit = UNSURE_NUMBER if any(c.isdigit() for c in word["t"]) else UNSURE
    return "unsure" if word["c"] < limit else "good"


def without_native(words: list[dict], native: list[Rect]) -> list[dict]:
    """Drop what is already real text on the page; it must not be there twice."""
    out = []
    for word in words:
        x0, y0, x1, y1 = bounds(word["q"])
        area = max(1e-6, (x1 - x0) * (y1 - y0))
        covered = sum(
            max(0.0, min(x1, r[2]) - max(x0, r[0])) * max(0.0, min(y1, r[3]) - max(y0, r[1]))
            for r in native
        )
        if covered < 0.3 * area:
            out.append(word)
    return out


# ------------------------------------------------------------------ reading order
def reading_order(rects: list[Rect]) -> list[int]:
    """Indices of text lines as a person would read them, column by column."""
    if not rects:
        return []
    height = median(r[3] - r[1] for r in rects) or 1.0
    return _order(list(range(len(rects))), rects, height)


def _order(chosen: list[int], rects: list[Rect], height: float) -> list[int]:
    columns = _columns(chosen, rects, height)
    if not columns:
        # Columns may take up only a part of the page: look between its gaps.
        bands = _bands(chosen, rects, height)
        if len(bands) > 1:
            return [i for band in bands for i in _order(band, rects, height)]
        return _rows(chosen, rects)
    left, right, across = columns

    def middle(i: int) -> float:
        return rects[i][1] + rects[i][3]

    # Lines across both columns, such as headings, divide the page into bands.
    out, top = [], float("-inf")
    for row in [*_rows(across, rects), None]:
        bottom = middle(row) if row is not None else float("inf")
        for side in (left, right):
            band = [i for i in side if top <= middle(i) < bottom]
            out += _order(band, rects, height)
        if row is not None:
            out.append(row)
        top = bottom
    return out


def _bands(chosen: list[int], rects: list[Rect], height: float) -> list[list[int]]:
    """Parts of the page with white space right across between them."""
    bands: list[list[int]] = []
    end = 0.0
    for i in sorted(chosen, key=lambda i: rects[i][1]):
        if bands and rects[i][1] - end < 0.3 * height:
            bands[-1].append(i)
        else:
            bands.append([i])
        end = max(end, rects[i][3]) if len(bands[-1]) > 1 else rects[i][3]
    return bands


def _columns(chosen: list[int], rects: list[Rect], height: float):
    """Lines left of, right of and across the white strip between columns of running text.

    Cells of a table are short; those are read row by row instead.
    """
    best = None
    for x in {rects[i][0] for i in chosen}:
        left = [i for i in chosen if rects[i][2] <= x - 0.8 * height]
        right = [i for i in chosen if rects[i][0] >= x - 0.2 * height]
        if len(left) + len(right) <= (best[0] if best else 0.6 * len(chosen)):
            continue
        if all(
            len(side) >= 2
            and median(rects[i][2] - rects[i][0] for i in side)
            >= (8 if len(side) > 2 else 12) * height
            for side in (left, right)
        ):
            known = {*left, *right}
            best = len(known), (left, right, [i for i in chosen if i not in known])
    return best[1] if best else None


def _rows(chosen: list[int], rects: list[Rect]) -> list[int]:
    rows: list[list[int]] = []
    for i in sorted(chosen, key=lambda i: rects[i][1] + rects[i][3]):
        _, y0, _, y1 = rects[i]
        if rows:
            _, r0, _, r1 = rects[rows[-1][0]]
            if abs(y0 + y1 - r0 - r1) < min(y1 - y0, r1 - r0):
                rows[-1].append(i)
                continue
        rows.append([i])
    return [i for row in rows for i in sorted(row, key=lambda i: rects[i][0])]


# ------------------------------------------------------------------ words of a line
def split_line(text: str, quad, score: float, found: list[tuple]) -> list[dict]:
    """The words of a recognised line; ``found``: (text, score, quad) from the recogniser."""
    words = text.split()
    if [w[0] for w in found] == words:
        return [{"t": t, "q": [list(p) for p in q], "c": float(c)} for t, c, q in found]
    # It split the line differently: place the words by their share of the line instead.
    tl, tr, br, bl = quad
    total, at, out = max(1, len(text)), 0, []
    for word in words:
        start = text.index(word, at)
        at = start + len(word)
        a, b = start / total, at / total

        def along(p, q, f):
            return [p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f]

        corners = [along(tl, tr, a), along(tl, tr, b), along(bl, br, b), along(bl, br, a)]
        out.append({"t": word, "q": corners, "c": score})
    return out
