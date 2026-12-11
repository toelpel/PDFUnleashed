"""Emoji, arrows and other signs: recognised in a document, and drawn where the font has none.

Word writes a colour emoji as several glyphs on top of each other, one for each colour, and calls
each of them a space. Which emoji it is follows from the outlines: they are those of the emoji
font of Windows. New signs become glyphs of a Type 3 font. So they are real text that can be
copied, searched, moved and edited, and they keep their colours.
"""

from __future__ import annotations

import os
import re
import struct
import unicodedata
import zlib
from collections.abc import Iterable
from functools import cache
from pathlib import Path

import pymupdf

from . import system_fonts
from .resources import set_resource

UNKNOWN = "󰀀"  # an emoji, but not one we know
PREFIX = "PSX"  # of the names of our sign fonts on a page
_KEY = "PDFStudioSigns"  # in the catalog; only our own keys are used
_PER_FONT = 200

VARIANT, JOINER = "\ufe0f", "\u200d"
_TONE = "[\U0001f3fb-\U0001f3ff]"
_FLAG = "[\U0001f1e6-\U0001f1ff]"
# Characters of the basic plane that are shown in colour without being asked to.
_COLOURFUL = (
    "⌚⌛⏩-⏬⏰⏳◽◾☔☕♈-♓♿⚓⚡⚪⚫⚽⚾⛄⛅⛎⛔⛪⛲⛳⛵⛺⛽✅✊✋✨❌❎❓-❕❗"
    "➕-➗➰➿⬛⬜⭐⭕"
)
_WIDE = f"[\U0001f000-\U0001f1e5\U0001f200-\U0001faff{_COLOURFUL}]"
_BASIC = "[©®‼⁉™ℹ←-⯿〰〽㊗㊙]"
_ONE = f"(?:{_WIDE}{_TONE}?{VARIANT}?|{_BASIC}(?:{_TONE}{VARIANT}?|{VARIANT}))"
_PART = f"(?:{_WIDE}|{_BASIC}){_TONE}?{VARIANT}?"
EMOJI = re.compile(
    f"[0-9#*]{VARIANT}?\u20e3|{_FLAG}{{2}}"
    f"|{_ONE}(?:[\U000e0020-\U000e007e]+\U000e007f|(?:{JOINER}{_PART})+)?"
)


def split(text: str) -> list[str]:
    """Characters, where an emoji is one however many codes it consists of."""
    out, at = [], 0
    for found in EMOJI.finditer(text):
        out += text[at : found.start()]
        out.append(found[0])
        at = found.end()
    return [*out, *text[at:]]


def is_emoji(char: str) -> bool:
    return bool(EMOJI.fullmatch(char))


def is_sign(char: str) -> bool:
    """What has no place in a typeface, and may be drawn in another one without asking."""
    if len(char) != 1 or char.isascii():
        return False
    return unicodedata.category(char)[0] == "S" or char in "•▪◦‣․…‰′″"


