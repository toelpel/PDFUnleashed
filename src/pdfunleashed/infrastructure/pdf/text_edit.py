"""Replace existing text natively, or refuse (ADR-0002).

Strategy: rewrite only the string operand of the original text-showing operator. Font, colour,
z-order, clipping, spacing and everything else on the page stay exactly as they were. Each edit
runs on a copy, is saved, reopened and verified; anything unexpected becomes a refusal.
"""

from __future__ import annotations

import math
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import pymupdf

from . import fonts
from .content_stream import ContentStreamError, operations, splice
from .font_codec import FontCodec, FontUnsupported
from .objects import PageContent
from .text_model import TextModel

VERIFY_DPI = 144
MASK_MARGIN_PX = 2  # anti-aliasing fringe around changed glyph boxes


class EditRefused(Exception):
    """The edit cannot be proven safe. ``str(exc)`` is the user-facing reason."""


@dataclass(frozen=True, slots=True)
class Glyph:
    char: str
    x: float
    y: float
    bbox: tuple[float, float, float, float]
    style: tuple
    dir: tuple[float, float]


@dataclass(slots=True)
class Target:
    page: int
    needle: str
    line: list[Glyph]
    start: int  # index of the first matched glyph in ``line``

    @property
    def origin(self) -> tuple[float, float]:
        return self.line[self.start].x, self.line[self.start].y


@dataclass(slots=True)
class EditResult:
    data: bytes
    warnings: list[str] = field(default_factory=list)
    changed_rects: list[pymupdf.Rect] = field(default_factory=list)


# ------------------------------------------------------------------ inspection
def glyphs(page: pymupdf.Page) -> list[Glyph]:
    out = []
    for span in page.get_texttrace():
        style = (
            span["font"],
            round(span["size"], 2),
            span["color"],
            round(span["opacity"], 3),
            span["type"],
            span["layer"],
            span["wmode"],
        )
        d = (round(span["dir"][0], 3), round(span["dir"][1], 3))
        for uni, gid, (x, y), bbox in span["chars"]:
            out.append(Glyph(chr(uni), round(x, 2), round(y, 2), tuple(bbox), (*style, gid), d))
    return out


def _along(g: Glyph) -> float:
    return g.x * g.dir[0] + g.y * g.dir[1]


def _across(g: Glyph) -> float:
    return g.y * g.dir[0] - g.x * g.dir[1]


def _line_of(all_glyphs: list[Glyph], ref: Glyph) -> list[Glyph]:
    same = [g for g in all_glyphs if g.dir == ref.dir and abs(_across(g) - _across(ref)) < 0.6]
    return sorted(same, key=_along)


def _squash(text: str) -> str:
    return "".join(text.split())


def locate(
    page: pymupdf.Page, needle: str, occurrence: int = 0, near: tuple[float, float] | None = None
) -> Target:
    """Find ``needle`` on one baseline, ignoring whitespace (often not encoded in PDFs).

    ``near``: take the match that starts closest to this point instead of the n-th one.
    """
    wanted = _squash(needle)
    gl = glyphs(page)
    seen: set[tuple] = set()
    hits = []
    for ref in gl:
        key = (ref.dir, round(_across(ref)))
        if key in seen:
            continue
        seen.add(key)
        line = [g for g in _line_of(gl, ref) if not g.char.isspace()]
        text = "".join(g.char for g in line)
        at = text.find(wanted)
        while at >= 0:
            hits.append(Target(page.number, needle, line, at))
            at = text.find(wanted, at + 1)
    if not wanted or occurrence >= len(hits):
        raise EditRefused("Text wurde auf der Seite nicht gefunden.")
    if near is not None:
        return min(hits, key=lambda t: math.dist(t.origin, near))
    hits.sort(key=lambda t: (round(t.origin[1]), t.origin[0]))
    return hits[occurrence]


# ------------------------------------------------------------------ stream model
@dataclass(slots=True)
class _Slot:
    op: int
    token: int
    start: int
    end: int
    char: str
    codec: FontCodec


@dataclass(frozen=True, slots=True)
class _State:
    font: str = ""
    size: bytes = b"0"
    mode: int = 0  # text render mode


_SHOW = {"Tj", "TJ", "'", '"'}


