"""Places to fill in on forms without form fields: blank lines, gaps of underscores, empty boxes.

Only looks; never changes the page. Rectangles are in page space, like form fields.
"""

from __future__ import annotations

import re

import pymupdf

MIN_LINE = 36.0  # points: shorter lines are rules in text, arrows and the like
MAX_WRITE = 18.0  # height of the space above a line that is offered for writing
MIN_WRITE = 8.0
CHECK = (7.0, 22.0)  # side of a check box
MAX_BOX_HEIGHT = 72.0
MAX_PER_PAGE = 300
_GAP = re.compile(r"^(?:_{4,}|[.…]{6,})$")


def _inset(r: pymupdf.Rect, by: float) -> pymupdf.Rect:
    return pymupdf.Rect(r.x0 + by, r.y0 + by, r.x1 - by, r.y1 - by)


def _light(colour) -> bool:
    return colour is None or min(colour) > 0.85


def _segments(page: pymupdf.Page):
    """Horizontal and vertical lines, rectangles, and the extent of every drawing."""
    lines, verticals, boxes, marks = [], [], [], []
    for path in page.get_drawings():
        marks.append(pymupdf.Rect(path["rect"]))
        filled = path.get("fill")
        stroked = path.get("color") is not None
        for item in path["items"]:
            if item[0] == "l":
                a, b = item[1], item[2]
                if abs(a.y - b.y) < 0.8 and stroked:
                    lines.append((min(a.x, b.x), max(a.x, b.x), (a.y + b.y) / 2))
                elif abs(a.x - b.x) < 0.8 and stroked:
                    verticals.append(((a.x + b.x) / 2, min(a.y, b.y), max(a.y, b.y)))
            elif item[0] in ("re", "qu"):
                r = item[1] if item[0] == "re" else item[1].rect
                if r.height < 1.6 and r.width >= MIN_LINE and (stroked or not _light(filled)):
                    lines.append((r.x0, r.x1, (r.y0 + r.y1) / 2))  # a line drawn as a thin bar
                elif r.width >= CHECK[0] and r.height >= CHECK[0] and _light(filled):
                    boxes.append(pymupdf.Rect(r))
    return lines, verticals, boxes, marks


def _text_in(words, area: pymupdf.Rect, skip=()) -> bool:
    for w in words:
        if w in skip:
            continue
        cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
        if area.x0 <= cx <= area.x1 and area.y0 <= cy <= area.y1:
            return True
    return False


def _drawn_in(marks, area: pymupdf.Rect) -> bool:
    """Something drawn inside: a tick, a cross, a line across."""
    inner = _inset(area, 1.5)
    return any(m.intersects(inner) and m != area and area not in m for m in marks)


def _room_above(x0: float, x1: float, y: float, words, lines, boxes) -> float:
    """How much space there is above a line before text or another line."""
    top = y - MAX_WRITE
    for w in words:
        if w[0] < x1 and w[2] > x0 and w[3] <= y + 1:
            top = max(top, w[3])
    for a, b, other in lines:
        if a < x1 and b > x0 and other < y - 0.8:
            top = max(top, other)
    for r in boxes:
        if r.x0 < x1 and r.x1 > x0 and r.y1 < y - 0.8:
            top = max(top, r.y1)
    return y - top


_SPAN = 16_000


def _coordinate(v: float) -> int:
    return min(_SPAN - 1, max(0, round(v) + 1000))


def _blank(rect: pymupdf.Rect, kind: str, size: float = 0.0) -> dict:
    r = [round(v, 2) for v in rect]
    return {
        # Stable while the page does not change, also between two readings; unique on pages
        # up to the largest PDF allows (14 400 points), and small enough for Qt's int.
        "xref": -(1 + _coordinate(rect.x0) * _SPAN + _coordinate(rect.y0)),
        "kind": kind, "rect": r, "name": "", "value": "", "locked": False,
        "computed": False, "blank": True, "lines": False, "max": 0,
        "size": round(size, 1), "on": "Yes",
    }  # fmt: skip