# ------------------------------------------------------------------ reading a font file
class Face:
    """The outlines of a TrueType font, and the coloured layers if it has some."""

    def __init__(self, data: bytes):
        self.data = data
        count = struct.unpack_from(">H", data, 4)[0]
        self.tables = {
            tag: (at, size)
            for tag, _, at, size in struct.iter_unpack(">4sIII", data[12 : 12 + 16 * count])
        }
        head = self.tables[b"head"][0]
        self.upem = struct.unpack_from(">H", data, head + 18)[0]
        wide = struct.unpack_from(">h", data, head + 50)[0]
        at, size = self.tables[b"loca"]
        raw = data[at : at + size]
        if wide:
            self.loca = [n for (n,) in struct.iter_unpack(">I", raw)]
        else:
            self.loca = [2 * n for (n,) in struct.iter_unpack(">H", raw)]

    def outline(self, gid: int) -> bytes:
        """The description of a glyph as it stands in the file."""
        if not 0 <= gid < len(self.loca) - 1:
            return b""
        start = self.tables[b"glyf"][0]
        return self.data[start + self.loca[gid] : start + self.loca[gid + 1]]

    def advance(self, gid: int) -> float:
        """In thousandths of the font size."""
        many = struct.unpack_from(">H", self.data, self.tables[b"hhea"][0] + 34)[0]
        at = self.tables[b"hmtx"][0] + 4 * min(gid, many - 1)
        return struct.unpack_from(">H", self.data, at)[0] * 1000 / self.upem

    @property
    def cmap(self) -> dict[int, int]:
        if self._cmap is None:
            self._cmap = self._read_cmap()
        return self._cmap

    _cmap: dict[int, int] | None = None

    def _read_cmap(self) -> dict[int, int]:
        d, base = self.data, self.tables[b"cmap"][0]
        best: dict[int, int] = {}
        for i in range(struct.unpack_from(">H", d, base + 2)[0]):
            platform, _, at = struct.unpack_from(">HHI", d, base + 4 + 8 * i)
            at += base
            kind = struct.unpack_from(">H", d, at)[0]
            table: dict[int, int] = {}
            if kind == 12:
                for n in range(struct.unpack_from(">I", d, at + 12)[0]):
                    lo, hi, gid = struct.unpack_from(">III", d, at + 16 + 12 * n)
                    table |= {c: gid + c - lo for c in range(lo, hi + 1)}
            elif kind == 4 and platform in (0, 3):
                twice = struct.unpack_from(">H", d, at + 6)[0]
                half = twice // 2
                ends = struct.unpack_from(f">{half}H", d, at + 14)
                starts = struct.unpack_from(f">{half}H", d, at + 16 + twice)
                deltas = struct.unpack_from(f">{half}H", d, at + 16 + 2 * twice)
                where = at + 16 + 3 * twice
                offsets = struct.unpack_from(f">{half}H", d, where)
                for n in range(half):
                    for c in range(starts[n], min(ends[n], 0xFFFE) + 1):
                        gid = c
                        if offsets[n]:
                            spot = where + 2 * n + offsets[n] + 2 * (c - starts[n])
                            gid = struct.unpack_from(">H", d, spot)[0]
                            if not gid:
                                continue
                        if gid := (gid + deltas[n]) & 0xFFFF:
                            table[c] = gid
            if len(table) > len(best):
                best = table
        return best

    # ------------------------------------------------------------ colours
    @property
    def layers(self) -> dict[int, list[tuple[int, int]]]:
        """Glyph -> its layers: glyph and colour number."""
        if self._layers is None:
            self._layers = {}
            if b"COLR" in self.tables:
                d, base = self.data, self.tables[b"COLR"][0]
                _, many, at, first, total = struct.unpack_from(">HHIIH", d, base)
                parts = list(struct.iter_unpack(">HH", d[base + first : base + first + 4 * total]))
                for n in range(many):
                    gid, start, size = struct.unpack_from(">HHH", d, base + at + 6 * n)
                    self._layers[gid] = parts[start : start + size]
        return self._layers

    _layers: dict[int, list[tuple[int, int]]] | None = None

    def colour(self, n: int) -> tuple[int, int, int, int] | None:
        """Red, green, blue and alpha; nothing for the colour of the text."""
        base = self.tables[b"CPAL"][0]
        each, _, _, at = struct.unpack_from(">HHHI", self.data, base + 2)
        if n >= each:
            return None
        b, g, r, a = self.data[base + at + 4 * n : base + at + 4 * n + 4]
        return r, g, b, a

    # ------------------------------------------------------------ names of composed glyphs
    def composed(self) -> dict[str, int]:
        """Texts of one or several codes -> glyph, without variant selectors."""
        names = {g: chr(c) for c, g in sorted(self.cmap.items(), reverse=True)}
        out = {chr(c): g for c, g in self.cmap.items()}
        if b"GSUB" not in self.tables:
            return out
        d, base = self.data, self.tables[b"GSUB"][0]
        lookups = base + struct.unpack_from(">H", d, base + 8)[0]
        joined: list[tuple[int, list[int]]] = []
        for i in range(struct.unpack_from(">H", d, lookups)[0]):
            at = lookups + struct.unpack_from(">H", d, lookups + 2 + 2 * i)[0]
            kind, _, many = struct.unpack_from(">HHH", d, at)
            for k in range(many):
                part = at + struct.unpack_from(">H", d, at + 6 + 2 * k)[0]
                if kind == 4:
                    joined += self._ligatures(part)
                elif kind == 1:
                    joined += self._singles(part)
        # What is composed may itself be a part of something.
        for _ in range(4):
            before = len(names)
            for made, parts in joined:
                if made not in names and all(p in names for p in parts):
                    text = "".join(names[p] for p in parts).replace(VARIANT, "")
                    if text:
                        names[made] = text
                        out.setdefault(text, made)
            if len(names) == before:
                break
        return out

    def _ligatures(self, at: int) -> list[tuple[int, list[int]]]:
        d, out = self.data, []
        _, cover, many = struct.unpack_from(">HHH", d, at)
        for n, first in enumerate(self._coverage(at + cover)[:many]):
            group = at + struct.unpack_from(">H", d, at + 6 + 2 * n)[0]
            for k in range(struct.unpack_from(">H", d, group)[0]):
                spot = group + struct.unpack_from(">H", d, group + 2 + 2 * k)[0]
                made, size = struct.unpack_from(">HH", d, spot)
                out.append((made, [first, *struct.unpack_from(f">{size - 1}H", d, spot + 4)]))
        return out

    def _singles(self, at: int) -> list[tuple[int, list[int]]]:
        kind, cover = struct.unpack_from(">HH", self.data, at)
        glyphs = self._coverage(at + cover)
        if kind == 1:
            by = struct.unpack_from(">h", self.data, at + 4)[0]
            return [((g + by) & 0xFFFF, [g]) for g in glyphs]
        many = struct.unpack_from(">H", self.data, at + 4)[0]
        made = struct.unpack_from(f">{many}H", self.data, at + 6)
        return [(m, [g]) for m, g in zip(made, glyphs, strict=False)]

    def _coverage(self, at: int) -> list[int]:
        kind, many = struct.unpack_from(">HH", self.data, at)
        if kind == 1:
            return list(struct.unpack_from(f">{many}H", self.data, at + 4))
        out: list[int] = []
        for n in range(many):
            lo, hi, _ = struct.unpack_from(">HHH", self.data, at + 4 + 6 * n)
            out += range(lo, hi + 1)
        return out

    # ------------------------------------------------------------ drawing
    def path(self, gid: int) -> tuple[bytes, list[tuple[float, float]]]:
        """PDF path operators in thousandths of the font size, and the points they use."""
        scale = 1000 / self.upem
        out: list[str] = []
        seen: list[tuple[float, float]] = []

        def n(p) -> str:
            seen.append((p[0] * scale, p[1] * scale))
            return f"{p[0] * scale:.1f} {p[1] * scale:.1f}"

        for contour in self._contours(gid):
            if len(contour) < 2:
                continue
            points = []
            for a, b in zip(contour, [*contour[1:], contour[0]], strict=True):
                points.append(a)
                if not a[2] and not b[2]:  # between two control points lies a point of the curve
                    points.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, True))
            start = next((i for i, p in enumerate(points) if p[2]), None)
            if start is None:
                continue
            points = [*points[start:], *points[: start + 1]]
            out.append(f"{n(points[0])} m")
            last, control = points[0], None
            for p in points[1:]:
                if not p[2]:
                    control = p
                    continue
                if control is None:
                    out.append(f"{n(p)} l")
                else:
                    one = [last[i] + 2 / 3 * (control[i] - last[i]) for i in (0, 1)]
                    two = [p[i] + 2 / 3 * (control[i] - p[i]) for i in (0, 1)]
                    out.append(f"{n(one)} {n(two)} {n(p)} c")
                last, control = p, None
            out.append("h")
        return " ".join(out).encode(), seen

    def _contours(self, gid: int, depth: int = 0) -> list[list[tuple[float, float, bool]]]:
        raw = self.outline(gid)
        if len(raw) < 10 or depth > 5:
            return []
        many = struct.unpack_from(">h", raw)[0]
        return self._compound(raw, depth) if many < 0 else _simple(raw, many)

    def _compound(self, raw: bytes, depth: int) -> list:
        out, at, more = [], 10, True
        while more:
            flags, part = struct.unpack_from(">HH", raw, at)
            at += 4
            dx, dy = struct.unpack_from(">hh" if flags & 1 else ">bb", raw, at)
            at += 4 if flags & 1 else 2
            if not flags & 2:
                dx = dy = 0  # matched by point numbers; not used by the fonts of Windows
            a, b, c, d = 1.0, 0.0, 0.0, 1.0
            if flags & 0x8:
                a = d = struct.unpack_from(">h", raw, at)[0] / 16384
                at += 2
            elif flags & 0x40:
                a, d = (v / 16384 for v in struct.unpack_from(">hh", raw, at))
                at += 4
            elif flags & 0x80:
                a, b, c, d = (v / 16384 for v in struct.unpack_from(">4h", raw, at))
                at += 8
            for contour in self._contours(part, depth + 1):
                out.append([(a * x + c * y + dx, b * x + d * y + dy, on) for x, y, on in contour])
            more = bool(flags & 0x20)
        return out


