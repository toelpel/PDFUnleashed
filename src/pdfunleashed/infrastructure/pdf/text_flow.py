"""Edit a whole block of text: find it, break its lines anew, and prove nothing else changed.

A PDF knows no paragraphs, so the block is a hypothesis (PRD section 6). Lines whose text stays
the same are left alone; the others are taken out of the content stream and drawn again at the
same place in it, in their own fonts and colours. See ADR-0006.
"""

from __future__ import annotations

import difflib
import math
import re
import secrets
from collections import Counter
from dataclasses import dataclass, field, replace
from itertools import pairwise
from statistics import median

import pymupdf

from . import fonts, system_fonts
from .content_stream import ContentStreamError
from .errors import PdfError
from .font_codec import FontUnsupported, lacking
from .objects import BASELINE, LINE_HEIGHT, PageContent
from .resources import PageState, set_resource
from .text_edit import (
    _BLOCKED_BIDI,
    EditRefused,
    _page_features,
    _pixel_rect,
    _pixmap,
    _render_warnings,
    unicodedata,
)
from .text_model import Glyph, Slot, Style, TextModel

SHY = "­"  # a hyphen that only shows at the end of a line
GAP = 1.8  # this much space (in font sizes) separates columns
MAX_CHARS = 6000
_BULLET = re.compile(r"[•▪◦‣·–—*►■-]\s|\(?\d{1,3}[.)]\s|\(?[a-zA-Z][.)]\s")
# "Vor- und Nachteile": here the hyphen belongs to the word.
_JOINERS = {"und", "oder", "bzw", "sowie", "and", "or", "et", "ou", "e", "o", "ed", "od"}
TOLERANCE = 8  # colour steps; glyphs that stay may shift by less than a thousandth of a point


class NoRoom(EditRefused):
    """The new text would cover something else."""


class NoBlock(EditRefused):
    """There is no editable block at this place."""


@dataclass(frozen=True, slots=True)
class Key:
    """The look of a character, and how far it is raised from its line."""

    style: Style
    raised: float = 0.0
    substitute: str = ""  # code of a bundled font, or file of an installed one


@dataclass(slots=True, eq=False)
class Char:
    text: str
    key: Key
    u: float
    end: float
    slot: Slot | None = None  # None: a gap that is no character


@dataclass(slots=True, eq=False)
class Line:
    slots: list[Slot]
    v: float
    size: float
    chars: list[Char] = field(default_factory=list)

    @property
    def left(self) -> float:
        return self.chars[0].u

    @property
    def right(self) -> float:
        return self.chars[-1].end

    @property
    def text(self) -> str:
        return "".join(c.text for c in self.chars)


@dataclass(slots=True)
class Block:
    lines: list[Line]
    joints: list[str]  # what stands between the lines: space, SHY, nothing, or a line break
    align: str
    left: float
    right: float
    lead: float
    size: float

    def paragraphs(self) -> list[list[int]]:
        out = [[0]]
        for i, joint in enumerate(self.joints):
            if joint == "\n":
                out.append([])
            out[-1].append(i + 1)
        return out

    def flat(self, i: int) -> list[tuple[str, Key]]:
        """Characters of a line as they are edited, with what joins it to the next one."""
        out = [(c, char.key) for char in self.lines[i].chars for c in char.text]
        joint = self.joints[i] if i < len(self.joints) else "\n"
        if joint == SHY:
            out.pop()
        if joint in (" ", SHY):
            out.append((joint, out[-1][1]))
        return out

    def runs(self) -> list[tuple[str, Key]]:
        out: list[tuple[str, Key]] = []
        for n, part in enumerate(self.paragraphs()):
            if n:
                out.append(("\n", out[-1][1]))
            for i in part:
                out += self.flat(i)
        return out