def _slots(doc, page, ops) -> tuple[list[_Slot], dict[int, _State]]:
    """Every decodable glyph code of the page stream, plus the text state per operation."""
    fonts = {f[4]: f[0] for f in page.get_fonts(full=True) if f[6] == 0}
    codecs: dict[str, FontCodec | None] = {}
    state = _State()
    stack, slots, states = [], [], {}
    for idx, op in enumerate(ops):
        if op.operator == "q":
            stack.append(state)
        elif op.operator == "Q":
            state = stack.pop() if stack else _State()
        elif op.operator == "Tf" and len(op.operands) == 2:
            state = replace(
                state, font=op.operands[0].value.decode("latin-1"), size=op.operands[1].value
            )
        elif op.operator == "Tr" and op.operands:
            state = replace(state, mode=int(float(op.operands[0].value)))
        elif op.operator in _SHOW:
            states[idx], name = state, state.font
            if name not in codecs:
                try:
                    codecs[name] = FontCodec(doc, fonts[name])
                except FontUnsupported, KeyError, RuntimeError, ValueError:
                    codecs[name] = None
            codec = codecs[name]
            if codec is None:
                continue
            for t, tok in enumerate(op.operands):
                if tok.kind == "str":
                    try:
                        for a, b, text in codec.decode(tok.value):
                            slots.append(_Slot(idx, t, a, b, text, codec))
                    except FontUnsupported:
                        continue
    return slots, states


def _candidates(slots: list[_Slot], needle: str) -> list[list[int]]:
    """Slot index runs whose text equals ``needle`` (whitespace-insensitive)."""
    wanted = _squash(needle)
    flat = [(i, ch) for i, s in enumerate(slots) for ch in s.char if not ch.isspace()]
    text = "".join(ch for _, ch in flat)
    found, at = [], text.find(wanted)
    while at >= 0:
        run = range(flat[at][0], flat[at + len(wanted) - 1][0] + 1)
        if "".join(slots[i].char for i in run if not slots[i].char.isspace()) == wanted and all(
            slots[i].codec is slots[run[0]].codec for i in run
        ):
            found.append(list(run))
        at = text.find(wanted, at + 1)
    return found


def _nearest(doc, pno: int, slots: list[_Slot], runs: list[list[int]], origin) -> list[list[int]]:
    """The runs that can be the one at ``origin``, best first; the verification has the say."""
    places = {(s.op, s.token, s.start): (s.x, s.y) for s in TextModel(doc, pno).slots}

    def far(run: list[int]) -> float:
        s = slots[run[0]]
        place = places.get((s.op, s.token, s.start))
        return math.dist(place, origin) if place else 0.5  # unknown: perhaps

    return sorted((r for r in runs if far(r) < 2), key=far)[:8] or runs[:8]


def _minimal_change(old: list[str], new: str) -> tuple[int, int, str]:
    """Drop the shared prefix/suffix: returns (first, last+1) into ``old`` and the new middle."""
    lo, pos = 0, 0
    while lo < len(old) - 1 and new.startswith(old[lo], pos) and pos + len(old[lo]) < len(new):
        pos += len(old[lo])
        lo += 1
    hi, end = len(old), len(new)
    while hi - 1 > lo and end - len(old[hi - 1]) > pos and new[pos:end].endswith(old[hi - 1]):
        end -= len(old[hi - 1])
        hi -= 1
    return lo, hi, new[pos:end]


def _segments(slots, run, needle: str, replacement: str) -> list[tuple[list[int], str]]:
    """Split into (slots, new text) pairs, so that gaps that are no characters stay untouched."""
    old = "".join(slots[i].char for i in run)
    words, new_words = needle.split(), replacement.split()
    if not new_words:
        return [(run, "")]
    if any(c.isspace() for c in old) or not any(c.isspace() for c in needle + replacement):
        return [(run, replacement)]
    # The gaps between words are positions, not characters: work word by word.
    if len(words) == 1 and " " in slots[run[0]].codec.to_code:
        return [(run, replacement)]
    if len(words) != len(new_words):
        raise EditRefused(
            "In diesem PDF sind Leerzeichen nur Abstände. Die Anzahl Wörter muss gleich bleiben."
        )
    out, at = [], 0
    for word, new in zip(words, new_words, strict=True):
        part, text = [], ""
        while len(text) < len(word):
            text += slots[run[at]].char
            part.append(run[at])
            at += 1
        if text != word:
            raise EditRefused("Die Wörter lassen sich nicht eindeutig trennen.")
        if word != new:
            out.append((part, new))
    return out