def _simple(raw: bytes, many: int) -> list[list[tuple[float, float, bool]]]:
    if not many:
        return []
    ends = struct.unpack_from(f">{many}H", raw, 10)
    at = 10 + 2 * many
    at += 2 + struct.unpack_from(">H", raw, at)[0]
    total = ends[-1] + 1
    flags: list[int] = []
    while len(flags) < total:
        f = raw[at]
        at += 1
        flags.append(f)
        if f & 8:
            flags += [f] * raw[at]
            at += 1
    places = []
    for short, same in ((2, 16), (4, 32)):
        value, row = 0, []
        for f in flags[:total]:
            if f & short:
                value += raw[at] if f & same else -raw[at]
                at += 1
            elif not f & same:
                value += struct.unpack_from(">h", raw, at)[0]
                at += 2
            row.append(value)
        places.append(row)
    points = [(x, y, bool(f & 1)) for x, y, f in zip(*places, flags, strict=False)]
    return [points[a:b] for a, b in zip([0, *(e + 1 for e in ends)], [e + 1 for e in ends],
                                        strict=False)]  # fmt: skip


@cache
def _face(file: str) -> Face | None:
    try:
        if not system_fonts.usable_name(Path(file)):
            return None
        return Face(Path(file).read_bytes())
    except OSError, ValueError, KeyError, struct.error:
        return None


