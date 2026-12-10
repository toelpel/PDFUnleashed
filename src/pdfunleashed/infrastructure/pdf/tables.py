"""Finding the grid of a table in a part of a page (PRD E10)."""

from __future__ import annotations

import contextlib

import pymupdf

from pdfunleashed.domain import tables

NEAR = 3.0  # points; closer lines are the same one


def describe(page: pymupdf.Page, box: list[float]) -> dict:
    """Words and grid lines inside ``box``, all as the page is seen."""
    turn = page.rotation_matrix
    area = pymupdf.Rect(box)
    words = []
    for w in page.get_text("words"):
        r = (pymupdf.Rect(w[:4]) * turn).normalize()
        if area.contains((r.tl + r.br) / 2):
            words.append([*(round(v, 2) for v in r), w[4]])
    xs, ys = _drawn(page, area)
    ruled = len(xs) > 2 or len(ys) > 2
    if not ruled:
        xs, ys = tables.guess([tuple(w) for w in words], box)
    elif len(xs) < 3:  # only rows are ruled
        xs, _ = tables.guess([tuple(w) for w in words], box)
    elif len(ys) < 3:
        _, ys = tables.guess([tuple(w) for w in words], box)
    if ruled:  # space around the table that was marked as well
        middles = [((w[0] + w[2]) / 2, (w[1] + w[3]) / 2) for w in words]
        xs = _used(xs, [m[0] for m in middles], area.x0, area.x1)
        ys = _used(ys, [m[1] for m in middles], area.y0, area.y1)
    return {"words": words, "xs": xs, "ys": ys, "ruled": ruled}


def _drawn(page: pymupdf.Page, area: pymupdf.Rect) -> tuple[list[float], list[float]]:
    """The straight lines of a table."""
    turn = page.rotation_matrix
    upright: list[pymupdf.Rect] = []
    level: list[pymupdf.Rect] = []
    with contextlib.suppress(RuntimeError, ValueError):
        for drawing in page.get_cdrawings():
            for item in drawing["items"]:
                if item[0] == "l":
                    edges = [(item[1], item[2])]
                elif item[0] == "re":
                    x0, y0, x1, y1 = item[1]
                    if x1 - x0 < NEAR or y1 - y0 < NEAR:  # a line drawn as a thin box
                        edges = [((x0, y0), (x1, y1))]
                    else:
                        edges = [((x0, y0), (x1, y0)), ((x0, y1), (x1, y1)),
                                 ((x0, y0), (x0, y1)), ((x1, y0), (x1, y1))]  # fmt: skip
                else:
                    continue
                for a, b in edges:
                    p, q = pymupdf.Point(a) * turn, pymupdf.Point(b) * turn
                    r = pymupdf.Rect(min(p.x, q.x), min(p.y, q.y), max(p.x, q.x), max(p.y, q.y))
                    if r.width < NEAR <= r.height:
                        upright.append(r)
                    elif r.height < NEAR <= r.width:
                        level.append(r)
    xs = _lines([(r.x0 + r.x1) / 2 for r in upright if r.y1 > area.y0 and r.y0 < area.y1],
                area.x0, area.x1)  # fmt: skip
    ys = _lines([(r.y0 + r.y1) / 2 for r in level if r.x1 > area.x0 and r.x0 < area.x1],
                area.y0, area.y1)  # fmt: skip
    return xs, ys


def _lines(values: list[float], low: float, high: float) -> list[float]:
    out: list[float] = []
    for v in sorted(v for v in values if low - NEAR <= v <= high + NEAR):
        if out and v - out[-1] < NEAR:
            continue
        out.append(round(v, 2))
    # The edges of the area, unless the outer lines of the table are already there.
    if not out:
        return [low, high]
    if out[0] - low > 2 * NEAR:
        out.insert(0, low)
    if high - out[-1] > 2 * NEAR:
        out.append(high)
    return out


def _used(lines: list[float], at: list[float], low: float, high: float) -> list[float]:
    """Without the outer strips that only come from the marked area and hold no text."""
    if len(lines) > 2 and lines[0] == low and not any(v < lines[1] for v in at):
        lines = lines[1:]
    if len(lines) > 2 and lines[-1] == high and not any(v > lines[-2] for v in at):
        lines = lines[:-1]
    return lines