def _build_edits(ops, slots, run, needle, replacement):
    """Byte edits for the stream and the operations they touch."""
    new_bytes: dict[int, bytes] = {}
    kerning: list[list[tuple[int, int]]] = []  # tokens whose kerning no longer applies
    for part, text in _segments(slots, run, needle, replacement):
        lo, hi, middle = _minimal_change([slots[i].char for i in part], text)
        changed = part[lo:hi]
        codec = slots[changed[0]].codec
        encoded = codec.encode(middle)  # raises before anything is touched
        if len(middle) == len(changed):
            new_bytes |= {i: codec.encode(c) for i, c in zip(changed, middle, strict=True)}
        else:
            new_bytes |= {i: b"" for i in changed}
            new_bytes[changed[0]] = encoded
            kerning.append([(slots[i].op, slots[i].token) for i in changed])
    return _strings(ops, slots, new_bytes, kerning)


def _strings(ops, slots, new_bytes: dict[int, bytes], kerning):
    touched = {(slots[i].op, slots[i].token) for i in new_bytes}
    edits = []
    for op_i, tok_i in touched:
        tok = ops[op_i].operands[tok_i]
        body = b"".join(
            new_bytes.get(i, tok.value[s.start : s.end])
            for i, s in enumerate(slots)
            if (s.op, s.token) == (op_i, tok_i)
        )
        edits.append((tok.start, tok.end, b"<" + body.hex().encode() + b">"))
    dropped = set()
    for group in kerning:
        for op_i in {o for o, _ in group}:
            toks = [t for o, t in group if o == op_i]
            dropped |= {(op_i, t) for t in range(min(toks), max(toks))}
    for op_i, t in dropped:
        tok = ops[op_i].operands[t]
        if tok.kind == "num":
            edits.append((tok.start, tok.end, b""))
    return edits, {o for o, _ in touched}


@dataclass(frozen=True, slots=True)
class Substitute:
    """A font the user agreed to, for characters the original font lacks."""

    resource: str
    font: pymupdf.Font
    name: str = fonts.PREFIX  # what its name inside the PDF starts with

    def encode(self, text: str) -> bytes:
        missing = [c for c in text if not self.font.has_glyph(ord(c))]
        if missing:
            raise EditRefused("Auch die Ersatzschrift hat kein Zeichen " + " ".join(missing))
        return b"".join(self.font.has_glyph(ord(c)).to_bytes(2) for c in text)


def _build_substitution(ops, slots, states, run, needle, replacement, substitute: Substitute):
    """Show the words that changed in another font; everything around them keeps its own."""
    edits, touched = [], set()
    for part, text in _segments(slots, run, needle, replacement):
        lo, hi, _ = _minimal_change([slots[i].char for i in part], text)
        while lo > 0 and not slots[part[lo - 1]].char.isspace():
            lo -= 1
        while hi < len(part) and not slots[part[hi]].char.isspace():
            hi += 1
        head, tail = (len("".join(slots[i].char for i in x)) for x in (part[:lo], part[hi:]))
        middle = text[head : len(text) - tail]
        changed, first = part[lo:hi], slots[part[lo]]
        op = ops[first.op]
        if {slots[i].op for i in changed} != {first.op} or op.operator not in ("Tj", "TJ"):
            raise EditRefused("Der Text ist zu stark zerlegt für eine Ersatzschrift.")
        if first.op in touched:
            raise EditRefused("Bitte nur ein Wort auf einmal mit Ersatzschrift ändern.")
        last = slots[changed[-1]]
        before, after = [], []
        for t, tok in enumerate(op.operands):
            raw = b"<" + tok.value.hex().encode() + b">" if tok.kind == "str" else tok.value
            if tok.kind not in ("str", "num"):
                continue
            if t < first.token:
                before.append(raw)
            elif t > last.token:
                after.append(raw)
            elif tok.kind == "str":
                if t == first.token:
                    before.append(b"<" + tok.value[: first.start].hex().encode() + b">")
                if t == last.token:
                    after.append(b"<" + tok.value[last.end :].hex().encode() + b">")
        state = states[first.op]
        edits.append((
            op.start, op.end,
            b"[%s] TJ /%s %s Tf <%s> Tj /%s %s Tf [%s] TJ" % (
                b" ".join(before), substitute.resource.encode(), state.size,
                substitute.encode(middle).hex().encode(), state.font.encode("latin-1"),
                state.size, b" ".join(after),
            ),
        ))  # fmt: skip
        touched.add(first.op)
    return edits, touched