def _windows_font(name: str) -> str:
    return str(Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "Fonts" / name)


def _emoji_face() -> Face | None:
    return _face(_windows_font("seguiemj.ttf"))


@cache
def _emoji_glyphs() -> dict[str, int]:
    """Emoji, without variant selectors -> glyph of the emoji font."""
    face = _emoji_face()
    if face is None:
        return {}
    return {t: g for t, g in face.composed().items() if g in face.layers}


# ------------------------------------------------------------------ recognising
@cache
def _by_outline() -> dict[tuple, list[str]]:
    face = _emoji_face()
    out: dict[tuple, list[str]] = {}
    if face:
        for text, gid in sorted(_emoji_glyphs().items(), key=lambda i: (len(i[0]), i[0])):
            key = _fingerprint(face, [g for g, _ in face.layers[gid]])
            out.setdefault(key, []).append(text)
    return out


def _fingerprint(face: Face, gids: Iterable[int]) -> tuple:
    # Fonts in documents may be padded differently.
    return tuple(zlib.crc32(o.rstrip(b"\0")) for g in gids if len(o := face.outline(g)) > 10)


def shown(text: str) -> str:
    """The emoji as it is typed: with a variant selector where it would not be in colour."""
    if len(text) > 1 and VARIANT not in text:
        # In a composed one, every character that is not in colour by itself says so.
        text = re.sub(f"{_BASIC}(?!{_TONE})", lambda m: m[0] if re.match(_WIDE, m[0]) else
                      m[0] + VARIANT, text)  # fmt: skip
    options = (text, text + VARIANT)
    return next((t for t in options if is_emoji(t)), "")


def on_page(page: pymupdf.Page) -> dict[tuple[float, float], str]:
    """Emoji that consist of nameless layers, by their origin. UNKNOWN if it is not clear which."""
    faces = {}
    for xref, _, _, name, *_ in page.get_fonts(full=True):
        # "Microsoft Print to PDF" does not tell what its fonts are called.
        if "emoji" in name.lower() or name.startswith("CIDFont+"):
            face = _embedded(page.parent, xref)
            if face:
                faces[name.split("+")[-1]] = face
    if not faces:
        return {}
    stacks: dict[tuple[float, float], list] = {}
    for span in page.get_texttrace():
        name = span["font"].split("+")[-1]
        if "emoji" in name.lower():  # it may be called differently in two places
            faces.setdefault(name, next(iter(faces.values())))
        if name in faces and span["type"] != 3:
            for uni, gid, (x, y), _ in span["chars"]:
                stack = stacks.setdefault((round(x, 1), round(y, 1)), [])
                stack.append((uni, gid, span["color"], span["font"]))
    out = {}
    for at, stack in stacks.items():
        if all(chr(max(0, uni)).isspace() or uni in (0, 0xFFFD) for uni, *_ in stack):
            out[at] = _recognise(faces[stack[0][3].split("+")[-1]], stack)
    return {k: v for k, v in out.items() if v}


_READ: dict[tuple[int, int], Face | None] = {}


