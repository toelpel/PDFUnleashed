"""Cuts a page into passages for the search by meaning (ADR-0012): paragraphs of a few sentences.

A passage is what a hit shows. Too short and it has no meaning of its own (a heading, a page
number), too long and the one sentence that matters drowns in the rest.
"""

from __future__ import annotations

from .text_selection import PageText

FEWEST_WORDS = 12  # shorter paragraphs, such as headings, go with the next one
MOST_WORDS = 90  # longer ones are cut between lines


def _words(page: PageText, first: int, last: int) -> int:
    return len(page.text(first, last).split())


def _paragraphs(page: PageText) -> list[list[tuple[int, int]]]:
    """Lines (first, last) grouped where the gap between lines is wider than usual or the text
    moves up again (a new column)."""
    out: list[list[tuple[int, int]]] = []
    before = None
    for first, last, (x0, y0, x1, y1) in page.lines:
        if before is not None:
            by0, by1 = before[1], before[3]
            height = max(1.0, by1 - by0)
            new = y0 < by0 - height / 2 or y0 - by1 > 0.6 * height
            if not new:
                out[-1].append((first, last))
                before = (x0, y0, x1, y1)
                continue
        out.append([(first, last)])
        before = (x0, y0, x1, y1)
    return out


def passages(page: PageText) -> list[tuple[int, int]]:
    """Character spans ``(start, end)`` of the page's passages, in reading order."""
    pieces: list[list[tuple[int, int]]] = []
    for lines in _paragraphs(page):
        piece: list[tuple[int, int]] = []
        count = 0
        for first, last in lines:
            n = _words(page, first, last)
            if piece and count + n > MOST_WORDS:
                pieces.append(piece)
                piece, count = [], 0
            piece.append((first, last))
            count += n
        pieces.append(piece)
    out: list[tuple[int, int]] = []
    waiting: tuple[int, int] | None = None  # a short piece, kept for the next one
    for piece in pieces:
        span = (piece[0][0], piece[-1][1])
        if waiting:
            span = (waiting[0], span[1])
            waiting = None
        if _words(page, *span) < FEWEST_WORDS:
            waiting = span
        else:
            out.append(span)
    if waiting:
        if out and _words(page, *out[-1]) + _words(page, *waiting) <= MOST_WORDS + FEWEST_WORDS:
            out[-1] = (out[-1][0], waiting[1])
        elif page.text(*waiting).strip():
            out.append(waiting)
    return out