# ------------------------------------------------------------------ verification
def _pixmap(page):
    return page.get_pixmap(dpi=VERIFY_DPI, alpha=False)


def _pixel_rect(rect, page, pix, margin=0):
    r = pymupdf.Rect(rect) * page.rotation_matrix * pymupdf.Matrix(VERIFY_DPI / 72, VERIFY_DPI / 72)
    return (
        max(0, math.floor(r.x0) - margin),
        max(0, math.floor(r.y0) - margin),
        min(pix.width, math.ceil(r.x1) + margin),
        min(pix.height, math.ceil(r.y1) + margin),
    )


def _diff_outside(a: pymupdf.Pixmap, b: pymupdf.Pixmap, masks) -> int:
    """Number of differing pixels outside the pixel rectangles in ``masks``."""
    if (a.width, a.height, a.n) != (b.width, b.height, b.n):
        return max(a.width * a.height, b.width * b.height)
    sa, sb, stride, n, bad = a.samples, b.samples, a.stride, a.n, 0
    for y in range(a.height):
        ra, rb = sa[y * stride : (y + 1) * stride], sb[y * stride : (y + 1) * stride]
        if ra == rb:
            continue
        ra, rb = bytearray(ra), bytearray(rb)
        for x0, y0, x1, y1 in masks:
            if y0 <= y < y1 and x1 > x0:
                blank = bytes((x1 - x0) * n)
                ra[x0 * n : x1 * n] = blank
                rb[x0 * n : x1 * n] = blank
        if ra != rb:
            bad += sum(ra[i : i + n] != rb[i : i + n] for i in range(0, len(ra), n))
    return bad


def _page_features(p: pymupdf.Page) -> tuple:
    return (
        p.rotation,
        tuple(p.rect),
        tuple(p.mediabox),
        [(link["kind"], tuple(link["from"]), link.get("uri")) for link in p.get_links()],
        [(a.type, tuple(a.rect)) for a in p.annots()],
        [(w.field_name, w.field_value) for w in p.widgets()],
        [(i["width"], i["height"], i["bbox"]) for i in p.get_image_info()],
        len(p.get_drawings()),
    )


def _features(doc: pymupdf.Document) -> dict:
    out = {
        "pages": doc.page_count,
        "toc": doc.get_toc(simple=True),
        "attachments": doc.embfile_names(),
        "metadata": {k: v for k, v in doc.metadata.items() if k not in ("modDate",)},
        "layers": sorted(v["name"] for v in doc.get_ocgs().values()),
    }
    for p in doc:
        out[f"p{p.number}"] = _page_features(p)
    return out


def _render_warnings(doc: pymupdf.Document, pno: int) -> set[str]:
    """MuPDF repairs broken syntax silently; its warnings are the only trace of that."""
    pymupdf.TOOLS.reset_mupdf_warnings()
    _pixmap(doc[pno])
    return set(pymupdf.TOOLS.mupdf_warnings().splitlines())


def _untouched_objects(before: pymupdf.Document, after: pymupdf.Document, allowed: set[int]):
    """Object-level proof: every original object except ``allowed`` is byte-identical."""
    for x in range(1, before.xref_length()):
        if x in allowed:
            continue
        if before.xref_object(x) != after.xref_object(x) or (
            before.xref_is_stream(x) and before.xref_stream_raw(x) != after.xref_stream_raw(x)
        ):
            raise EditRefused("Ein anderes PDF-Objekt würde verändert.")