# ------------------------------------------------------------------ finding a block
class Layout:
    """The lines of a page that run in one direction."""

    def __init__(self, model: TextModel, x: float, y: float):
        self.model = model
        visible = [s for s in model.slots if s.style.mode != 3 and s.style.points > 0.5]
        near = min(visible, key=lambda s: _distance(s, x, y), default=None)
        if near is None or _distance(near, x, y) > 3 * near.style.points:
            raise NoBlock(
                "Dieser Text liegt in einer Struktur, die sich nicht als Absatz bearbeiten lässt."
            )
        self.ux, self.uy = _direction(near.style)
        a, b, c, d = near.style.linear
        if a * d - b * c > 0:
            raise EditRefused("Gespiegelter Text wird nicht unterstützt.")
        self.slots = [s for s in visible if _direction(s.style) == (self.ux, self.uy)]
        self._rules = self._find_rules()
        self.lines = self._lines()
        self.near = near

    def to_frame(self, x: float, y: float) -> tuple[float, float]:
        return x * self.ux + y * self.uy, y * self.ux - x * self.uy

    def to_page(self, u: float, v: float) -> tuple[float, float]:
        return u * self.ux - v * self.uy, u * self.uy + v * self.ux

    def _lines(self) -> list[Line]:
        placed = sorted(((self.to_frame(s.x, s.y), s) for s in self.slots), key=lambda p: p[0][1])
        rows: list[list] = []
        for (u, v), s in placed:
            if rows and abs(v - rows[-1][0][1]) <= 0.12 * s.style.points:
                rows[-1].append((u, v, s))
            else:
                rows.append([(u, v, s)])
        out: list[Line] = []
        for row in rows:
            row.sort(key=lambda p: p[0])
            part: list[Slot] = []
            end = None
            for u, _, s in row:
                blank = s.char.isspace()
                if (
                    not blank
                    and end is not None
                    and (u - end > GAP * s.style.points or self._parted(end, u, row[0][1]))
                ):
                    out.append(_line(part, row[0][1]))
                    part = []
                part.append(s)
                if not blank:
                    end = u + s.width
            out.append(_line(part, row[0][1]))
        out = [ln for ln in out if any(not s.char.isspace() for s in ln.slots)]
        # Raised or lowered characters (footnote marks, m²) belong to their line.
        for small in sorted(out, key=lambda ln: ln.size):
            u0 = min(self.to_frame(s.x, s.y)[0] for s in small.slots)
            for line in out:
                us = [self.to_frame(s.x, s.y)[0] + s.width for s in line.slots]
                if (
                    line is not small
                    and small.size < 0.9 * line.size
                    and abs(small.v - line.v) < 0.6 * line.size
                    and min(us) - line.size < u0 < max(us) + 0.5 * line.size
                ):
                    line.slots += small.slots
                    out.remove(small)
                    break
        for line in out:
            self._fill(line)
        return sorted((ln for ln in out if ln.chars), key=lambda ln: (ln.v, ln.left))

    def _fill(self, line: Line) -> None:
        line.slots.sort(key=lambda s: self.to_frame(s.x, s.y)[0])
        last: Char | None = None
        for s in line.slots:
            u, v = self.to_frame(s.x, s.y)
            off = v - line.v
            key = Key(s.style, round(off, 2) if abs(off) > 0.12 * s.style.points else 0.0)
            words = last and not last.text.isspace() and not s.char.isspace()
            if words and u - last.end > 0.18 * last.key.style.points:
                last = Char(" ", last.key, last.end, u)
                line.chars.append(last)
            last = Char(unicodedata.normalize("NFKC", s.char) if "ﬀ" <= s.char <= "ﬆ" else s.char,
                        key, u, u + s.width, s)  # fmt: skip
            line.chars.append(last)
        while line.chars and line.chars[0].text.isspace():
            line.chars.pop(0)
        while line.chars and line.chars[-1].text.isspace():
            line.chars.pop()

    def _find_rules(self) -> list[pymupdf.Rect]:
        """Thin lines, such as those of a table."""
        if (self.ux, self.uy) != (1, 0):
            return []
        out = []
        for d in self.model.page.get_cdrawings():
            if not d.get("rect"):
                continue
            x0, y0, x1, y1 = d["rect"]
            if min(x1 - x0, y1 - y0) < 2:
                out.append((x0, y0, x1, y1))
            elif "s" in d["type"] and all(i[0] == "re" for i in d["items"]):
                out += [(x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0, x0, y1), (x1, y0, x1, y1)]
        return [pymupdf.Rect(r) for r in out if max(r[2] - r[0], r[3] - r[1]) > 2]

    def _parted(self, u0: float, u1: float, v: float) -> bool:
        """Whether a vertical line stands between two characters."""
        return u1 - u0 > 1 and any(
            r.height > 4 and u0 - 1 < r.x0 and r.x1 < u1 + 1 and r.y0 < v - 1 and r.y1 > v - 4
            for r in self._rules
        )

    def block(self) -> Block:
        start = next(ln for ln in self.lines if self.near in ln.slots)
        lines = [start]
        lead: float | None = None
        for down in (True, False):
            while True:
                last = lines[-1] if down else lines[0]
                found = self._next(lines, last, down, lead)
                if found is None:
                    break
                step = abs(found.v - last.v)
                if lead is None:
                    # A neighbour whose other neighbour is closer belongs to that one.
                    other = self._next([found], found, down, None)
                    if other and abs(other.v - found.v) < step - 0.15 * start.size:
                        break
                lead = lead or step
                lines.insert(len(lines) if down else 0, found)
        size = start.size
        left, right = min(ln.left for ln in lines), max(ln.right for ln in lines)
        align = _alignment(lines, size)
        return Block(lines, _joints(lines, align, left, right, size), align, left, right,
                     lead or 1.2 * size, size)  # fmt: skip

    def _next(self, block: list[Line], last: Line, down: bool, lead: float | None) -> Line | None:
        left, right = min(ln.left for ln in block), max(ln.right for ln in block)
        size, sign = last.size, 1 if down else -1
        near = [
            ln for ln in self.lines
            if 0.3 * size < sign * (ln.v - last.v) <= 2.6 * size
            and ln.left < right and ln.right > left
        ]  # fmt: skip
        if not near:
            return None
        v = min((ln.v for ln in near), key=lambda v: sign * (v - last.v))
        row = [ln for ln in near if abs(ln.v - v) < 0.3 * size]
        found, step = row[0], abs(v - last.v)
        if len(row) > 1 or not 0.8 * size <= step <= 1.9 * size:
            return None
        if lead and abs(step - lead) > 0.15 * size:
            return None
        if not 0.88 <= found.size / size <= 1.14 or _look(found) != _look(last):
            return None
        centre = abs(found.left + found.right - last.left - last.right) < size
        if not (
            abs(found.left - left) <= 3 * size or centre or abs(found.right - last.right) < size / 2
        ):
            return None
        top, bottom = sorted((v, last.v))
        for r in self._rules:
            if top < r.y0 and r.y1 < bottom and r.x0 < right and r.x1 > left:
                return None
        return found


def _line(slots: list[Slot], v: float) -> Line:
    shown = [s.style.points for s in slots if not s.char.isspace()] or [1.0]
    return Line(slots, v, Counter(round(p, 1) for p in shown).most_common(1)[0][0])


def _distance(s: Slot, x: float, y: float) -> float:
    ux, uy = _direction(s.style)
    u, v = (x - s.x) * ux + (y - s.y) * uy, (y - s.y) * ux - (x - s.x) * uy
    return math.hypot(max(-u, 0, u - s.width), max(-0.8 * s.style.points - v, 0, v))


def _direction(style: Style) -> tuple[float, float]:
    a, b = style.linear[:2]
    n = math.hypot(a, b) or 1.0
    return round(a / n, 3) + 0.0, round(b / n, 3) + 0.0


def _look(line: Line) -> tuple[str, bytes]:
    looks = Counter((c.key.style.font, c.key.style.fill) for c in line.chars if c.slot)
    return looks.most_common(1)[0][0]


def _alignment(lines: list[Line], size: float) -> str:
    if len(lines) < 2:
        return "left"

    def spread(values) -> float:
        values = list(values)
        return max(values) - min(values)

    left = spread(ln.left for ln in lines) < 0.3 * size
    if not left and spread(ln.left + ln.right for ln in lines) < 0.6 * size:
        return "center"
    if not left and spread(ln.right for ln in lines) < 0.1 * size and len(lines) > 2:
        return "right"
    full = max(ln.right for ln in lines)
    even = [ln for ln in lines if abs(ln.right - full) < 0.08 * size]
    gaps = [g for ln in even if (g := _word_gap(ln))]
    stretched = len(gaps) > 1 and max(gaps) - min(gaps) > 0.01 * size
    return "justify" if stretched and len(even) >= max(2, len(lines) - 2) else "left"


def _word_gap(line: Line) -> float | None:
    """The usual distance between two words."""
    found = [
        c.u - a.end for a, gap, c in zip(line.chars, line.chars[1:], line.chars[2:], strict=False)
        if gap.text.isspace() and not a.text.isspace() and not c.text.isspace()
    ]  # fmt: skip
    return median(found) if found else None


def _joints(lines: list[Line], align: str, left: float, right: float, size: float) -> list[str]:
    """A line ended because its paragraph ended, if the next word would still have fitted."""
    full = []
    for a, b in pairwise(lines):
        word = 0.0
        for c in b.chars:
            if c.text.isspace():
                break
            word = c.end - b.left
        need = 0.2 * size + word
        free = right - left - (a.right - a.left) if align == "center" else right - a.right
        if align == "right":
            free = a.left - left
        full.append(need > free)
    # The longest line always looks full; only others prove that there is a margin at all.
    long = [ln.right - ln.left > 0.7 * (right - left) for ln in lines]
    proven = any(
        f and wide and ln.right < right - 0.5
        for f, wide, ln in zip(full, long, lines, strict=False)
    )
    out = []
    for is_full, wide, a, b in zip(full, long, lines, lines[1:], strict=False):
        head, tail = b.text, a.text
        goes_on = head[0].islower() or len(tail) >= 35 or (proven and wide)
        if not is_full or not goes_on or _BULLET.match(head):
            out.append("\n")
        elif len(tail) > 1 and tail[-1] in "-‐" and tail[-2].isalpha() and head[0].isalpha():
            word = re.match(r"\w+", head)[0]
            if head[0].islower():
                out.append(" " if word in _JOINERS else SHY)
            else:
                out.append("")
        else:
            out.append(" ")
    return out