def find(page: pymupdf.Page) -> list[dict]:
    """The empty places to fill in, in reading order."""
    words = page.get_text("words")
    lines, verticals, boxes, marks = _segments(page)
    gaps = [w for w in words if _GAP.match(w[4])]
    out: list[dict] = []
    # Text written over gaps of underscores or dots stands on the gap's baseline.
    candidates = [(x0, x1, y, None) for x0, x1, y in lines if x1 - x0 >= MIN_LINE]
    for w in gaps:
        if w[2] - w[0] >= MIN_LINE * 0.6:
            candidates.append((w[0], w[2], w[3] - 0.15 * (w[3] - w[1]), w))
    for x0, x1, y, gap in candidates:
        if any(abs(r.y1 - y) < 1.5 and r.x0 - 1 <= x0 and x1 <= r.x1 + 1 for r in boxes):
            continue  # the bottom of a box: the box is offered as a whole
        ends = sum(
            1 for vx, vy0, vy1 in verticals
            if vy0 - 1 <= y <= vy1 + 1 and vy1 - vy0 > 6 and min(abs(vx - x0), abs(vx - x1)) < 2
        )  # fmt: skip
        if ends == 2:
            continue  # part of a table grid
        room = _room_above(x0, x1, y, [w for w in words if w is not gap], lines, boxes)
        if room < MIN_WRITE:
            continue
        area = pymupdf.Rect(x0, y - min(room, MAX_WRITE) + 1, x1, y - 1)
        if _text_in(words, area, skip=gaps):
            continue  # already filled in
        out.append(_blank(area, "text", min(11.0, 0.72 * area.height)))
    for r in boxes:
        side = (r.width + r.height) / 2
        if CHECK[0] <= r.width <= CHECK[1] and abs(r.width - r.height) < 3:
            if not _text_in(words, r) and not _drawn_in(marks, r):
                out.append(_blank(r, "check"))
        elif r.width >= MIN_LINE and 12 <= r.height <= MAX_BOX_HEIGHT and side > 0:
            inner = _inset(r, 2)
            if not _text_in(words, inner) and not _drawn_in(marks, r):
                h = min(r.height - 4, MAX_WRITE)
                area = pymupdf.Rect(inner.x0 + 1, inner.y0 + (inner.height - h) / 2,
                                    inner.x1 - 1, inner.y0 + (inner.height + h) / 2)  # fmt: skip
                out.append(_blank(area, "text", min(11.0, 0.72 * h)))
    out = _distinct(out)
    out.sort(key=lambda b: (round(b["rect"][1] / 6), b["rect"][0]))
    return out[:MAX_PER_PAGE]


def _distinct(blanks: list[dict]) -> list[dict]:
    """One per place: a line under a gap of underscores is the same place."""
    kept: list[dict] = []
    for b in blanks:
        r = pymupdf.Rect(b["rect"])
        if not any((r & pymupdf.Rect(k["rect"])).get_area() > 0.5 * r.get_area() for k in kept):
            kept.append(b)
    return kept


MAX_CORNERS = 20_000


def corners(page: pymupdf.Page) -> list[list[float]]:
    """Ends of lines and corners of shapes, for measuring exactly on drawings."""
    seen: set[tuple[float, float]] = set()
    for path in page.get_cdrawings():  # plain tuples: twice as fast on large plans
        for item in path["items"]:
            if item[0] in ("l", "c"):
                points = (item[1], item[-1])
            elif item[0] == "re":
                x0, y0, x1, y1 = item[1]
                points = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
            elif item[0] == "qu":
                points = tuple(item[1])
            else:
                continue
            for x, y in points:
                seen.add((round(x, 2), round(y, 2)))
                if len(seen) >= MAX_CORNERS:
                    return [list(p) for p in seen]
    return [list(p) for p in seen]