def preflight(doc: pymupdf.Document, pno: int) -> None:
    if not doc.is_pdf or doc.needs_pass:
        raise EditRefused("Dokument ist nicht entsperrt oder kein PDF.")
    if doc.is_repaired:
        raise EditRefused("Die PDF-Datei ist beschädigt und wurde nur repariert geöffnet.")
    if not doc.permissions & pymupdf.PDF_PERM_MODIFY:
        raise EditRefused("Die Berechtigungen dieses PDFs erlauben keine Änderung.")
    if doc.get_sigflags() > 0:
        raise EditRefused("Das PDF enthält eine Signatur, die ungültig würde.")


_BLOCKED_BIDI = {"R", "AL", "AN"}


@dataclass(slots=True)
class _Snapshot:
    """What a page shows, independent of the document it came from."""

    glyphs: list[Glyph]
    features: tuple
    text: str
    pix: pymupdf.Pixmap

    @classmethod
    def of(cls, page: pymupdf.Page) -> _Snapshot:
        text = " ".join(page.get_text("text").split())
        return cls(glyphs(page), _page_features(page), text, _pixmap(page))


def verify(before_doc, after_doc, target: Target, replacement: str, background=None) -> list:
    """Raise :class:`EditRefused` unless the change is exactly the requested one."""
    if _features(before_doc) != _features(after_doc):
        raise _CHANGED_FEATURES
    bp, ap = before_doc[target.page], after_doc[target.page]
    for other_b, other_a in zip(before_doc, after_doc, strict=True):
        if other_b.number != target.page and other_b.read_contents() != other_a.read_contents():
            raise EditRefused("Eine andere Seite würde verändert.")
    return _verify_page(bp, _Snapshot.of(bp), _Snapshot.of(ap), target, replacement, background)


_CHANGED_FEATURES = EditRefused(
    "Links, Anmerkungen, Formulare oder andere Merkmale würden sich ändern."
)


def _verify_page(
    page: pymupdf.Page,
    before: _Snapshot,
    after: _Snapshot,
    target: Target,
    replacement: str,
    background: pymupdf.Pixmap | Callable[[], pymupdf.Pixmap] | None = None,
    font: str | None = None,
) -> list[pymupdf.Rect]:
    if before.features != after.features:
        raise _CHANGED_FEATURES
    bg, ag = before.glyphs, after.glyphs
    removed, added = Counter(bg) - Counter(ag), Counter(ag) - Counter(bg)
    ref = target.line[target.start]
    for g in [*removed, *added]:
        if g.dir != ref.dir or abs(_across(g) - _across(ref)) >= 0.6:
            raise EditRefused("Text ausserhalb der Zeile würde verändert.")
        if _along(g) < _along(ref) - 0.1:
            raise EditRefused("Text vor der Auswahl würde verändert.")

    line = [g for g in _line_of(ag, ref) if not g.char.isspace()]
    _check_line(target, replacement, line, font)
    _check_spaces(before.text, after.text, target.needle, replacement)
    bounds = pymupdf.Rect(0, 0, page.cropbox.width, page.cropbox.height)
    if any(not bounds.contains(pymupdf.Rect(g.bbox)) for g in added):
        raise EditRefused("Der Text würde über den Seitenrand hinausragen.")

    pb, pa = before.pix, after.pix
    masks = [_pixel_rect(_mask_rect(g), page, pb, MASK_MARGIN_PX) for g in [*removed, *added]]
    if stray := _diff_outside(pb, pa, masks):
        raise EditRefused(f"{stray} Bildpunkte ausserhalb des Textes würden sich ändern.")

    if background is not None:
        if callable(background):
            background = background()
        _check_ink_and_room(page, bg, pb, pa, background, removed, added)
    return [_mask_rect(g) for g in [*removed, *added]]


def _check_spaces(before: str, after: str, needle: str, replacement: str) -> None:
    """Words must not run together or fall apart: compare the text including its gaps."""
    old, new = " ".join(needle.split()), " ".join(replacement.split())
    at = before.find(old)
    while at >= 0:
        expected = f"{before[:at]}{new}{before[at + len(old) :]}"
        if " ".join(expected.split()) == after:
            return
        at = before.find(old, at + 1)
    raise EditRefused("Wortabstände würden sich verändern.")