def _embedded(doc: pymupdf.Document, xref: int) -> Face | None:
    """A font of the document, if it is one with colours."""
    key = (doc._graft_id, xref)  # a new number for every opened document
    if key not in _READ:
        while len(_READ) > 30:
            _READ.pop(next(iter(_READ)))
        try:
            data = doc.extract_font(xref)[3]
            _READ[key] = Face(data) if b"COLR" in data[:800] else None
        except ValueError, KeyError, RuntimeError, struct.error:
            _READ[key] = None
    return _READ[key]


def _recognise(face: Face, stack: list) -> str:
    key = _fingerprint(face, [gid for _, gid, *_ in stack])
    if not key:
        return ""  # nothing to see
    texts = _by_outline().get(key)
    if not texts:
        return UNKNOWN
    if len(texts) > 1:  # the same drawing in other colours: skin tones
        ours, glyphs = _emoji_face(), _emoji_glyphs()
        # Layers without an outline do not count on either side.
        seen = [c for _, gid, c, _ in stack if len(face.outline(gid)) > 10]

        def off(text: str) -> float:
            want = [ours.colour(n) for g, n in ours.layers[glyphs[text]]
                    if len(ours.outline(g)) > 10]  # fmt: skip
            return sum(
                abs(a - b / 255)
                for have, rgb in zip(seen, want, strict=False)
                if rgb and len(have) == 3
                for a, b in zip(have, rgb[:3], strict=True)
            )

        texts = sorted(texts, key=off)  # stable: the shortest text of equal ones
    return shown(texts[0])


def mend(page: pymupdf.Page, lines: list[list[dict]]) -> None:
    """Give the characters of raw text their emoji: the first of a stack gets it, the others go.

    ``lines`` hold characters as from ``get_text("rawdict")``.
    """
    known = on_page(page)
    if not known:
        return
    done: set[tuple[float, float]] = set()
    for line in lines:
        keep = []
        for c in line:
            at = spot(known, *c["origin"]) if c["c"].isspace() or c["c"] == "�" else None
            if at is None:
                keep.append(c)
            elif at not in done:
                done.add(at)
                keep.append(c | {"c": known[at]})
        line[:] = keep


def spot(known: dict, x: float, y: float) -> tuple[float, float] | None:
    """The place among the known ones that is meant."""
    for dx in (0, -0.1, 0.1):
        for dy in (0, -0.1, 0.1):
            at = (round(round(x, 1) + dx, 1), round(round(y, 1) + dy, 1))
            if at in known and abs(at[0] - x) < 0.1 and abs(at[1] - y) < 0.1:
                return at
    return None


# ------------------------------------------------------------------ drawing
@cache
def _source(char: str, base_font: str) -> tuple[str, int, bool] | None:
    """Font file, glyph and whether it is in colour."""
    bare = char.replace(VARIANT, "")
    if is_emoji(char) and (gid := _emoji_glyphs().get(bare)):
        return _windows_font("seguiemj.ttf"), gid, True
    if len(bare) != 1:
        return None
    files = [system_fonts.find(base_font) if base_font else None]
    files += [_windows_font(f) for f in ("segoeui.ttf", "seguisym.ttf", "seguiemj.ttf")]
    for file in files:
        face = _face(file) if file else None
        if face and (gid := face.cmap.get(ord(bare))):
            return file, gid, False
    return None


def available(char: str, base_font: str = "") -> bool:
    return _source(char, base_font) is not None


def width(char: str, base_font: str = "") -> float:
    """Share of the font size."""
    file, gid, _ = _source(char, base_font)
    return _face(file).advance(gid) / 1000


def use(
    doc: pymupdf.Document, page: pymupdf.Page, char: str, base_font: str = ""
) -> tuple[str, int]:
    """Make a sign available on a page: the name of the font there, and the code."""
    file, gid, coloured = _source(char, base_font)
    label = f"{'e' if coloured else 's'}{'.'.join(f'{ord(c):x}' for c in char)}"
    if not coloured:
        label += f".{zlib.crc32(Path(file).name.lower().encode()):x}"
    catalog = doc.pdf_catalog()
    if doc.xref_get_key(catalog, _KEY)[0] == "null":
        doc.xref_set_key(catalog, _KEY, "<<>>")
    n = 0
    while True:
        n += 1
        kind, value = doc.xref_get_key(catalog, f"{_KEY}/F{n}")
        xref = int(value.split()[0]) if kind == "xref" else 0
        labels = _labels(doc, xref) if xref else []
        if label in labels:
            code = labels.index(label) + 1
            break
        if len(labels) < _PER_FONT:
            code = len(labels) + 1
            xref = xref or _new_font(doc)
            doc.xref_set_key(catalog, f"{_KEY}/F{n}", f"{xref} 0 R")
            _add(doc, xref, [*labels, label], _draw(_face(file), gid, coloured), char)
            break
    set_resource(doc, page.xref, "Font", f"{PREFIX}{n}", f"{xref} 0 R")
    return f"{PREFIX}{n}", code