# ------------------------------------------------------------------ setting lines
class Setter:
    """Widths and codes of characters, learned from the block where possible."""

    def __init__(self, model: TextModel, block: Block, stand_in: bool):
        self.model, self.stand_in = model, stand_in
        self.files: dict[str, str] = {}  # installed fonts and their names on the page
        self._codes: dict[tuple[str, Key], tuple[bytes, float] | None] = {}
        pairs: dict[tuple, list[float]] = {}
        tracks: dict[Key, list[float]] = {}
        spaces: dict[Key, list[float]] = {}
        for line in block.lines:
            for a, b in zip(line.chars, line.chars[1:], strict=False):
                if a.text.isspace() or b.text.isspace():
                    continue
                if a.key == b.key:
                    pairs.setdefault((a.text, b.text, a.key), []).append(b.u - a.end)
                    tracks.setdefault(a.key, []).append(b.u - a.end)
            for a, gap, b in zip(line.chars, line.chars[1:], line.chars[2:], strict=False):
                if gap.text.isspace() and not a.text.isspace() and not b.text.isspace():
                    spaces.setdefault(gap.key, []).append(b.u - a.end)
        self._pairs = {k: median(v) for k, v in pairs.items()}
        self._tracks = {k: median(v) for k, v in tracks.items()}
        self._spaces = spaces
        self._stretched = block.align == "justify"

    def stand_ins(self, chars: list[tuple[str, Key]]) -> list[tuple[str, Key]]:
        """Show words the original font cannot write in a bundled font, if that is allowed."""
        missing = sorted({c for c, k in chars if c not in (SHY, "\n", " ") and not self._has(c, k)})
        if not missing:
            return chars
        if not self.stand_in:
            key = next(k for c, k in chars if c == missing[0] and not self._has(c, k))
            codec = self.model.codec(key.style.font)
            raise FontUnsupported(lacking(codec.base_font if codec else "", missing))
        out, word = [], []
        for item in [*chars, ("\n", chars[-1][1])]:
            if not item[0].isspace():
                word.append(item)
                continue
            if any(c != SHY and not self._has(c, k) for c, k in word):
                word = [(c, self._stand_in(k)) for c, k in word]
                bad = [c for c, k in word if c != SHY and not self._has(c, k)]
                if bad:
                    raise EditRefused("Auch die Ersatzschrift hat kein Zeichen " + " ".join(bad))
            out += [*word, item]
            word = []
        return out[:-1]

    def _stand_in(self, key: Key) -> Key:
        """The same typeface if Windows has it, otherwise the most similar bundled one."""
        codec = self.model.codec(key.style.font)
        base = codec.base_font if codec else ""
        if file := system_fonts.find(base):
            name = self.files.setdefault(file, f"PSW{secrets.token_hex(4)}")
            return replace(key, style=replace(key.style, font=name), substitute=file)
        code = fonts.similar(base, 0)
        name = fonts.use_font(self.model.doc, self.model.page, code)
        return replace(key, style=replace(key.style, font=name, scale=1.0), substitute=code)

    def embed(self, rows: list[Row]) -> None:
        """Put the installed fonts in use into the document, with just the characters needed."""
        for file, name in self.files.items():
            chars = {c for r in rows for c, k in r.chars if k.substitute == file}
            xref = system_fonts.embed(self.model.doc, file, chars)
            set_resource(self.model.doc, self.model.page.xref, "Font", name, f"{xref} 0 R")

    def _has(self, char: str, key: Key) -> bool:
        return self.code(char, key) is not None

    def code(self, char: str, key: Key) -> tuple[bytes, float] | None:
        """Bytes and width (share of the font size), or None if the font lacks it."""
        if (char, key) not in self._codes:
            self._codes[char, key] = self._look_up(char, key)
        return self._codes[char, key]

    def _look_up(self, char: str, key: Key) -> tuple[bytes, float] | None:
        if key.substitute:
            file = key.substitute in self.files
            font = system_fonts.load(key.substitute) if file else fonts.font(key.substitute)
            gid = font.has_glyph(ord(char))
            return (gid.to_bytes(2), font.glyph_advance(ord(char))) if gid else None
        codec = self.model.codec(key.style.font)
        for option in (char, {" ": " ", "‑": "-"}.get(char, char)):
            try:
                data = codec.encode(option)
            except FontUnsupported:
                continue
            width = codec.width(data)
            # Subsets list the characters they lack with a width of zero.
            if width:
                return data, width
        return None

    def space(self, key: Key) -> float:
        seen = self._spaces.get(key) or [g for gaps in self._spaces.values() for g in gaps]
        own = self.code(" ", key)
        natural = own[1] * _unit(key) if own else 0.0
        if seen and not (self._stretched and natural):
            return min(seen) if self._stretched else median(seen)
        return natural or 0.27 * key.style.points

    def natural(self, char: str, key: Key) -> float:
        if char == SHY:
            return 0.0
        if char == " ":
            return self.space(key)
        found = self.code(char, key)
        return found[1] * _unit(key) if found else 0.0

    def widths(self, chars: list[tuple[str, Key]]) -> list[float]:
        """How far each character moves on."""
        shown = [c for c in chars if c[0] != SHY]
        out = []
        at = 0
        for char, key in chars:
            if char == SHY:
                out.append(0.0)
                continue
            at += 1
            width = self.natural(char, key)
            if char != " " and at < len(shown) and shown[at][1] == key and shown[at][0] != " ":
                width += self._pairs.get((char, shown[at][0], key), self._tracks.get(key, 0.0))
            out.append(width)
        return out


def _unit(key: Key) -> float:
    """Page points along the line for a width of one font size."""
    return key.style.size * key.style.scale * key.style.stretch


@dataclass(slots=True)
class Row:
    """A line of the result: one that stays (``old``) or one to be drawn."""

    v: float = 0.0
    old: int | None = None
    chars: list[tuple[str, Key]] = field(default_factory=list)
    left: float = 0.0
    last: bool = True  # of its paragraph