def _check_line(
    target: Target, replacement: str, after: list[Glyph], font: str | None = None
) -> None:
    """The edited line must be prefix + replacement + suffix, with per-glyph style preserved.

    Comparing style *sets* is not enough: a bold run redrawn in regular would go unnoticed.
    """
    new, count = _squash(replacement), len(_squash(target.needle))
    prefix = target.line[: target.start]
    suffix = target.line[target.start + count :]
    expected = "".join(g.char for g in prefix) + new + "".join(g.char for g in suffix)
    if "".join(g.char for g in after) != expected:
        raise EditRefused("Der Text liesse sich nicht eindeutig ersetzen (Überschneidung).")
    cut = len(prefix) + len(new)
    same_glyphs = [g.style for g in prefix + suffix] == [
        g.style for g in after[: len(prefix)] + after[cut:]
    ]
    old_styles = {g.style[:-1] for g in target.line[target.start : target.start + count]}
    if font:  # the font the user agreed to, in the original size and colour
        used = {g.style[0] for g in after[len(prefix) : cut] if g.style[0].startswith(font)}
        old_styles |= {(name, *style[1:]) for style in old_styles for name in used}
    if not same_glyphs or any(g.style[:-1] not in old_styles for g in after[len(prefix) : cut]):
        raise EditRefused("Schrift oder Farbe würde sich ändern.")


def _mask_rect(g: Glyph) -> pymupdf.Rect:
    """Glyph box plus room for accents that rise above the font's nominal line box."""
    extra = 0.25 * g.style[1]
    r = pymupdf.Rect(g.bbox)
    return r + ((0, -extra, 0, extra) if abs(g.dir[0]) > abs(g.dir[1]) else (-extra, 0, extra, 0))


def _check_ink_and_room(page, before, pb, pa, background, removed, added) -> None:
    shown, plain = memoryview(pa.samples), memoryview(background.samples)
    for g in added:
        if g.char.isspace():
            continue
        if g.style[-1] == 0:  # the box that stands for a missing glyph
            raise FontUnsupported(f"Zeichen {g.char!r} fehlt in der Schrift.")
        x0, y0, x1, y1 = _pixel_rect(g.bbox, page, pa)
        rows = [
            slice(y * pa.stride + x0 * pa.n, y * pa.stride + x1 * pa.n) for y in range(y0, y1)
        ]  # fmt: skip
        if all(shown[row] == plain[row] for row in rows):
            raise FontUnsupported(
                f"Zeichen {g.char!r} wäre unsichtbar (fehlt in der Schrift oder ist verdeckt)."
            )
    # New glyphs may only occupy old glyph area or plain, single-colour background.
    old_area = pymupdf.Rect()
    for g in removed:
        old_area |= pymupdf.Rect(g.bbox)
    backdrops = [
        r
        for i in page.get_image_info()
        if (r := pymupdf.Rect(i["bbox"])).contains(old_area) and not old_area.is_empty
    ]
    gone = set(removed)
    others = [pymupdf.Rect(g.bbox) for g in before if g not in gone and not g.char.isspace()]
    old = [_pixel_rect(g.bbox, page, pb, 1) for g in removed]
    n, ground = background.n, background.samples
    for g in added:
        x0, y0, x1, y1 = _pixel_rect(g.bbox, page, background)
        near = [o for o in old if o[0] < x1 and o[2] > x0 and o[1] < y1 and o[3] > y0]
        # The font's line box overlaps neighbours in tight text; the glyph core must not.
        h = (y1 - y0) // 4 if g.dir[1] == 0 else 0
        w = (x1 - x0) // 4 if g.dir[1] != 0 else 0
        y0, y1, x0, x1 = y0 + h, y1 - h, x0 + w, x1 - w
        colours = set()
        for y in range(y0, y1):
            for x in range(x0, x1):
                if not any(a <= x < c and b <= y < d for a, b, c, d in near):
                    at = y * background.stride + x * n
                    colours.add(ground[at : at + n])
        # Text already sitting on a picture may keep using that picture as its background.
        box = pymupdf.Rect(g.bbox)
        on_picture = any(r.contains(box) for r in backdrops) and not any(
            r.intersects(box) for r in others
        )
        if len(colours) > 1 and not on_picture:
            raise EditRefused("Nicht genug Platz: der neue Text würde andere Inhalte überlagern.")


