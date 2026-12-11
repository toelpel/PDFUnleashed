"""Where every character of a page comes from in its content stream, and where it ends up.

A small interpreter for the text operators. Nothing it says is trusted blindly: before anything
is changed, its positions are compared with what MuPDF really draws.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace

import pymupdf

from pdfunleashed.domain.geometry import Matrix

from . import symbols
from .content_stream import Operation, operations, splice
from .font_codec import FontCodec, FontUnsupported
from .objects import PageContent, pdf_to_page

IDENTITY = Matrix()
_COLOUR = {"g", "rg", "k", "cs", "sc", "scn", "G", "RG", "K", "CS", "SC", "SCN"}


@dataclass(frozen=True, slots=True)
class State:
    """What the stream has set when a text is shown."""

    ctm: Matrix = IDENTITY
    font: str = ""
    size: float = 0.0
    spacing: float = 0.0  # Tc
    words: float = 0.0  # Tw
    scale: float = 1.0  # Tz / 100
    rise: float = 0.0
    mode: int = 0
    leading: float = 0.0
    fill: bytes = b"0 g"  # the operators that set the colour, exactly as they were
    stroke: bytes = b"0 G"
    gs: tuple[bytes, ...] = ()


@dataclass(frozen=True, slots=True)
class Style:
    """How a character looks, independent of where it is."""

    font: str
    size: float
    scale: float
    mode: int
    fill: bytes
    stroke: bytes
    gs: tuple[bytes, ...]
    linear: tuple[float, float, float, float]  # text space -> page space, without the size

    @property
    def stretch(self) -> float:
        """Page points along the line per unit of text space."""
        return math.hypot(self.linear[0], self.linear[1])

    @property
    def points(self) -> float:
        """The size as it is seen."""
        return self.size * math.hypot(self.linear[2], self.linear[3])


@dataclass(slots=True, eq=False)
class Slot:
    """One character code."""

    op: int
    token: int
    start: int
    end: int
    char: str
    code: bytes
    style: Style
    x: float  # origin in page space
    y: float
    width: float  # of the glyph alone, along the line, in page points
    shift: float  # what TJ needs to make up for it when it is taken out
    layers: list[Slot] = field(default_factory=list)  # of an emoji: what lies on top of it


@dataclass(frozen=True, slots=True)
class Place:
    """The state in front of a text-showing operator."""

    state: State
    line: Matrix  # text line matrix
    along: float  # how far the text has moved on from its start


class TextModel:
    def __init__(self, doc: pymupdf.Document, pno: int):
        self.doc, self.pno = doc, pno
        self.page = doc[pno]
        self.content = PageContent.load(doc, pno)
        self.stream = self.content.base_stream()
        self.ops: list[Operation] = list(operations(self.stream))
        self.to_page = pdf_to_page(self.page)
        self.slots: list[Slot] = []
        self.places: dict[int, Place] = {}
        self.codecs: dict[str, FontCodec | None] = {}
        self._fonts = {f[4]: f[0] for f in self.page.get_fonts(full=True) if f[6] == 0}
        self._plain = self._states_change_nothing()
        self._run()
        self._join_emoji()

    def _states_change_nothing(self) -> bool:
        """Word sets full opacity again and again; that is no difference between two texts."""
        names = set()
        for op in self.ops:
            if op.operator == "gs" and op.operands:
                names.add(op.operands[0].value.decode("latin-1"))
        if not names:
            return True
        doc, owner, path = self.doc, self.page.xref, "Resources"
        for key in ("", "/ExtGState"):
            path = (path + key).lstrip("/")
            kind, value = doc.xref_get_key(owner, path)
            if kind == "xref":
                owner, path = int(value.split()[0]), ""
        for name in names:
            kind, value = doc.xref_get_key(owner, f"{path}/{name}".lstrip("/"))
            if kind == "xref":
                value = doc.xref_object(int(value.split()[0]), compressed=True)
            rest = re.sub(
                r"/Type\s*/ExtGState|/(CA|ca)\s+1(\.0*)?(?![\d.])|/BM\s*/Normal", "", value
            )
            if kind not in ("xref", "dict") or "".join(rest.split()).strip("<>"):
                return False
        return True

    def _join_emoji(self) -> None:
        """Make one character of the layers of an emoji."""
        for s in self.slots:
            # Some programs draw it in colour without saying so in the text.
            codec = self.codec(s.style.font)
            ours = s.style.font.startswith(symbols.PREFIX)  # we have said so
            if codec and not codec.base_font and not ours:
                s.char = symbols.shown(s.char) or s.char
        known = symbols.on_page(self.page)
        if not known:
            return
        bases: dict[tuple[float, float], Slot] = {}
        out = []
        for s in self.slots:
            spot = None
            if s.char.isspace() or s.char == "�":
                spot = symbols.spot(known, s.x, s.y)
            if spot is None:
                out.append(s)
            elif spot in bases:
                bases[spot].layers.append(s)
            else:
                s.char = known[spot]
                bases[spot] = s
                out.append(s)
        self.slots = out

    def codec(self, name: str) -> FontCodec | None:
        if name not in self.codecs:
            try:
                self.codecs[name] = FontCodec(self.doc, self._fonts[name])
            except FontUnsupported, KeyError, RuntimeError, ValueError:
                self.codecs[name] = None
        return self.codecs[name]

    # ------------------------------------------------------------ reading the stream
    def _run(self) -> None:
        state, stack = State(), []
        line, along = IDENTITY, 0.0  # along is None where it cannot be known
        for i, op in enumerate(self.ops):
            name, args = op.operator, op.operands
            n = [float(t.value) for t in args if t.kind == "num"]
            raw = self.stream[op.start : op.end]
            match name:
                case "q":
                    stack.append(state)
                case "Q":
                    state = stack.pop() if stack else state
                case "cm" if len(n) == 6:
                    state = replace(state, ctm=Matrix(*n).then(state.ctm))
                case "BT":
                    line, along = IDENTITY, 0.0
                case "Tf" if len(args) == 2 and n:
                    state = replace(state, font=args[0].value.decode("latin-1"), size=n[0])
                case "Tc" if n:
                    state = replace(state, spacing=n[0])
                case "Tw" if n:
                    state = replace(state, words=n[0])
                case "Tz" if n:
                    state = replace(state, scale=n[0] / 100)
                case "Ts" if n:
                    state = replace(state, rise=n[0])
                case "Tr" if n:
                    state = replace(state, mode=int(n[0]))
                case "TL" if n:
                    state = replace(state, leading=n[0])
                case "Td" | "TD" if len(n) == 2:
                    if name == "TD":
                        state = replace(state, leading=-n[1])
                    line, along = Matrix(1, 0, 0, 1, *n).then(line), 0.0
                case "Tm" if len(n) == 6:
                    line, along = Matrix(*n), 0.0
                case "T*":
                    line, along = Matrix(1, 0, 0, 1, 0, -state.leading).then(line), 0.0
                case "gs" if args and not self._plain:
                    # Word sets the same one again and again.
                    rest = [g for g in state.gs if g != args[0].value]
                    state = replace(state, gs=(*rest, args[0].value))
                case "Tj" | "TJ" | "'" | '"':
                    before = line, along
                    if name in ("'", '"'):
                        line, along = Matrix(1, 0, 0, 1, 0, -state.leading).then(line), 0.0
                        if name == '"' and len(n) == 2:
                            state = replace(state, words=n[0], spacing=n[1])
                    if before[1] is not None:
                        self.places[i] = Place(state, *before)
                    along = self._show(i, op, state, line, along)
                case _ if name in _COLOUR:
                    state = _coloured(state, name, raw)

    def _show(self, i: int, op: Operation, state: State, line: Matrix, along: float | None):
        codec = self.codec(state.font)
        if codec is None or along is None or not state.size:
            return None
        page = line.then(state.ctm).then(self.to_page)
        style = Style(
            state.font, state.size, state.scale, state.mode, state.fill, state.stroke, state.gs,
            tuple(round(v, 5) for v in (page.a, page.b, page.c, page.d)),
        )  # fmt: skip
        for t, tok in enumerate(op.operands):
            if tok.kind == "num" and op.operator == "TJ":
                along -= float(tok.value) / 1000 * state.size * state.scale
            elif tok.kind == "str":
                try:
                    codes = codec.decode(tok.value)
                except FontUnsupported:
                    return None
                for a, b, char in codes:
                    width = codec.width(tok.value[a:b])
                    if width is None:
                        return None
                    extra = state.spacing
                    if b - a == 1 and tok.value[a] == 32:
                        extra += state.words
                    x, y = page.apply(along, state.rise)
                    w = width * state.size
                    self.slots.append(Slot(
                        i, t, a, b, char, tok.value[a:b], style, x, y,
                        w * state.scale * style.stretch, -(w + extra) / state.size * 1000,
                    ))  # fmt: skip
                    along += (w + extra) * state.scale
        return along

    # ------------------------------------------------------------ writing it again
    def rewrite(self, gone: set[int], new: dict[int, bytes]) -> bytes:
        """The stream without some slots (by ``id``) and with bytes put in front of operators."""
        by_op: dict[int, dict[int, list[Slot]]] = {}
        for slot in self.slots:
            if id(slot) in gone:
                for s in (slot, *slot.layers):
                    by_op.setdefault(s.op, {}).setdefault(s.token, []).append(s)
        edits = []
        for i in by_op.keys() | new.keys():
            op = self.ops[i]
            data = new.get(i, b"")
            if i in by_op:
                data += self._without(op, by_op[i])
                edits.append((op.start, op.end, data))
            else:
                edits.append((op.start, op.start, data))
        return splice(self.stream, edits)

    def _without(self, op: Operation, gone: dict[int, list[Slot]]) -> bytes:
        parts: list[bytes | float] = []

        def move(by: float) -> None:
            if parts and isinstance(parts[-1], float):
                parts[-1] += by
            else:
                parts.append(float(by))

        for t, tok in enumerate(op.operands):
            if tok.kind == "num" and op.operator == "TJ":
                move(float(tok.value))
            elif tok.kind == "str":
                at = 0
                for slot in gone.get(t, ()):
                    if slot.start > at:
                        parts.append(tok.value[at : slot.start])
                    move(slot.shift)
                    at = slot.end
                if at < len(tok.value):
                    parts.append(tok.value[at:])
        head = b""
        if op.operator == "'":
            head = b"T* "
        elif op.operator == '"':
            words, spacing = (t.value for t in op.operands if t.kind == "num")
            head = words + b" Tw " + spacing + b" Tc T* "
        return head + array(parts)

    def emit(self, at: int, glyphs: list[Glyph]) -> bytes:
        """Operators that draw the glyphs, for the place in front of operator ``at``."""
        place = self.places[at]
        state = place.state
        to_text = self.to_page.inverted().then(state.ctm.inverted())
        out = [b" 0 Tc 0 Tw 0 Ts"]
        current = Style(
            state.font, state.size, state.scale, state.mode, state.fill, state.stroke, state.gs,
            (0, 0, 0, 0),
        )  # fmt: skip
        was = current
        i = 0
        while i < len(glyphs):
            first = glyphs[i]
            style, j = first.style, i
            while j < len(glyphs) and glyphs[j].style == style and glyphs[j].line == first.line:
                j += 1
            out += _switch(current, style)
            current = style
            m = Matrix(*style.linear, first.x, first.y).then(to_text)
            out.append(_numbers(m) + b" Tm")
            parts: list[bytes | float] = []
            reached = 0.0  # in text space
            for g in glyphs[i:j]:
                wanted = math.dist((g.x, g.y), (first.x, first.y)) / style.stretch
                if abs(wanted - reached) > 0.0005 * style.size:
                    parts.append(-(wanted - reached) / (style.size * style.scale) * 1000)
                    reached = wanted
                parts.append(g.code)
                reached += g.width * style.size * style.scale
            out.append(array(parts))
            i = j
        out += _switch(current, was)
        out.append(_numbers(state.spacing) + b" Tc " + _numbers(state.words) + b" Tw "
                   + _numbers(state.rise) + b" Ts")  # fmt: skip
        out.append(_numbers(place.line) + b" Tm")
        if abs(place.along) > 1e-6:
            out.append(array([-place.along / (state.size * state.scale) * 1000]))
        return b"\n".join(out) + b"\n"


@dataclass(slots=True, eq=False)
class Glyph:
    """A character that is to be drawn."""

    char: str
    code: bytes
    style: Style
    x: float
    y: float
    width: float  # glyph width as a share of the font size
    line: int = 0  # glyphs of one line follow one another


def _coloured(state: State, name: str, raw: bytes) -> State:
    key = "fill" if name.islower() else "stroke"
    raw = b" ".join(raw.split())
    if name.lower() in ("sc", "scn"):
        # The colour space set before still counts.
        raw = getattr(state, key).split(b"\n")[0] + b"\n" + raw
    return replace(state, **{key: raw})


def _switch(old: Style, new: Style) -> list[bytes]:
    out = []
    if (old.font, old.size) != (new.font, new.size):
        out.append(b"/" + new.font.encode("latin-1") + b" " + _numbers(new.size) + b" Tf")
    if old.scale != new.scale:
        out.append(_numbers(new.scale * 100) + b" Tz")
    if old.mode != new.mode:
        out.append(b"%d Tr" % new.mode)
    if old.fill != new.fill:
        out.append(new.fill)
    if old.stroke != new.stroke:
        out.append(new.stroke)
    return out


def _numbers(values: Matrix | float) -> bytes:
    if isinstance(values, Matrix):
        values = (values.a, values.b, values.c, values.d, values.e, values.f)
    else:
        values = (values,)
    return b" ".join((f"{v:.5f}".rstrip("0").rstrip(".") or "0").encode() for v in values)


def array(parts: list[bytes | float]) -> bytes:
    body = b" ".join(
        _numbers(p) if isinstance(p, float) else b"<" + p.hex().encode() + b">" for p in parts
    )
    return b"[" + body + b"] TJ"