def _break(chars, widths, at: int, room: float) -> tuple[list, int]:
    """The characters of one line from position ``at``, and where the next line starts."""
    x, end, i = 0.0, None, at
    while i < len(chars):
        char, key = chars[i]
        if char != " " and x + widths[i] > room + 0.3 and i > at:
            break
        x += widths[i]
        i += 1
        if char == " ":
            end = (i - 1, i)
        elif char == SHY:
            hyphen = 0.35 * key.style.points
            if x + hyphen <= room + 0.3:
                end = (i, i)
        elif char in "-–" and i < len(chars) and chars[i][0].isalpha() and i - at > 1:
            end = (i, i)
    else:
        end = (i, i)
    stop, follow = end or (i, i)
    row = [c for c in chars[at:stop] if c[0] != SHY]
    if stop < len(chars) and chars[stop - 1][0] == SHY:
        row.append(("-", chars[stop - 1][1]))
    while row and row[-1][0] == " ":
        row.pop()
    while follow < len(chars) and chars[follow][0] == " ":
        follow += 1
    return row, follow


def _set(block: Block, setter: Setter, new: list[tuple[str, Key]], left: float, right: float):
    """The rows of the changed block."""
    wanted: list[list] = [[]]
    for c in new:
        if c[0] == "\n":
            wanted.append([])
        else:
            wanted[-1].append(c)
    old = block.paragraphs()
    texts = [[c for i in part for c in block.flat(i)] for part in old]
    pairs: list[tuple[int | None, int, list]] = []  # (same paragraph, its model, new text)
    matcher = difflib.SequenceMatcher(
        None, [_hashed(t) for t in texts], [_hashed(t) for t in wanted], autojunk=False
    )
    for tag, i0, i1, j0, j1 in matcher.get_opcodes():
        for k, j in enumerate(range(j0, j1)):
            same = i0 + k if i0 + k < i1 else None
            pattern = same if same is not None else max(0, i1 - 1)
            if tag == "delete":
                continue
            pairs.append((same, pattern, wanted[j]))
    hang = [
        block.lines[p[1]].left - block.lines[p[0]].left for p in old if len(p) > 1
    ] or [0.0]  # fmt: skip
    rows: list[Row] = []
    for same, pattern, text in pairs:
        part = old[pattern]
        first = block.lines[part[0]].left
        rest = block.lines[part[1]].left if len(part) > 1 else first + hang[0]
        rows += _paragraph(block, setter, part if same is not None else [], text,
                           first, rest, left, right)  # fmt: skip
    # Distances between neighbours that stay neighbours are kept.
    v, before = block.lines[0].v, None
    for n, row in enumerate(rows):
        if n:
            step = block.lead
            if row.old is not None and before is not None and row.old == before + 1:
                step = block.lines[row.old].v - block.lines[before].v
            v += step
        row.v = v
        before = row.old
    return rows


def _hashed(text: list[tuple[str, Key]]) -> tuple:
    return tuple((c, k) for c, k in text)


def _paragraph(block, setter, part, text, first, rest, left, right) -> list[Row]:
    lines = [block.flat(i) for i in part]
    if text == [c for ln in lines for c in ln]:
        return [Row(old=i) for i in part]
    text = list(text)
    while text and text[-1][0] in (" ", SHY):
        text.pop()
    if not text:
        return [Row(chars=[], left=first)]
    text = setter.stand_ins(text)
    rows: list[Row] = []
    at = 0
    # Lines before the change stay as they are.
    for n, line in enumerate(lines):
        after = lines[n + 1] if n + 1 < len(lines) else []
        end = at + len(line)
        if text[at:end] != line or _word(text, end) != _word(after, 0):
            break
        if not after and end < len(text):  # what is added may still fit on this line
            break
        rows.append(Row(old=part[n]))
        at = end
    widths = setter.widths(text)
    suffix = [[c for ln in lines[n:] for c in ln] for n in range(len(lines))]
    while at < len(text):
        # So do lines after it, as soon as the rest is the same again.
        same = next((n for n in range(len(rows), len(lines)) if suffix[n] == text[at:]), None)
        if same is None and rows:
            same = next((n for n in range(len(lines)) if suffix[n] == text[at:]), None)
        if same is not None and rows:
            rows += [Row(old=i) for i in part[same:]]
            break
        start = first if not rows else rest
        room = right - (left if block.align in ("center", "right") else start)
        row, at = _break(text, widths, at, room)
        rows.append(Row(chars=row, left=start, last=at >= len(text)))
    return rows


def _word(text: list, at: int) -> list:
    end = at
    while end < len(text) and text[end][0] not in (" ", SHY):
        end += 1
    return text[at:end]


def _place(layout: Layout, block: Block, setter: Setter, row: Row, left, right, n: int):
    """Glyphs of a new row."""
    chars = row.chars
    if not chars:
        return []
    widths = setter.widths(chars)
    total = sum(widths)
    u = row.left
    gaps = sum(c == " " for c, _ in chars)
    if block.align == "center":
        u = (left + right - total) / 2
    elif block.align == "right":
        u = right - total
    elif block.align == "justify" and not row.last and gaps:
        more = (right - u - total) / gaps
        if 0 < more < 1.3 * block.size or -0.1 * block.size < more < 0:
            widths = [w + more * (c == " ") for w, (c, _) in zip(widths, chars, strict=True)]
    out = []
    for (char, key), width in zip(chars, widths, strict=True):
        found = setter.code(char, key)
        if found:
            x, y = layout.to_page(u, row.v + key.raised)
            out.append(Glyph(char, found[0], key.style, x, y, found[1], n))
        u += width
    return out


def _moved(layout: Layout, line: Line, by: float, n: int) -> list[Glyph]:
    dx, dy = layout.to_page(0, by)
    return [
        Glyph(s.char, s.code, s.style, s.x + dx, s.y + dy,
              s.width / (s.style.size * s.style.scale * s.style.stretch), n)
        for s in line.slots
    ]  # fmt: skip


# ------------------------------------------------------------------ changing
def open_block(doc: pymupdf.Document, pno: int, x: float, y: float) -> tuple[Layout, Block]:
    try:
        layout = Layout(TextModel(doc, pno), x, y)
    except ContentStreamError as exc:
        raise EditRefused("Der Seiteninhalt lässt sich nicht sicher lesen.") from exc
    block = layout.block()
    _verify(layout, block.lines)
    return layout, block


def _verify(layout: Layout, lines: list[Line]) -> None:
    """Refuse text that is not certain to be what is seen."""
    slots = [s for ln in lines for s in ln.slots]
    if len(slots) > MAX_CHARS:
        raise EditRefused("Dieser Textblock ist zu gross.")
    real = _Trace(layout.model.page)
    if any(not real.has(s.x, s.y, s.style.points) for s in slots):
        raise EditRefused("Dieser Text lässt sich nicht sicher zuordnen.")
    places = Counter((round(s.x, 1), round(s.y, 1)) for s in slots if not s.char.isspace())
    if any(n > 1 for n in places.values()) or any(_piled(ln) for ln in lines):
        raise EditRefused("Hier liegen mehrere Texte übereinander.")
    if any("�" in s.char or not s.char for s in slots):
        raise EditRefused("Dieser Text verwendet eine Schrift ohne eindeutige Zeichen.")
    if any(unicodedata.bidirectional(c) in _BLOCKED_BIDI for s in slots for c in s.char):
        raise EditRefused("Rechts-nach-links-Text wird nicht unterstützt.")