def _labels(doc: pymupdf.Document, xref: int) -> list[str]:
    found = doc.xref_get_key(xref, "Encoding/Differences")[1]
    return re.findall(r"/([^\s/\[\]]+)", found)


def _new_font(doc: pymupdf.Document) -> int:
    cmap = doc.get_new_xref()
    doc.update_object(cmap, "<<>>")
    doc.update_stream(cmap, b" ")
    xref = doc.get_new_xref()
    doc.update_object(xref, (
        "<</Type/Font/Subtype/Type3/Name/PDFUnleashedSigns/FontBBox[-200 -300 2200 1100]"
        "/FontMatrix[.001 0 0 .001 0 0]/CharProcs<<>>/Resources<</ExtGState<<>>>>/FirstChar 1/LastChar 1"
        f"/Widths[0]/Encoding<</Type/Encoding/Differences[1]>>/ToUnicode {cmap} 0 R>>"
    ))  # fmt: skip
    return xref


def _add(doc, xref: int, labels: list[str], drawn: tuple[float, bytes], char: str) -> None:
    advance, stream = drawn
    proc = doc.get_new_xref()
    doc.update_object(proc, "<<>>")
    doc.update_stream(proc, stream)
    widths = re.findall(r"[\d.]+", doc.xref_get_key(xref, "Widths")[1])[: len(labels) - 1]
    cmap = int(doc.xref_get_key(xref, "ToUnicode")[1].split()[0])
    table = re.findall(rb"<[0-9a-f]{2}> <[0-9a-f]+>", doc.xref_stream(cmap) or b"")
    table.append(f"<{len(labels):02x}> <{char.encode('utf-16-be').hex()}>".encode())
    doc.xref_set_key(xref, f"CharProcs/{labels[-1]}", f"{proc} 0 R")
    for alpha in set(re.findall(rb"/A(\d+) gs", stream)):
        share = f"{int(alpha) / 255:.3f}"
        doc.xref_set_key(xref, f"Resources/ExtGState/A{int(alpha)}", f"<</ca {share}>>")
    doc.xref_set_key(xref, "LastChar", str(len(labels)))
    doc.xref_set_key(xref, "Widths", f"[{' '.join([*widths, f'{advance:.1f}'])}]")
    doc.xref_set_key(xref, "Encoding/Differences", f"[1 {' '.join('/' + n for n in labels)}]")
    blocks = [table[i : i + 100] for i in range(0, len(table), 100)]
    doc.update_stream(cmap, b"\n".join([
        b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap",
        b"/CMapName /Signs def /CMapType 2 def",
        b"1 begincodespacerange <00> <ff> endcodespacerange",
        *(b"%d beginbfchar\n%s\nendbfchar" % (len(b), b"\n".join(b)) for b in blocks),
        b"endcmap CMapName currentdict /CMap defineresource pop end end",
    ]))  # fmt: skip


def _draw(face: Face, gid: int, coloured: bool) -> tuple[float, bytes]:
    """Advance and drawing of a glyph."""
    advance = face.advance(gid)
    if not coloured:
        path, points = face.path(gid)
        xs, ys = [p[0] for p in points] or [0], [p[1] for p in points] or [0]
        box = f"{min(xs):.1f} {min(ys):.1f} {max(xs):.1f} {max(ys):.1f}"
        return advance, f"{advance:.1f} 0 {box} d1 ".encode() + path + b" f"
    out, solid = [f"{advance:.1f} 0 d0".encode()], 255
    for part, n in face.layers[gid]:
        path, _ = face.path(part)
        if path:
            r, g, b, alpha = face.colour(n) or (0, 0, 0, 255)
            if alpha != solid:
                solid = alpha
                out.append(f"/A{alpha} gs".encode())
            out.append(f"{r / 255:.3f} {g / 255:.3f} {b / 255:.3f} rg ".encode() + path + b" f")
    return advance, b"\n".join(out)
