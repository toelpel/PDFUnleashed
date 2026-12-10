"""Comparing two open documents (PRD X03): their text, and what else can be seen."""

from __future__ import annotations

from collections.abc import Callable

import pymupdf

from pdfunleashed.domain import compare

DPI = 72
CELL = 6  # pixels; differences are looked for in squares of this size
TOLERANCE = 48  # of 255; below it is only differently smoothed
GAP = 14.0  # points; closer differences are shown as one


def page_words(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, str]]:
    """The words of a page as it is seen, in reading order."""
    turn = page.rotation_matrix
    return [
        (pymupdf.Rect(w[:4]) * turn, w[4])
        for w in page.get_text("words", flags=pymupdf.TEXTFLAGS_WORDS & ~pymupdf.TEXT_PRESERVE_LIGATURES)
    ]  # fmt: skip


def pages(
    a: pymupdf.Document, b: pymupdf.Document, progress: Callable[[int], None] | None = None
) -> list[list[int | None]]:
    texts: list[list[list[str]]] = [[], []]
    for k, doc in enumerate((a, b)):
        for page in doc:
            texts[k].append([w for _, w in page_words(page)])
            if progress and page.number % 20 == 0:
                progress(page.number)
    return [list(pair) for pair in compare.align(*texts)]


def pair(a: pymupdf.Page, b: pymupdf.Page) -> list[dict]:
    """The differences of two pages, from top to bottom; rectangles as the pages are seen."""
    wa, wb = page_words(a), page_words(b)
    out = []
    moved_a, moved_b = set(range(len(wa))), set(range(len(wb)))
    changed = compare.words([w for _, w in wa], [w for _, w in wb])
    for old, new in changed:
        out.append({
            "kind": "text", "old": " ".join(wa[i][1] for i in old),
            "new": " ".join(wb[i][1] for i in new),
            "a": _lines([wa[i][0] for i in old]), "b": _lines([wb[i][0] for i in new]),
        })  # fmt: skip
    for i, j in _unchanged(changed, len(wa), len(wb)):
        ra, rb = wa[i][0], wb[j][0]
        if (
            max(abs(p - q) for p, q in zip(ra, rb, strict=True)) < 1
        ):  # only these may look different
            moved_a.discard(i)
            moved_b.discard(j)
    masks = [wa[i][0] for i in moved_a] + [wb[j][0] for j in moved_b]
    for box in _looks(a, b, masks):
        out.append({"kind": "look", "old": "", "new": "", "a": [box], "b": [box]})
    out.sort(key=lambda d: min((r[1] for r in (*d["a"], *d["b"])), default=0))
    return out


def _unchanged(changed, count_a: int, count_b: int):
    i = j = 0
    for old, new in [*changed, (range(count_a, count_a), range(count_b, count_b))]:
        while i < old.start:
            yield i, j
            i, j = i + 1, j + 1
        i, j = old.stop, new.stop


def _lines(rects: list[pymupdf.Rect]) -> list[list[float]]:
    """One rectangle per line instead of one per word."""
    out: list[pymupdf.Rect] = []
    for r in rects:
        last = out[-1] if out else None
        if last and abs(last.y0 - r.y0) < 3 and abs(last.y1 - r.y1) < 3 and r.x0 >= last.x0:
            out[-1] = last | r
        else:
            out.append(pymupdf.Rect(r))
    return [[round(v, 2) for v in r] for r in out]


def _looks(a: pymupdf.Page, b: pymupdf.Page, masks: list[pymupdf.Rect]) -> list[list[float]]:
    """Where the pages look different, apart from ``masks``."""
    if abs(a.rect.width - b.rect.width) > 1 or abs(a.rect.height - b.rect.height) > 1:
        return [[0, 0, round(a.rect.width, 2), round(a.rect.height, 2)]]
    pa, pb = (p.get_pixmap(dpi=DPI, colorspace="rgb", alpha=False) for p in (a, b))
    w, h = min(pa.width, pb.width), min(pa.height, pb.height)
    sa, sb = pa.samples, pb.samples
    scale = DPI / 72
    cells: set[tuple[int, int]] = set()
    for y in range(h):
        ra, rb = sa[y * pa.stride :][: w * 3], sb[y * pb.stride :][: w * 3]
        if ra == rb:
            continue
        for cx in range(0, w, CELL):
            ka, kb = ra[cx * 3 : (cx + CELL) * 3], rb[cx * 3 : (cx + CELL) * 3]
            if ka != kb and max(abs(p - q) for p, q in zip(ka, kb, strict=True)) > TOLERANCE:
                cells.add((cx // CELL, y // CELL))
    hidden = [_grown(m, 2) for m in masks]
    boxes = []
    for cx, cy in cells:
        box = pymupdf.Rect(cx, cy, cx + 1, cy + 1) * (CELL / scale)
        middle = (box.tl + box.br) / 2
        if not any(m.contains(middle) or m.contains(box) for m in hidden):
            boxes.append(box)
    return [[round(v, 2) for v in box] for box in _merge(boxes)]


def _grown(r: pymupdf.Rect, by: float) -> pymupdf.Rect:
    return pymupdf.Rect(r.x0 - by, r.y0 - by, r.x1 + by, r.y1 + by)


def _merge(boxes: list[pymupdf.Rect]) -> list[pymupdf.Rect]:
    out: list[pymupdf.Rect] = []
    for box in sorted(boxes, key=lambda r: (r.y0, r.x0)):
        while True:
            near = _grown(box, GAP)
            hit = next((o for o in out if o.intersects(near)), None)
            if hit is None:
                break
            out.remove(hit)
            box = box | hit
        out.append(box)
    return out
