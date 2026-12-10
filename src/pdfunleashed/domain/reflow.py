"""Turning the lines of pages into flowing text: paragraphs, headings, lists and tables.

Input are plain items in reading order, see ``Line`` and ``Box``; output are ``Piece``s.
Nothing here corrects text. The only change is that a hyphen at the end of a line may go.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import median
from typing import NamedTuple

Rect = tuple[float, float, float, float]

BULLET = re.compile(r"^([•‣▪●○◦·–—\-]|\(?\d{1,3}[.)]|\(?[a-z][.)])\s+\S")
_ENDED = re.compile(r"[.!?:;…][\"'”“»«)\]]*\s*$")
_HYPHEN = re.compile(r"[^\W\d_]{2}[-­‐]$")
_AND = re.compile(r"^(und|oder|bzw|sowie|and|or|et|ou|e|o)\b")
WIDE = 1.5  # in text heights; a gap like this within a line parts two columns of a table


class Run(NamedTuple):
    text: str
    size: float
    bold: bool = False
    italic: bool = False
    mono: bool = False
    raised: bool = False
    colour: str = ""
    link: str = ""


@dataclass
class Line:
    rect: Rect
    runs: list[Run]
    page: int = 0

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)

    @property
    def size(self) -> float:
        """The size most of the line is set in."""
        sizes: Counter[float] = Counter()
        for r in self.runs:
            sizes[r.size] += len(r.text)
        return sizes.most_common(1)[0][0]

    @property
    def height(self) -> float:
        return self.rect[3] - self.rect[1]

    @property
    def bold(self) -> bool:
        return all(r.bold for r in self.runs if r.text.strip())


@dataclass
class Box:
    """A picture or a ruled table."""

    rect: Rect
    rows: list[list[str]] | None = None
    picture: str = ""
    page: int = 0
    head: bool = False  # the first row stands out


@dataclass
class Piece:
    kind: str  # paragraph, heading, item, table, picture, page
    runs: list[Run] = field(default_factory=list)
    level: int = 0
    rows: list[list[str]] | None = None
    ruled: bool = False
    head: bool = False
    picture: str = ""
    width: float = 0
    indent: float = 0

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)


# ------------------------------------------------------------------ repeated on every page
def repeated(pages: Sequence[Sequence[Line]], heights: Sequence[float]) -> list[Line]:
    """Headers, footers and page numbers: the same at the same place on most pages."""
    if len(pages) < 3:
        return []
    body = body_size([x for p in pages for x in p])
    found: dict[tuple, dict[int, Line]] = {}
    for n, (lines, height) in enumerate(zip(pages, heights, strict=True)):
        for line in lines:
            middle = (line.rect[1] + line.rect[3]) / 2
            if 0.09 * height < middle < 0.91 * height:
                continue
            text = " ".join(line.text.split())
            if line.size < 1.17 * body:  # «1. Chapter», «2. Chapter» in large letters are not
                text = re.sub(r"[0-9]+", "#", text)
            key = text, round(middle / 6)
            found.setdefault(key, {}).setdefault(n, line)
    least = max(3, len(pages) / 2)
    return [line for held in found.values() if len(held) >= least for line in held.values()]


# ------------------------------------------------------------------ flowing text
def body_size(lines: Sequence[Line]) -> float:
    sizes: Counter[float] = Counter()
    for line in lines:
        for r in line.runs:
            sizes[round(r.size * 2) / 2] += len(r.text)
    return sizes.most_common(1)[0][0] if sizes else 11.0


def pieces(pages: Sequence[Sequence[Line | Box]], keep_pages: bool = False) -> list[Piece]:
    lines = [x for p in pages for x in p if isinstance(x, Line)]
    size = body_size(lines)
    levels = _levels(lines, size)
    out: list[Piece] = []
    for n, items in enumerate(pages):
        if n and keep_pages:
            out.append(Piece("page"))
        fresh = True
        for group in _groups(_rows(items)):
            first = group[0]
            if isinstance(first, Box):
                width = first.rect[2] - first.rect[0]
                if first.rows is not None:
                    out.append(Piece("table", rows=first.rows, ruled=True, head=first.head))
                else:
                    out.append(Piece("picture", picture=first.picture, width=width))
            elif len(first) > 1:  # parts with wide gaps
                if len(group) > 1:
                    out.append(Piece("table", rows=[[p.text.strip() for p in r] for r in group]))
                else:
                    runs = _joined(first, " ")
                    out.append(Piece("paragraph", runs))
            else:
                _add(out, [r[0] for r in group], levels, fresh and not keep_pages)
            fresh = False
    return out


Row = list[Line]  # the parts of one line, more than one only with wide gaps


def _rows(items: Sequence[Line | Box]) -> list[Row | Box]:
    out: list[Row | Box] = []
    for item in items:
        if isinstance(item, Line) and out and isinstance(out[-1], list):
            last = out[-1][-1]
            (_, a0, a1, a2), (x0, b0, _, b2) = last.rect, item.rect
            overlap = min(a2, b2) - max(a0, b0)
            if overlap > 0.5 * min(last.height, item.height) and x0 >= a1 - 0.2 * item.height:
                # The gap of «1.  Heading» belongs to the line.
                short = len(last.text.strip()) <= 3 and len(out[-1]) == 1
                if x0 - a1 < WIDE * item.height or short:
                    space = "" if x0 - a1 < 0.12 * item.height else " "
                    runs = _joined([last, item], space)
                    rect = (last.rect[0], min(a0, b0), item.rect[2], max(a2, b2))
                    out[-1][-1] = Line(rect, runs, last.page)
                else:
                    out[-1].append(item)
                continue
        out.append([item] if isinstance(item, Line) else item)
    return out


def _joined(lines: Sequence[Line], space: str) -> list[Run]:
    runs: list[Run] = []
    for line in lines:
        if runs and space and not runs[-1].text.endswith(" ") and not line.text.startswith(" "):
            runs.append(runs[-1]._replace(text=space, link="", raised=False))
        runs += line.runs
    return runs


def _groups(rows: Sequence[Row | Box]) -> list[list]:
    """Boxes alone; rows with the same columns together; lines of one paragraph together."""
    out: list[list] = []
    for row in rows:
        last = out[-1][-1] if out else None
        if isinstance(row, Box) or isinstance(last, Box) or last is None:
            out.append([row])
        elif len(row) > 1 or len(last) > 1:
            if len(row) == len(last) and all(_under(a, b) for a, b in zip(last, row, strict=True)):
                out[-1].append(row)
            else:
                out.append([row])
        elif _continues([r[0] for r in out[-1]], row[0]):
            out[-1].append(row)
        else:
            out.append([row])
    return out


def _under(a: Line, b: Line) -> bool:
    near = 0.7 * b.height
    return (abs(a.rect[0] - b.rect[0]) < near or abs(a.rect[2] - b.rect[2]) < near) and (
        0 < b.rect[1] - a.rect[1] < 4 * b.height
    )


def _continues(group: list[Line], line: Line) -> bool:
    last = group[-1]
    if not _alike(last, line) or BULLET.match(line.text):
        return False
    step = line.rect[1] - last.rect[1]
    if not 0 < step < 2.4 * last.height:
        return False
    if len(group) > 1:  # the distance of its lines is known
        if step > 1.25 * median(b.rect[1] - a.rect[1] for a, b in zip(group, group[1:])):  # noqa: B905, RUF007
            return False
    elif line.rect[1] - last.rect[3] > 0.5 * last.height:
        return False
    if line.rect[0] >= last.rect[2] or line.rect[2] <= last.rect[0]:
        return False
    if BULLET.match(group[0].text) and line.rect[0] < group[0].rect[0] - 0.5 * line.height:
        return False  # the text after a list
    indent = line.rect[0] - last.rect[0]
    if len(group) > 1 and 0.8 * line.height < indent < 5 * line.height:
        return False  # first line of the next paragraph
    # A line that had room for the next word ended on purpose.
    word = len(line.text.split()[0]) / max(1, len(line.text)) * (line.rect[2] - line.rect[0])
    right = max(x.rect[2] for x in [*group, line])
    return right - last.rect[2] < word + 1.5 * line.height


def _alike(a: Line, b: Line) -> bool:
    return abs(a.size - b.size) <= 0.12 * max(a.size, b.size) and a.bold == b.bold


def _levels(lines: Sequence[Line], body: float) -> dict[float, int]:
    """Text size -> level of heading."""
    sizes = sorted({round(x.size) for x in lines if x.size >= 1.17 * body}, reverse=True)
    return {s: min(3, n + 1) for n, s in enumerate(sizes)}


def _add(out: list[Piece], lines: list[Line], levels: dict[float, int], top: bool) -> None:
    runs = _wrapped(lines)
    text = "".join(r.text for r in runs)
    if not text.strip():
        return
    level = levels.get(round(lines[0].size), 0)
    if level and len(lines) <= 3 and len(text) <= 200:
        out.append(Piece("heading", runs, level))
        return
    if BULLET.match(text):
        out.append(Piece("item", runs))
        return
    if out and out[-1].kind == "paragraph" and top and _carries_on(out[-1].text, text):
        out[-1].runs = _wrapped([Line((0, 0, 0, 0), out[-1].runs), Line((0, 0, 0, 0), runs)])
        return
    out.append(Piece("paragraph", runs))


def _carries_on(before: str, text: str) -> bool:
    """A sentence that runs over to the next page."""
    return not _ENDED.search(before) and len(before) > 60 and text.lstrip()[:1].islower()


def _wrapped(lines: Sequence[Line]) -> list[Run]:
    """The lines of a paragraph as one."""
    runs: list[Run] = []
    for line in lines:
        new = list(line.runs)
        if runs:
            before, after = "".join(r.text for r in runs), line.text.lstrip()
            if _HYPHEN.search(before) and after[:1].islower() and not _AND.match(after):
                runs[-1] = runs[-1]._replace(text=runs[-1].text[:-1])
            elif not before.endswith((" ", "-", "‐")) or _AND.match(after):
                runs.append(runs[-1]._replace(text=" ", raised=False, link=""))
        runs += new
    return [r for r in runs if r.text]


# ------------------------------------------------------------------ headings
_NUMBERED = re.compile(r"^(\d{1,2}(?:\.\d{1,2})*)\.?\s+[^\W\d]")
_LEADER = re.compile(r"(\.\s?){3,}\s*\d+\s*$")  # a line of a table of contents
MAX_HEADINGS = 400


def headings(pages: Sequence[Sequence[Line]], heights: Sequence[float]) -> list[dict]:
    """What looks like a heading: larger than the text, or short, bold and numbered."""
    lines = [x for p in pages for x in p]
    body = body_size(lines)
    gone = {id(x) for x in repeated(pages, heights)}
    found: list[tuple[Line, float, str]] = []
    for page in pages:
        last: Line | None = None
        for line in page:
            text = " ".join(line.text.split())
            if id(line) in gone or not 2 <= len(text) <= 120 or _LEADER.search(text):
                last = None
                continue
            numbered = _NUMBERED.match(text)
            large = line.size >= 1.17 * body
            if not any(c.isalpha() for c in text) or not (large or (numbered and line.bold)):
                last = None
                continue
            near = last is not None and 0 < line.rect[1] - last.rect[1] < 1.6 * line.height
            if near and large and not numbered and abs(last.size - line.size) < 0.6:
                first, size, before = found[-1]  # a heading of two lines
                found[-1] = (first, size, f"{before} {text}")
            else:
                found.append((line, line.size if large else body, text))
            last = line
    sizes = sorted({round(size) for _, size, _ in found}, reverse=True)
    out: list[dict] = []
    for line, size, text in found[:MAX_HEADINGS]:
        numbered = _NUMBERED.match(text)
        level = numbered[1].count(".") + 1 if numbered else sizes.index(round(size)) + 1
        level = min(level, 4, out[-1]["level"] + 1 if out else 1)
        out.append({"level": level, "title": text, "page": line.page, "y": line.rect[1]})
    return out