def _piled(line: Line) -> bool:
    """Whether letters lie on top of each other, so that nobody knows how to read them."""
    ink = [c for c in line.chars if c.slot and not c.text.isspace()]
    return any(
        b.u < a.u + 0.3 * (a.end - a.u)
        for a, b in pairwise(sorted(ink, key=lambda c: c.u))
        if not unicodedata.combining(b.text[0])
    )


def describe(doc: pymupdf.Document, pno: int, x: float, y: float) -> dict:
    """The block at a point, for an editor."""
    layout, block = open_block(doc, pno, x, y)
    runs = block.runs()
    keys = list(dict.fromkeys(k for _, k in runs))
    out: list[list] = []
    for c, k in runs:
        n = keys.index(k)
        if out and out[-1][0] == n:
            out[-1][1] += c
        else:
            out.append([n, c])
    real = _Trace(layout.model.page)
    colours = {}
    for ln in block.lines:
        for c in ln.chars:
            if c.slot and c.key not in colours and (hit := real.has(c.slot.x, c.slot.y, 0)):
                colours[c.key] = hit[4]
    styles = []
    for k in keys:
        codec = layout.model.codec(k.style.font)
        name = codec.base_font if codec else ""
        code = fonts.similar(name, 0)
        family, bold, italic = fonts.describe(code)
        styles.append({
            "name": name.split("+")[-1], "family": family, "bold": bold, "italic": italic,
            "size": round(k.style.points, 1), "color": colours.get(k, "#000000"),
            "raised": k.raised != 0,
        })  # fmt: skip
    return {
        "runs": out, "styles": styles, "rect": _extent(layout, block.lines), "align": block.align,
        "lines": len(block.lines), "text": "".join(c for c, _ in runs), "at": [x, y],
    }  # fmt: skip


def _extent(layout: Layout, lines: list[Line]) -> list[float]:
    r = pymupdf.Rect()
    for line in lines:
        r |= _area(layout, line.left, line.right, line.v, line.size)
    return [round(v, 2) for v in r]


def _area(layout, u0, u1, v, size) -> pymupdf.Rect:
    """Page rectangle of a line, with room for accents and descenders."""
    ax, ay = layout.to_page(u0, v - size)
    bx, by = layout.to_page(u1, v + 0.35 * size)
    return pymupdf.Rect(min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))


def edit_block(
    doc: pymupdf.Document, pno: int, x: float, y: float, text: str, runs: list[list],
    *, push: bool = False, substitute: bool = False,
) -> dict:  # fmt: skip
    """Give a block new text. ``runs`` are ``[style number, text]`` as from :func:`describe`."""
    layout, block = open_block(doc, pno, x, y)
    old = block.runs()
    if "".join(c for c, _ in old) != text:
        raise PdfError("stale", "Der Absatz hat sich inzwischen geändert. Bitte neu öffnen.")
    keys = list(dict.fromkeys(k for _, k in old))
    new = [
        (c, keys[min(max(0, n), len(keys) - 1)])
        for n, part in runs
        for c in part.replace("\r", "").replace("\t", " ").replace(" ", "\n")
    ]
    return change_block(doc, pno, layout, block, new, push=push, substitute=substitute)


def replace_in_block(
    doc: pymupdf.Document, pno: int, spots: list[tuple[float, float, str]], replacement: str,
    *, push: bool = False, substitute: bool = False,
) -> tuple[dict, int]:  # fmt: skip
    """Replace texts, each starting at its point, and let the block break anew.

    The first one tells which block. Those that are not in it are left alone; the second value
    says how many were replaced, always the first ones of the list.
    """
    layout, block = open_block(doc, pno, *spots[0][:2])
    runs = block.runs()
    found: list[tuple[int, int]] = []
    for x, y, needle in spots:
        place = _find(layout, block, runs, x, y, needle)
        if place is None or any(a < place[1] and place[0] < b for a, b in found):
            break
        found.append(place)
    if not found:
        raise EditRefused("Der Text wurde an dieser Stelle nicht gefunden.")
    new = list(runs)
    for start, end in sorted(found, reverse=True):
        key = runs[start][1]
        new[start:end] = [(c, key) for c in replacement]
    made = change_block(doc, pno, layout, block, new, push=push, substitute=substitute)
    return made, len(found)


def _find(layout: Layout, block: Block, runs, x: float, y: float, needle: str):
    """Where in ``runs`` the text at a point starts and ends."""
    # Characters as they lie on the page, to find where the needle starts.
    spots: list[tuple[int, Char, Line]] = []
    at = 0
    for i, line in enumerate(block.lines):
        for char in line.chars:
            if char.slot:
                spots.append((at, char, line))
            at += len(char.text)
        at = sum(len(block.flat(n)) for n in range(i + 1))
        at += sum(j == "\n" for j in block.joints[: i + 1])
    u, v = layout.to_frame(x, y)
    start, char, line = min(spots, key=lambda p: abs(p[1].u - u) + 3 * abs(p[2].v - v))
    if abs(char.u - u) > block.size or abs(line.v - v) > block.size:
        return None
    wanted = "".join(needle.split()).replace(SHY, "")
    got, end = "", start
    while end < len(runs) and len(got) < len(wanted):
        c = runs[end][0]
        if not c.isspace() and c != SHY:
            got += c
        end += 1
    return (start, end) if got == wanted else None


def change_block(
    doc, pno, layout: Layout, block: Block, new, *, push: bool, substitute: bool
) -> dict:
    if any(unicodedata.bidirectional(c) in _BLOCKED_BIDI for c, _ in new):
        raise EditRefused("Rechts-nach-links-Text wird nicht unterstützt.")
    if len(new) > MAX_CHARS:
        raise EditRefused("Dieser Text ist zu lang.")
    if new == block.runs():
        raise EditRefused("Der Text ist unverändert.")
    setter = Setter(layout.model, block, substitute)
    margins = [(block.left, block.right)]
    if all(j == "\n" for j in block.joints):
        # Nothing shows where the margin is: the line may grow into free space first.
        margins.insert(0, _free_width(layout, block))
    saved = PageState(doc, pno)
    reason: Exception | None = None
    for left, right in margins:
        try:
            return _apply(doc, pno, layout, block, setter, new, left, right, push)
        except NoRoom as exc:
            reason = exc
            saved.restore()
    raise reason