# ------------------------------------------------------------------ entry points
def edit_text(
    doc: pymupdf.Document,
    pno: int,
    needle: str,
    replacement: str,
    *,
    occurrence: int = 0,
    near: tuple[float, float] | None = None,
    substitute: Substitute | None = None,
) -> list[pymupdf.Rect]:
    """Change the text in the open document and verify the page.

    Raises :class:`EditRefused` or :class:`FontUnsupported`; the caller must then drop the
    document's unsaved state.
    """
    if "\n" in replacement:
        raise EditRefused("Mehrzeiliger Ersatztext wird nicht unterstützt.")
    if any(unicodedata.bidirectional(c) in _BLOCKED_BIDI for c in needle + replacement):
        raise EditRefused("Rechts-nach-links-Text wird nicht unterstützt.")
    page = doc[pno]
    target = locate(page, needle, occurrence, near)
    if target.line[target.start].style[6] != 0:
        raise EditRefused("Vertikaler Schriftsatz wird nicht unterstützt.")
    content = PageContent.load(doc, pno)
    stream = content.base_stream()
    try:
        ops = list(operations(stream))
    except ContentStreamError as exc:
        raise EditRefused("Der Seiteninhalt lässt sich nicht sicher lesen.") from exc
    slots, states = _slots(doc, page, ops)
    runs = _candidates(slots, needle)
    if not runs:
        raise EditRefused(
            "Dieser Text liegt in einer nicht bearbeitbaren Struktur "
            "(Formularobjekt, Sonderschrift oder gemischte Schriften)."
        )
    if len(runs) > 1:
        runs = _nearest(doc, pno, slots, runs, target.origin)
    known = _render_warnings(doc, pno)
    before = _Snapshot.of(page)
    x = doc.get_new_xref()
    doc.update_object(x, "<<>>")

    def show(new_stream: bytes) -> pymupdf.Page:
        doc.update_stream(x, new_stream)
        content.base = [x]
        content.store()
        return doc[pno]

    reason: Exception = EditRefused("Keine passende Textstelle.")
    for run in runs:
        try:
            if substitute:
                edits, touched = _build_substitution(
                    ops, slots, states, run, needle, replacement, substitute
                )
            else:
                edits, touched = _build_edits(ops, slots, run, needle, replacement)
            if not edits:
                raise EditRefused("Der Text ist unverändert.")
            new_stream = splice(stream, edits)
            after = _Snapshot.of(show(new_stream))
            if _render_warnings(doc, pno) - known:
                raise EditRefused("Der geänderte Seiteninhalt wäre fehlerhaft.")

            def background(touched=touched) -> pymupdf.Pixmap:
                hide = [(ops[o].start, ops[o].start, b" 3 Tr ") for o in touched]
                hide += [(ops[o].end, ops[o].end, b" %d Tr " % states[o].mode) for o in touched]
                show(splice(stream, hide))
                if _render_warnings(doc, pno) - known:
                    raise EditRefused("Der geänderte Seiteninhalt wäre fehlerhaft.")
                return _pixmap(doc[pno])

            font = substitute.name if substitute else None
            rects = _verify_page(page, before, after, target, replacement, background, font)
        except (EditRefused, FontUnsupported) as exc:
            reason = exc
        else:
            show(new_stream)
            return rects
    raise reason


def replace_text(
    source: bytes, pno: int, needle: str, replacement: str, occurrence: int = 0
) -> EditResult:
    """Return new PDF bytes, or raise :class:`EditRefused`. ``source`` is never modified."""
    doc, edited = pymupdf.open("pdf", source), pymupdf.open("pdf", source)
    preflight(doc, pno)
    try:
        edit_text(edited, pno, needle, replacement, occurrence=occurrence)
    except FontUnsupported as exc:
        raise EditRefused(str(exc)) from exc
    _untouched_objects(doc, edited, {doc.page_xref(pno)})
    data = edited.tobytes(garbage=1, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
    target = locate(doc[pno], needle, occurrence)
    rects = verify(doc, pymupdf.open("pdf", data), target, replacement)
    return EditResult(data, changed_rects=rects)
