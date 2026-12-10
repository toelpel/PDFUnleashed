"""Turning placed words and grid lines into rows of cells."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence

Word = tuple[float, float, float, float, str]  # rectangle and text


def cells(words: Sequence[Word], xs: Sequence[float], ys: Sequence[float]) -> list[list[str]]:
    """The text between the lines ``xs`` and ``ys`` (sorted, with the outer edges)."""
    held: dict[tuple[int, int], list[Word]] = {}
    for w in words:
        col = bisect_right(xs, (w[0] + w[2]) / 2) - 1
        row = bisect_right(ys, (w[1] + w[3]) / 2) - 1
        if 0 <= col < len(xs) - 1 and 0 <= row < len(ys) - 1:
            held.setdefault((row, col), []).append(w)
    return [[_joined(held.get((r, c), ())) for c in range(len(xs) - 1)] for r in range(len(ys) - 1)]


def _joined(words: Sequence[Word]) -> str:
    lines: list[list[Word]] = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        middle = (w[1] + w[3]) / 2
        if (
            lines
            and middle <= lines[-1][0][3]
            and abs(middle - (lines[-1][0][1] + lines[-1][0][3]) / 2) < 0.6 * (w[3] - w[1])
        ):
            lines[-1].append(w)
        else:
            lines.append([w])
    return " ".join(" ".join(w[4] for w in sorted(line, key=lambda w: w[0])) for line in lines)


def guess(words: Sequence[Word], box: Sequence[float]) -> tuple[list[float], list[float]]:
    """Grid lines for a table without drawn ones: where nothing is written, all the way through."""
    x0, y0, x1, y1 = box
    inside = [w for w in words if x0 <= (w[0] + w[2]) / 2 <= x1 and y0 <= (w[1] + w[3]) / 2 <= y1]
    if not inside:
        return [x0, x1], [y0, y1]
    height = sorted(w[3] - w[1] for w in inside)[len(inside) // 2]
    xs = _gaps([(w[0], w[2]) for w in inside], x0, x1, 0.6 * height)
    # Boxes of letters are taller than what is seen; those of close lines touch.
    ys = _gaps([(w[1] + 0.2 * (w[3] - w[1]), w[3] - 0.2 * (w[3] - w[1])) for w in inside],
               y0, y1, 0.0)  # fmt: skip
    return xs, ys


def _gaps(spans: Sequence[tuple[float, float]], low: float, high: float, least: float):
    out, end = [low], None
    for a, b in sorted(spans):
        if end is not None and a - end > least:
            out.append(round((end + a) / 2, 2))
        end = b if end is None else max(end, b)
    return [*out, high]


def tsv(rows: Sequence[Sequence[str]]) -> str:
    return "\n".join("\t".join(" ".join(c.split()) for c in row) for row in rows)
