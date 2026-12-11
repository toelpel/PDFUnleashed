"""Rewrite or move whole paragraphs and sections.

The text is read as MuPDF shows it, so this works whatever the file looks like inside. Real text
is taken out, never covered: from the content stream where its place there is certain, otherwise
by MuPDF's own removal. Either way the page is compared with how it was before.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
from statistics import median

import pymupdf

from . import fonts, symbols
from .content_stream import ContentStreamError
from .errors import PdfError
from .objects import BASELINE, LINE_HEIGHT, PageContent
from .resources import PageState, set_resource
from .text_edit import EditRefused, _page_features, _pixel_rect, _pixmap, _render_warnings
from .text_flow import (
    TOLERANCE,
    Block,
    Char,
    Layout,
    Line,
    NoBlock,
    _alignment,
    _area,
    _direction,
    _joints,
    _moved,
    _Trace,
    _verify,
    _View,
)
from .text_model import TextModel

MANY = 12_000  # characters; then nobody waits for paragraphs to be found
_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP


@dataclass(slots=True)
class Section:
    lines: list[Line]  # as the page is seen
    origins: list[tuple[float, float, bool]]  # of the characters in page space; whether it is blank
    strips: list[pymupdf.Rect]  # in page space, through the middle of the lines
    areas: list[pymupdf.Rect]  # in page space
    others: list[pymupdf.Rect]  # lines that stay, as the page is seen
    text: str
    obj: dict  # without its text


# ------------------------------------------------------------------ reading
def _pieces(page: pymupdf.Page) -> list[dict]:
    """Visible pieces of lines with their characters, without those of our own objects."""
    content = PageContent.load(page.parent, page.number)
    own = [
        pymupdf.Rect(content.to_page(o).apply_rect(o["box"]))
        for o in content.objects if o["type"] == "text"
    ]  # fmt: skip
    hidden = {
        (round(c[2][0]), round(c[2][1]))
        for span in page.get_texttrace() if span["type"] == 3 for c in span["chars"]
    }  # fmt: skip
    out = []
    blocks = page.get_text("rawdict", flags=_FLAGS)["blocks"]
    symbols.mend(page, [
        span["chars"] for b in blocks for ln in b.get("lines", ()) for span in ln["spans"]
    ])  # fmt: skip
    for block in blocks:
        for line in block.get("lines", ()):
            chars = [
                (c["c"], pymupdf.Point(c["origin"]), pymupdf.Rect(c["bbox"]), span)
                for span in line["spans"] for c in _whole(span["chars"])
                if tuple(round(v) for v in c["origin"]) not in hidden
            ]  # fmt: skip
            if not any(c[0].strip() for c in chars):
                continue
            rect = pymupdf.Rect()
            for c in chars:
                rect |= c[2]
            middle = (rect.tl + rect.br) / 2
            if not any(r.contains(middle) for r in own):
                out.append({"dir": line["dir"], "chars": chars, "rect": rect,
                            "block": block["number"]})  # fmt: skip
    return out


def _whole(chars: list[dict]) -> list[dict]:
    """An emoji of several codes is one character; nothing remains of the others."""
    text = "".join(c["c"] for c in chars)
    if len(text) != len(chars) or len(parts := symbols.split(text)) == len(text):
        return chars
    out, at = list(chars), 0
    for part in parts:
        if len(part) > 1:
            out[at] = out[at] | {"c": part}
            for n in range(at + 1, at + len(part)):
                out[n] = out[n] | {"c": ""}
        at += len(part)
    return out


def read(doc: pymupdf.Document, pno: int, rect: list[float]) -> Section:
    page, area = doc[pno], pymupdf.Rect(rect)
    turn = page.rotation_matrix
    level = pymupdf.Matrix(turn.a, turn.b, turn.c, turn.d, 0, 0)
    flat, slanted, others = [], False, []
    for piece in _pieces(page):
        d = pymupdf.Point(piece["dir"]) * level
        inside = area.contains((piece["rect"].tl + piece["rect"].br) / 2)
        if inside and d.x > 0.9999:
            flat.append(piece)
        else:
            others.append(piece["rect"] * turn)
            slanted |= inside
    if not flat:
        raise NoBlock(
            "Nur waagrechter Text lässt sich frei umschreiben."
            if slanted else "Hier ist kein Text, der sich bearbeiten lässt."
        )  # fmt: skip
    if any(c == symbols.UNKNOWN for p in flat for c, *_ in p["chars"]):
        raise EditRefused("Hier steht ein Emoji, das sich nicht sicher erkennen lässt.")
    lines = _lines(flat, turn)
    sizes = Counter()
    for piece in flat:
        for c, _, _, span in piece["chars"]:
            sizes[round(span["size"], 1), span["font"], span["flags"], span["color"]] += bool(
                c.strip() and not symbols.is_emoji(c)
            )
    size, font, flags, colour = sizes.most_common(1)[0][0]
    family, bold, italic = fonts.describe(fonts.similar(font, flags))
    text, align = _joined(lines)
    left, right = min(ln.left for ln in lines), max(ln.right for ln in lines)
    # The other font may be a little wider: lines should not break elsewhere only for that.
    code = fonts.font_code(family, bold, italic)
    wide = max(fonts.length(code, ln.text, size) + 1 for ln in lines)
    width = max(right - left, min(wide, 1.08 * (right - left)))
    steps = [b.v - a.v for a, b in pairwise(lines) if b.v - a.v < 2 * size]
    top = lines[0].v - BASELINE * size
    strips = []
    for piece in flat:
        r = piece["rect"]
        h, w = 0.45 * r.height, 0.45 * r.width
        small = min(r.width, r.height) * 0.1
        if abs(piece["dir"][0]) > 0.5:
            strips.append(pymupdf.Rect(r.x0 + small, r.y0 + h, r.x1 - small, r.y1 - h))
        else:
            strips.append(pymupdf.Rect(r.x0 + w, r.y0 + small, r.x1 - w, r.y1 - small))
    return Section(
        lines, [(o.x, o.y, not c.strip()) for p in flat for c, o, _, _ in p["chars"]],
        strips, [p["rect"] for p in flat], others, text,
        {
            "type": "text", "family": family, "bold": bold, "italic": italic, "size": size,
            "color": f"#{colour:06x}", "align": align, "box": [left, top, left + width, top + size],
            "leading": round(median(steps) / size, 3) if steps else LINE_HEIGHT,
        },
    )  # fmt: skip


def _lines(pieces: list[dict], turn: pymupdf.Matrix) -> list[Line]:
    """Pieces on one height are one line, unless they stand side by side like columns."""
    found = []
    for piece in pieces:
        chars = []
        for c, _origin, box, _ in piece["chars"]:
            if not c:
                continue
            box = box * turn
            if chars and box.x0 - chars[-1].end > 2:
                # MuPDF takes the layers of an emoji for spaces and does not add another one.
                near = symbols.is_emoji(c) or symbols.is_emoji(chars[-1].text)
                if near and not c.isspace() and not chars[-1].text.isspace():
                    chars.append(Char(" ", None, chars[-1].end, box.x0))
            chars.append(Char(c, None, box.x0, box.x1))
        v = (piece["chars"][0][1] * turn).y
        size = Counter(round(c[3]["size"], 1) for c in piece["chars"]).most_common(1)[0][0]
        found.append(Line([], v, size, chars))
    rows: list[list[Line]] = []
    for line in sorted(found, key=lambda ln: ln.v):
        if rows and line.v - rows[-1][0].v < 0.4 * min(line.size, rows[-1][0].size):
            rows[-1].append(line)
        else:
            rows.append([line])
    out = []
    for row in rows:
        row.sort(key=lambda ln: ln.left)
        line = max(row, key=lambda ln: len(ln.chars))
        chars: list[Char] = []
        for part in row:
            if chars:
                mark = sum(not c.text.isspace() for c in chars) <= 3  # a bullet or a number
                gap = part.left - chars[-1].end
                if gap > 2.5 * line.size and not mark:
                    raise EditRefused(
                        "Hier steht Text nebeneinander (Spalten oder eine Tabelle). "
                        "Bitte nur eine Spalte aufziehen."
                    )
                if not chars[-1].text.isspace() and not part.chars[0].text.isspace() and (
                    gap > 0.15 * line.size
                ):  # fmt: skip
                    chars.append(Char(" ", None, chars[-1].end, part.left))
            chars += part.chars
        while chars[0].text.isspace():
            chars.pop(0)
        while chars[-1].text.isspace():
            chars.pop()
        out.append(Line([], line.v, line.size, chars))
    return out


def _joined(lines: list[Line]) -> tuple[str, str]:
    """The text with lines that only broke for lack of room put together, and its alignment."""
    blocks: list[list[Line]] = [[lines[0]]]
    lead = median([b.v - a.v for a, b in pairwise(lines)] or [0])
    for a, b in pairwise(lines):
        step, size = b.v - a.v, max(a.size, b.size)
        usual = min(lead, 1.6 * size)
        if step > usual + 0.35 * size or not 0.88 <= a.size / b.size <= 1.14:
            blocks.append([b])
        else:
            blocks[-1].append(b)
    out, align = "", "left"
    for n, block in enumerate(blocks):
        size = block[0].size
        left, right = min(ln.left for ln in block), max(ln.right for ln in block)
        how = _alignment(block, size)
        if len(block) > 1 and how in ("center", "right"):
            align = how
        if n:
            gap = block[0].v - blocks[n - 1][-1].v
            out += "\n\n" if gap > 1.6 * max(size, blocks[n - 1][-1].size) else "\n"
        for i, line in enumerate(block):
            out += line.text
            if i < len(block) - 1:
                joint = _joints(block, how, left, right, size)[i]
                if joint == "­":  # a hyphen only for the end of the line
                    out, joint = out[:-1], ""
                out += joint
    return re.sub(" {2,}", " ", out.replace("­", "").replace("�", "")), align


def describe(doc: pymupdf.Document, pno: int, rect: list[float]) -> dict:
    """The text in a part of the page, for rewriting it freely."""
    found = read(doc, pno, rect)
    area = pymupdf.Rect()
    for r in found.areas:
        area |= r
    return {
        "text": found.text, "rect": [round(v, 2) for v in area], "lines": len(found.lines),
        "style": {k: found.obj[k] for k in ("family", "bold", "italic", "size", "color")},
    }  # fmt: skip


def paragraphs(doc: pymupdf.Document, pno: int) -> list[list[float]]:
    """Rectangles of the paragraphs, in page space."""
    page = doc[pno]
    pieces = _pieces(page)
    if sum(len(p["chars"]) for p in pieces) > MANY:
        return []
    out: list[pymupdf.Rect] = []
    try:
        model = TextModel(doc, pno)
        seen: set[tuple[float, float]] = set()
        for slot in model.slots:
            if slot.style.mode == 3 or slot.char.isspace() or slot.style.points <= 0.5:
                continue
            way = _direction(slot.style)
            if way in seen:
                continue
            seen.add(way)
            out += _blocks_of(Layout(model, slot.x, slot.y))
    except ContentStreamError, EditRefused, ValueError, ZeroDivisionError:
        out = []
    # What the model cannot see is grouped as MuPDF does.
    rest: dict[int, pymupdf.Rect] = {}
    for piece in pieces:
        middle = (piece["rect"].tl + piece["rect"].br) / 2
        if not any(r.contains(middle) for r in out):
            rest[piece["block"]] = rest.get(piece["block"], pymupdf.Rect()) | piece["rect"]
    return [[round(v, 2) for v in r] for r in (*out, *rest.values())]


def _blocks_of(layout: Layout) -> list[pymupdf.Rect]:
    rest, out = list(layout.lines), []
    while rest:
        layout.near = rest[0].slots[0]
        block: Block = layout.block()
        box = pymupdf.Rect()
        for ln in block.lines:
            box |= _area(layout, ln.left, ln.right, ln.v, ln.size)
        out.append(box)
        rest = [ln for ln in rest if ln not in block.lines and ln is not rest[0]]
    return out


# ------------------------------------------------------------------ rewriting
def rewrite(doc: pymupdf.Document, pno: int, rect, old: str, text: str) -> dict:
    """Take real text out of the page and write new text there, as an object of our own."""
    found = read(doc, pno, rect)
    if found.text != old:
        raise PdfError("stale", "Der Text hat sich inzwischen geändert. Bitte neu öffnen.")
    marks = _remove(doc, pno, found)
    if not text.strip():
        return {"made": [], "over": False, "marks": marks}
    return {**_put(doc, pno, found, text), "marks": marks}


def _remove(doc, pno, found: Section) -> bool:
    """Take the text out; whether links or comments lie where it was."""
    state = PageState(doc, pno)
    streams = doc.xref_get_key(doc.page_xref(pno), "Contents")[1]
    try:
        _take_out(doc, pno, found, _without)
    except EditRefused, ContentStreamError:
        state.restore()
        if doc.xref_get_key(doc.page_xref(pno), "Contents")[1] != streams:
            raise
        _take_out(doc, pno, found, _redacted)
    return any(
        _meets(ln["from"], r) for ln in doc[pno].get_links() for r in found.areas
    ) or any(_meets(a.rect, r) for a in doc[pno].annots() for r in found.areas)  # fmt: skip


def _put(doc, pno, found: Section, text: str) -> dict:
    content = PageContent.load(doc, pno)
    made = content.put({**found.obj, "text": text.rstrip()})
    content.store()
    page, box = doc[pno], pymupdf.Rect(made["box"])
    if box.y1 > page.rect.height or box.x1 > page.rect.width + 1:
        raise EditRefused("Der Text würde über den Seitenrand hinausragen.")
    core = pymupdf.Rect(box.x0 + 1, box.y0, box.x1 - 1, box.y1 - 0.4 * made["size"])
    over = any(_meets(core, (r.x0, r.y0 + 0.2 * r.height, r.x1, r.y1 - 0.2 * r.height))
               for r in found.others)  # fmt: skip
    return {"made": [made["id"]], "over": over}


def _meets(a, b) -> bool:
    return not (pymupdf.Rect(a) & pymupdf.Rect(b)).is_empty


def _take_out(doc, pno, found: Section, how) -> None:
    """Remove the characters and prove that nothing else changed."""
    page = doc[pno]
    trace, features, pix = _Trace(page), _page_features(page), _pixmap(page)
    known = _render_warnings(doc, pno)
    del page  # what MuPDF remembers about it would be out of date
    how(doc, pno, found)
    page = doc[pno]
    if _render_warnings(doc, pno) - known:
        raise EditRefused("Der geänderte Seiteninhalt wäre fehlerhaft.")
    if _page_features(page) != features:
        raise EditRefused("Links, Anmerkungen oder andere Merkmale würden sich ändern.")
    gone = set()
    for x, y, blank in found.origins:
        hits = [n for n, _ in trace.near(x, y, 0.2)]
        if not hits and not blank:
            raise EditRefused("Dieser Text lässt sich nicht sicher zuordnen.")
        gone.update(hits)
    after = _Trace(page)
    for x, y, blank in found.origins:
        if not blank and any(True for _ in after.near(x, y, 0.05)):
            raise EditRefused("Dieser Text lässt sich nicht vollständig entfernen.")
    used: set[int] = set()
    for n, g in enumerate(trace.glyphs):
        if n in gone or not chr(max(0, g[0])).strip():
            continue
        twin = next(
            (
                m for m, t in after.near(g[2], g[3], 0.1)
                if m not in used and (t[0], t[4], t[7]) == (g[0], g[4], g[7])
            ), None,
        )  # fmt: skip
        if twin is None:
            raise EditRefused("Anderer Text der Seite würde sich verändern.")
        used.add(twin)
    shown = _pixmap(page)
    masks = [_pixel_rect(r + (-3, -2, 3, 2), page, shown, 2) for r in found.areas]  # noqa: RUF005
    from .page_edit import strays

    if strays(pix, shown, masks, TOLERANCE):
        raise EditRefused("Andere Inhalte der Seite würden sich verändern.")


def _without(doc, pno, found: Section) -> None:
    """Take the characters out of the content stream."""
    model = TextModel(doc, pno)
    grid: dict[tuple[int, int], list] = {}
    for slot in model.slots:
        if slot.style.mode != 3:
            grid.setdefault((round(slot.x), round(slot.y)), []).append(slot)
    ids: set[int] = set()
    for x, y, blank in found.origins:
        hits = [
            s
            for i in (-1, 0, 1) for j in (-1, 0, 1) for s in grid.get((round(x) + i, round(y) + j), ())
            if abs(s.x - x) < 0.2 and abs(s.y - y) < 0.2
        ]  # fmt: skip
        if not hits and not blank:
            raise EditRefused("Dieser Text lässt sich nicht sicher zuordnen.")
        ids.update(id(s) for s in hits)
    content = PageContent.load(doc, pno)
    content.set_base(model.rewrite(ids, {}))
    content.store()


def _redacted(doc, pno, found: Section) -> None:
    """Let MuPDF take the characters out, also from places our model cannot read."""
    page = doc[pno]
    xref = page.xref
    if any(a.type[0] == pymupdf.PDF_ANNOT_REDACT for a in page.annots()):
        raise EditRefused("Bitte zuerst die Markierungen zum Schwärzen anwenden oder entfernen.")
    content = PageContent.load(doc, pno)
    ours = [
        (category, name, ref)
        for category in ("Font", "XObject", "ExtGState")
        for name, ref in _entries(doc, xref, category) if name.startswith("PS")
    ]  # fmt: skip
    kind, annots = doc.xref_get_key(xref, "Annots")
    doc.xref_set_key(xref, "Contents", f"[{' '.join(f'{x} 0 R' for x in content.base)}]")
    for strip in found.strips:
        page.add_redact_annot(strip, fill=False, cross_out=False)
    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        text=pymupdf.PDF_REDACT_TEXT_REMOVE,
    )  # fmt: skip
    doc.xref_set_key(xref, "Annots", annots if kind != "null" else "null")
    content.base = list(page.get_contents())
    content.store()
    have = {
        (category, name)
        for category in ("Font", "XObject", "ExtGState")
        for name, _ in _entries(doc, xref, category)
    }
    for category, name, ref in ours:
        if (category, name) not in have:
            set_resource(doc, xref, category, name, ref)


def _entries(doc, page_xref: int, category: str) -> list[tuple[str, str]]:
    kind, value = doc.xref_get_key(page_xref, "Resources")
    owner, path = page_xref, f"Resources/{category}"
    if kind == "xref":
        owner, path = int(value.split()[0]), category
    kind, value = doc.xref_get_key(owner, path)
    if kind == "xref":
        value = doc.xref_object(int(value.split()[0]), compressed=True)
    return re.findall(r"/([^\s/<>\[\]()]+)\s*(\d+ 0 R|<<[^<>]*>>)", value or "")


# ------------------------------------------------------------------ moving
def move(doc: pymupdf.Document, pno: int, rect, dx: float, dy: float, as_box: bool = False) -> dict:
    """Move real text as it is, in its own fonts; ``as_box``: as an object of our own."""
    if as_box:
        x0, y0, x1, y1 = rect
        found = read(doc, pno, [x0 - 1, y0 - 1, x1 + 1, y1 + 1])
        _remove(doc, pno, found)
        turn = doc[pno].rotation_matrix
        by = pymupdf.Point(dx, dy) * pymupdf.Matrix(turn.a, turn.b, turn.c, turn.d, 0, 0)
        x0, y0, x1, y1 = found.obj["box"]
        found.obj["box"] = [x0 + by.x, y0 + by.y, x1 + by.x, y1 + by.y]
        return _put(doc, pno, found, found.text)
    try:
        return _move(doc, pno, pymupdf.Rect(rect), dx, dy)
    except (EditRefused, ContentStreamError) as exc:
        raise PdfError("unmovable", f"Dieser Text lässt sich nicht verschieben. {exc}") from exc


def _move(doc, pno, area: pymupdf.Rect, dx: float, dy: float) -> dict:
    model = TextModel(doc, pno)
    ways = {
        _direction(s.style): s for s in model.slots
        if s.style.mode != 3 and s.char.strip() and s.style.points > 0.5
    }  # fmt: skip
    for start in ways.values():
        layout = Layout(model, start.x, start.y)
        lines = []
        for ln in layout.lines:
            box = _area(layout, ln.left, ln.right, ln.v, ln.size)
            if area.contains((box.tl + box.br) / 2):
                lines.append(ln)
        if lines:
            break
    else:
        raise NoBlock("Hier ist kein Text.")
    _verify(layout, lines)
    # Page space to the direction of the lines and back, as _moved takes a distance along v only.
    groups: dict[int, list] = {}
    for n, line in enumerate(lines):
        glyphs = _moved(layout, line, 0.0, n)
        for g in glyphs:
            g.x, g.y = g.x + dx, g.y + dy
        # Every piece stays where it is in the stream, so that everything else about it does too.
        for slot, g in zip(line.drawn, glyphs, strict=True):
            groups.setdefault(slot.op, []).append(g)
    for at, glyphs in groups.items():
        if any(g.style.gs != model.places[at].state.gs for g in glyphs):
            raise EditRefused("Dieser Absatz mischt verschiedene Transparenzen.")
    before = _View(doc, pno, lines, layout, marks=False)
    known = _render_warnings(doc, pno)
    content = PageContent.load(doc, pno)
    ids = {id(s) for ln in lines for s in ln.slots}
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
    drawn = [g for glyphs in groups.values() for g in glyphs]
    before.check(doc, pno, drawn, empty, plain=False)
    return {}