def _free_width(layout: Layout, block: Block) -> tuple[float, float]:
    left = min(ln.left for ln in layout.lines)
    right = max(ln.right for ln in layout.lines)
    top, bottom = block.lines[0].v - block.lead, block.lines[-1].v + block.lead
    for ln in layout.lines:
        if top < ln.v < bottom + block.size and ln not in block.lines:
            if ln.left > block.right:
                right = min(right, ln.left - block.size)
            elif ln.right < block.left:
                left = max(left, ln.right + block.size)
    for rule in layout._rules:
        if rule.height > 4 and rule.y0 < block.lines[-1].v and rule.y1 > block.lines[0].v:
            if rule.x0 > block.right:
                right = min(right, rule.x0 - 0.1 * block.size)
            elif rule.x1 < block.left:
                left = max(left, rule.x1 + 0.1 * block.size)
    left, right = min(left, block.left), max(right, block.right)
    beside = [ln for ln in layout.lines if ln.left > block.right]
    if layout.ux == 1 and right <= block.right and not beside:
        # Nothing on the page reaches further: the margin is probably as wide as on the left.
        edge = max(24, min(ln.left for ln in layout.lines))
        right = max(right, layout.model.page.cropbox.width - edge)
    if block.align == "center":
        middle = (block.left + block.right) / 2
        half = min(middle - left, right - middle)
        return middle - half, middle + half
    if block.align == "right":
        return left, block.right
    return block.left, right


def _apply(doc, pno, layout, block, setter, new, left, right, push) -> dict:
    model = layout.model
    rows = _set(block, setter, new, left, right)
    stays = {r.old for r in rows if r.old is not None and abs(r.v - block.lines[r.old].v) < 0.01}
    gone = [ln for i, ln in enumerate(block.lines) if i not in stays]
    if not gone:
        # Something is only added: it needs an anchor in the stream.
        anchor = next(n for n, r in enumerate(rows) if r.old is None)
        near = max(stays, key=lambda i: -abs(block.lines[i].v - rows[anchor].v))
        stays.discard(near)
        gone = [block.lines[near]]
    drawn: list[Glyph] = []
    for n, row in enumerate(rows):
        if row.old is None:
            drawn += _place(layout, block, setter, row, left, right, n)
        elif row.old not in stays:
            line = block.lines[row.old]
            drawn += _moved(layout, line, row.v - line.v, n)
    grown = rows[-1].v - block.lines[-1].v
    pushed = _below(layout, block, grown) if push and grown > 0.01 else []
    if grown > 0.01:
        _check_below(layout, block, left, right, grown, pushed)
    groups: dict[int, list[Glyph]] = {}
    if drawn:
        groups[min(s.op for ln in gone for s in ln.slots)] = drawn
    for n, line in enumerate(pushed):
        at = min(s.op for s in line.slots)
        groups.setdefault(at, []).extend(_moved(layout, line, grown, len(rows) + n))
    gone += pushed
    for at, glyphs in groups.items():
        if any(g.style.gs != model.places[at].state.gs for g in glyphs):
            raise EditRefused("Dieser Absatz mischt verschiedene Transparenzen.")
    setter.embed(rows)
    ids = {id(s) for ln in gone for s in ln.slots}
    before = _View(doc, pno, gone, layout)
    known = _render_warnings(doc, pno)
    content = PageContent.load(doc, pno)
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")

    def show(stream: bytes) -> None:
        doc.update_stream(xref, stream)
        content.base = [xref]
        content.store()

    show(model.rewrite(ids, {}))
    empty = _pixmap(doc[pno])
    show(model.rewrite(ids, {at: model.emit(at, glyphs) for at, glyphs in groups.items()}))
    if _render_warnings(doc, pno) - known:
        raise EditRefused("Der geänderte Seiteninhalt wäre fehlerhaft.")
    every = [g for glyphs in groups.values() for g in glyphs]
    before.check(doc, pno, every, empty)
    return {
        "how": "font" if any(k.substitute for r in rows for _, k in r.chars) else "flow",
        "grown": round(grown, 1), "pushed": len(pushed),
    }  # fmt: skip


def _below(layout: Layout, block: Block, by: float) -> list[Line]:
    """The lines under the block that have to make room, up to a gap that is large enough."""
    left, right, bottom = block.left, block.right, block.lines[-1].v
    out: list[Line] = []
    for line in sorted(layout.lines, key=lambda ln: ln.v):
        if line in block.lines or line.v <= bottom - 0.3 * block.size:
            continue
        if line.left >= right or line.right <= left:
            continue
        if line.v - bottom > by + 1.6 * max(line.size, block.size):
            break
        out.append(line)
        bottom = max(bottom, line.v)
    return out


def _check_below(layout: Layout, block: Block, left, right, grown: float, pushed) -> None:
    """Text may not grow across a line, and what is not text cannot make room."""
    bottom = block.lines[-1].v
    end = max([bottom, *(ln.v for ln in pushed)]) + grown
    area = _area(layout, left, right, bottom, block.size)
    area |= _area(layout, left, right, end, block.size)
    things = list(layout._rules)
    if pushed:
        page = layout.model.page
        things += [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
        things += [pymupdf.Rect(d["rect"]) for d in page.get_cdrawings() if d.get("rect")]
    for r in things:
        low = r.y0 > area.y0 + block.size or not layout.ux
        if low and _touch(r, area) and not _covers(r, area):
            raise NoRoom(
                "Nicht genug Platz: darunter liegen Linien oder Bilder, die nicht mitwandern."
            )


def _touch(a: pymupdf.Rect, b: pymupdf.Rect) -> bool:
    """Also for lines, which have no area."""
    return a.x0 < b.x1 and a.x1 > b.x0 and a.y0 < b.y1 and a.y1 > b.y0


def _covers(a: pymupdf.Rect, b: pymupdf.Rect) -> bool:
    return a.x0 <= b.x0 and a.x1 >= b.x1 and a.y0 <= b.y0 and a.y1 >= b.y1


# ------------------------------------------------------------------ rewriting a section freely
@dataclass(slots=True)
class Section:
    """Lines that become a text object of our own, all in one style."""

    layout: Layout
    lines: list[Line]
    text: str
    obj: dict  # without its text
    rect: list[float]


def open_section(doc: pymupdf.Document, pno: int, rect: list[float]) -> Section:
    try:
        model = TextModel(doc, pno)
    except ContentStreamError as exc:
        raise EditRefused("Der Seiteninhalt lässt sich nicht sicher lesen.") from exc
    page, area = doc[pno], pymupdf.Rect(rect)
    first = next(
        (
            s for s in model.slots
            if s.style.mode != 3 and s.char.strip()
            and area.contains(pymupdf.Point(s.x, s.y - 0.3 * s.style.points))
        ), None,
    )  # fmt: skip
    if first is None:
        raise NoBlock("Hier ist kein Text, der sich bearbeiten lässt.")
    layout = Layout(model, first.x, first.y)
    if pymupdf.Point(layout.ux, layout.uy) * _turn(page) != pymupdf.Point(1, 0):
        raise EditRefused("Nur waagrechter Text lässt sich frei umschreiben.")

    def inside(ln: Line) -> bool:
        box = _area(layout, ln.left, ln.right, ln.v, ln.size)
        return area.contains((box.tl + box.br) / 2)

    lines = [ln for ln in layout.lines if inside(ln)]
    if not lines:
        raise NoBlock("Hier ist kein Text, der sich bearbeiten lässt.")
    if any(b.v - a.v < 0.5 * min(a.size, b.size) for a, b in pairwise(lines)):
        raise EditRefused(
            "Hier steht Text nebeneinander (Spalten oder eine Tabelle). "
            "Bitte nur eine Spalte aufziehen."
        )
    _verify(layout, lines)
    left, right = min(ln.left for ln in lines), max(ln.right for ln in lines)
    size = Counter(round(c.key.style.points, 1) for ln in lines for c in ln.chars if c.slot)
    size = size.most_common(1)[0][0]
    look = Counter(c.key.style.font for ln in lines for c in ln.chars if c.slot)
    codec = model.codec(look.most_common(1)[0][0])
    family, bold, italic = fonts.describe(fonts.similar(codec.base_font if codec else "", 0))
    real = _Trace(page)
    colours = Counter(
        hit[4] for ln in lines for c in ln.chars
        if c.slot and (hit := real.has(c.slot.x, c.slot.y, 0))
    )  # fmt: skip
    parts, align = [], "left"
    for block in _blocks(layout, lines):
        if len(block.lines) > 1 and block.align in ("center", "right"):
            align = block.align
        if parts:
            gap = block.lines[0].v - parts[-1][1]
            parts.append(("\n\n" if gap > 1.6 * max(block.size, size) else "\n", 0.0))
        parts.append(("".join(c for c, _ in block.runs() if c != SHY), block.lines[-1].v))
    # The other font may be a little wider: lines should not break elsewhere only for that.
    font = fonts.font(fonts.font_code(family, bold, italic))
    wide = max(font.text_length(ln.text, size) + 1 for ln in lines)
    width = max(right - left, min(wide, 1.08 * (right - left)))
    steps = [b.v - a.v for a, b in pairwise(lines) if b.v - a.v < 2 * size]
    leading = round(median(steps) / size, 3) if steps else LINE_HEIGHT
    corner = pymupdf.Point(layout.to_page(left, lines[0].v)) * page.rotation_matrix
    top = corner.y - BASELINE * size
    return Section(
        layout, lines, "".join(p for p, _ in parts),
        {
            "type": "text", "family": family, "bold": bold, "italic": italic, "size": size,
            "color": colours.most_common(1)[0][0] if colours else "#000000", "align": align,
            "leading": leading, "box": [corner.x, top, corner.x + width, top + size],
        },
        _extent(layout, lines),
    )  # fmt: skip


def _turn(page: pymupdf.Page) -> pymupdf.Matrix:
    m = page.rotation_matrix
    return pymupdf.Matrix(m.a, m.b, m.c, m.d, 0, 0)


def _blocks(layout: Layout, lines: list[Line]) -> list[Block]:
    out, rest = [], list(lines)
    while rest:
        layout.near = rest[0].slots[0]
        block = layout.block()
        mine = [ln for ln in block.lines if ln in rest]
        joints = [j for ln, j in zip(block.lines, block.joints, strict=False) if ln in mine]
        out.append(replace(block, lines=mine, joints=joints[: len(mine) - 1]))
        rest = [ln for ln in rest if ln not in mine]
    return out


def describe_section(doc: pymupdf.Document, pno: int, rect: list[float]) -> dict:
    """The text in a part of the page, for rewriting it freely."""
    found = open_section(doc, pno, rect)
    return {
        "text": found.text, "rect": found.rect, "lines": len(found.lines),
        "style": {k: found.obj[k] for k in ("family", "bold", "italic", "size", "color")},
    }  # fmt: skip


def edit_section(doc: pymupdf.Document, pno: int, rect, old: str, text: str) -> dict:
    """Take real text out of the page and write new text there, as an object of our own."""
    found = open_section(doc, pno, rect)
    if found.text != old:
        raise PdfError("stale", "Der Text hat sich inzwischen geändert. Bitte neu öffnen.")
    if text == old:
        raise EditRefused("Der Text ist unverändert.")
    layout, lines, model = found.layout, found.lines, found.layout.model
    before = _View(doc, pno, lines, layout, marks=False)
    known = _render_warnings(doc, pno)
    content = PageContent.load(doc, pno)
    content.set_base(model.rewrite({id(s) for ln in lines for s in ln.slots}, {}))
    content.store()
    if _render_warnings(doc, pno) - known:
        raise EditRefused("Der geänderte Seiteninhalt wäre fehlerhaft.")
    before.check(doc, pno, [], _pixmap(doc[pno]))
    marks = False
    try:
        before._marks(doc[pno])
    except EditRefused:
        marks = True  # they stay where they are
    if not text.strip():
        return {"made": [], "over": False, "marks": marks}
    made = content.put({**found.obj, "text": text.rstrip()})
    content.store()
    page = doc[pno]
    box = pymupdf.Rect(made["box"])
    if box.y1 > page.rect.height or box.x1 > page.rect.width:
        raise EditRefused("Der Text würde über den Seitenrand hinausragen.")
    over = any(
        ln not in lines
        and _touch(_area(layout, ln.left, ln.right, ln.v, ln.size) * page.rotation_matrix,
                   pymupdf.Rect(box.x0 + 1, box.y0, box.x1 - 1, box.y1 - 0.4 * made["size"]))
        for ln in layout.lines
    )  # fmt: skip
    return {"made": [made["id"]], "over": over, "marks": marks}


# ------------------------------------------------------------------ the gate
class _Trace:
    """What MuPDF draws, findable by position."""

    def __init__(self, page: pymupdf.Page):
        self.glyphs: list[tuple] = []
        self.grid: dict[tuple[int, int], list[int]] = {}
        for span in page.get_texttrace():
            colour = "#" + "".join(f"{round(255 * v):02x}" for v in _rgb(span["color"]))
            look = (span["font"], round(span["size"], 1), colour, span["type"], span["layer"])
            for uni, gid, (x, y), box in span["chars"]:
                self.grid.setdefault((math.floor(x), math.floor(y)), []).append(len(self.glyphs))
                self.glyphs.append((uni, gid, x, y, colour, look, box, round(span["opacity"], 2)))

    def near(self, x: float, y: float, within: float):
        cx, cy = math.floor(x), math.floor(y)
        for i in range(cx - 1, cx + 2):
            for j in range(cy - 1, cy + 2):
                for n in self.grid.get((i, j), ()):
                    g = self.glyphs[n]
                    if abs(g[2] - x) <= within and abs(g[3] - y) <= within:
                        yield n, g

    def has(self, x: float, y: float, size: float):
        return next((g for _, g in self.near(x, y, 0.1 + 0.005 * size)), None)


def _rgb(colour) -> tuple:
    if len(colour) == 1:
        return tuple(colour) * 3
    if len(colour) == 4:
        c, m, y, k = colour
        return tuple((1 - v) * (1 - k) for v in (c, m, y))
    return tuple(colour)


class _View:
    """The page before the change, and the proof that only the wanted things differ after it."""

    def __init__(self, doc, pno, gone: list[Line], layout: Layout, *, marks: bool = True):
        page = doc[pno]
        self.trace = _Trace(page)
        self.features = _page_features(page)
        self.pix = _pixmap(page)
        self.gone = [s for ln in gone for s in ln.slots]
        self.areas = [_area(layout, ln.left, ln.right, ln.v, ln.size) for ln in gone]
        self.layout = layout
        if marks:
            self._marks(page)

    def _marks(self, page: pymupdf.Page) -> None:
        """Things that lie on the text by position only would end up on the wrong words."""
        for rect in (*(ln["from"] for ln in page.get_links()), *(a.rect for a in page.annots())):
            if any(_meet(rect, a) for a in self.areas):
                raise EditRefused(
                    "Auf diesem Text liegt ein Link oder ein Kommentar, der nicht mitwandern würde."
                )
        for r in self.layout._rules:
            for a in self.areas:
                low = a.y0 + 0.6 * a.height <= r.y0 <= a.y1
                inside = a.x0 - 3 <= r.x0 and r.x1 <= a.x1 + 3
                if low and inside and r.width > r.height:
                    raise EditRefused(
                        "Dieser Text ist unterstrichen; die Linie würde nicht mitwandern."
                    )

    def check(self, doc, pno, drawn: list[Glyph], empty: pymupdf.Pixmap) -> None:
        from .page_edit import strays

        page = doc[pno]
        if _page_features(page) != self.features:
            raise EditRefused("Links, Anmerkungen oder andere Merkmale würden sich ändern.")
        after = _Trace(page)
        removed = set()
        for s in self.gone:
            for n, _ in self.trace.near(s.x, s.y, 0.12):
                removed.add(n)
        used: set[int] = set()
        for n, g in enumerate(self.trace.glyphs):
            if n in removed:
                continue
            twin = next(
                (
                    m
                    for m, t in after.near(g[2], g[3], 0.06)
                    if m not in used and (t[0], t[1], t[5], t[7]) == (g[0], g[1], g[5], g[7])
                ),
                None,
            )
            if twin is None:
                raise EditRefused("Anderer Text der Seite würde sich verändern.")
            used.add(twin)
        new = []
        for g in drawn:
            hits = [m for m, _ in after.near(g.x, g.y, 0.15 + 0.002 * g.style.points)]
            fresh = [m for m in hits if m not in used]
            if not fresh:
                if g.char.isspace():
                    continue
                raise EditRefused("Der neue Text liesse sich nicht wie gewünscht einsetzen.")
            for m in fresh:
                used.add(m)
                new.append(after.glyphs[m])
        if len(used) < len(after.glyphs):
            raise EditRefused("Der neue Text liesse sich nicht eindeutig einsetzen.")
        if any(g[1] == 0 and not chr(g[0]).isspace() for g in new):
            raise FontUnsupported("Ein Zeichen fehlt in der Schrift.")
        looks = {self.trace.glyphs[n][5][1:] for n in removed}
        if any(g[5][1:] not in looks for g in new if g[0] != 32):
            raise EditRefused("Grösse oder Farbe würde sich ändern.")
        bounds = pymupdf.Rect(0, 0, page.cropbox.width, page.cropbox.height)
        boxes = [pymupdf.Rect(g[6]) for g in new if not chr(g[0]).isspace()]
        if any(not bounds.contains(b) for b in boxes):
            raise NoRoom("Der Text würde über den Seitenrand hinausragen.")
        pix = _pixmap(page)
        lines: dict[tuple, pymupdf.Rect] = {}
        for g in drawn:
            key = (g.line, g.y if self.layout.ux else g.x)
            size = g.style.points
            box = pymupdf.Rect(g.x - size, g.y - 1.3 * size, g.x + 1.6 * size, g.y + size)
            if self.layout.ux != 1:
                box = pymupdf.Rect(
                    g.x - 1.6 * size, g.y - 1.6 * size, g.x + 1.6 * size, g.y + 1.6 * size
                )
            lines[key] = lines[key] | box if key in lines else box
        size = max((s.style.points for s in self.gone), default=10)
        frame = pymupdf.Rect(-size, -0.4 * size, size, 0.4 * size)
        wide = [a + frame for a in self.areas]
        masks = [_pixel_rect(r, page, pix, 2) for r in (*lines.values(), *wide)]
        if strays(self.pix, pix, masks, TOLERANCE):
            raise EditRefused("Andere Inhalte der Seite würden sich verändern.")
        self._room(page, boxes, pix, empty)

    def _room(self, page, boxes, pix, empty) -> None:
        """New letters must be visible and lie on plain ground, not over something else."""
        old = pymupdf.Rect()
        for s in self.gone:
            old |= pymupdf.Rect(s.x, s.y - s.style.points, s.x + s.width, s.y)
        ground = [
            r for i in page.get_image_info() if (r := pymupdf.Rect(i["bbox"])).contains(old)
        ]  # fmt: skip
        n, ground_data = empty.n, empty.samples
        for box in boxes:
            x0, y0, x1, y1 = _pixel_rect(box, page, empty)
            if x1 <= x0 or y1 <= y0:
                continue
            h, w = (y1 - y0) // 4, (x1 - x0) // 4
            if self.layout.ux:
                y0, y1 = y0 + h, y1 - h
            else:
                x0, x1 = x0 + w, x1 - w
            rows = [
                ground_data[y * empty.stride + x0 * n : y * empty.stride + x1 * n]
                for y in range(y0, y1)
            ]
            plain = all(r == rows[0][:n] * (x1 - x0) for r in rows)
            # Text that was on a picture may stay on it.
            if not plain and not any(r.contains(box) for r in ground):
                raise NoRoom("Nicht genug Platz: der neue Text würde andere Inhalte verdecken.")
        shown = pix.samples
        for box in boxes:
            # Not the whole cell, so that the letter beside it does not count.
            inner = box + pymupdf.Rect(0.15 * box.width, 0, -0.15 * box.width, 0)
            x0, y0, x1, y1 = _pixel_rect(inner, page, pix)
            if x1 > x0 and all(
                shown[y * pix.stride + x0 * n : y * pix.stride + x1 * n]
                == ground_data[y * empty.stride + x0 * n : y * empty.stride + x1 * n]
                for y in range(y0, y1)
            ):
                raise FontUnsupported("Ein Zeichen wäre unsichtbar: Es fehlt in der Schrift.")


def _meet(a, b) -> bool:
    r = pymupdf.Rect(a) & pymupdf.Rect(b)
    return not r.is_empty and r.width > 2 and r.height > 0.4 * min(b.height, pymupdf.Rect(a).height)
