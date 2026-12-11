"""Objects the user places on a page: text, images, shapes, ink.

Each object is real page content in a content stream of its own, drawn after the original page.
A description is stored next to it (private page key ``PDFStudioObjects``), so it can be moved,
restyled or removed later, also after saving and reopening. If another program rewrites the page,
the description no longer matches and the object simply is ordinary content from then on.

Geometry: ``box`` is axis-parallel in the object's *frame*: points, y down, upright as the page was
seen when the object was made. ``m`` maps the frame to PDF user space and never changes, so later
rotating or cropping the page does not disturb the object.
"""

from __future__ import annotations

import dataclasses
import json
import math
import secrets
import zlib
from dataclasses import dataclass, field

import pymupdf

from pdfunleashed.domain.geometry import Matrix

from . import fonts, symbols
from .errors import PdfError
from .resources import drop_resource, set_resource

KEY = "PDFStudioObjects"
LINE_HEIGHT, BASELINE = 1.25, 0.95  # of the font size
MAX_TEXT, MAX_POINTS = 20_000, 50_000
TYPES = {"text", "image", "rect", "ellipse", "line", "arrow", "ink", "ocr"}
DEFAULTS = {
    "stroke": "#000000", "fill": None, "width": 1.0, "opacity": 1.0,
    "color": "#000000", "size": 12.0, "family": "sans", "bold": False, "italic": False,
    "align": "left", "text": "", "points": [], "crop": [0, 0, 1, 1],
    "unit": [1, 0, 0, -1, 0, 1], "image": "",
}  # fmt: skip


@dataclass
class PageContent:
    """The content streams of one page: the original ones, then one per object."""

    doc: pymupdf.Document
    pno: int
    base: list[int] = field(default_factory=list)
    objects: list[dict] = field(default_factory=list)  # with "_x": their stream
    wrapped: bool = False

    @classmethod
    def load(cls, doc: pymupdf.Document, pno: int) -> PageContent:
        contents = doc[pno].get_contents()
        out = cls(doc, pno, list(contents))
        kind, ref = doc.xref_get_key(doc.page_xref(pno), KEY)
        if kind != "xref":
            return out
        try:
            stored = json.loads(doc.xref_stream(int(ref.split()[0])))
            wrapped = bool(stored["wrapped"])
            items = [(o.pop("at"), o.pop("crc"), o) for o in stored["objects"]]
        except ValueError, KeyError, TypeError, AttributeError:
            return out
        for at, crc, obj in items:
            if (
                isinstance(at, int)
                and 0 <= at < len(contents)
                and obj.get("type") in TYPES
                and zlib.crc32(doc.xref_stream(contents[at]) or b"") == crc
            ):
                out.objects.append({**obj, "_x": contents[at]})
                out.base.remove(contents[at])
        # The wrapper is only known to be there while the streams around it still match.
        out.wrapped = wrapped and len(out.objects) == len(items)
        return out

    @property
    def xref(self) -> int:
        return self.doc.page_xref(self.pno)

    def base_stream(self) -> bytes:
        return b"\n".join(self.doc.xref_stream(x) or b"" for x in self.base)

    def set_base(self, stream: bytes) -> None:
        self.base = [_new_stream(self.doc, stream)]

    def _wrap(self) -> None:
        """Isolate the original content, so its graphics state cannot leak into objects."""
        if self.wrapped:
            return
        push, pop = self.doc[self.pno]._count_q_balance()
        head = _new_stream(self.doc, b"q\n" * (push + 1))
        tail = _new_stream(self.doc, b"\nQ" * (pop + 1) + b"\n")
        self.base = [head, *self.base, tail]
        self.wrapped = True

    def store(self) -> None:
        doc = self.doc
        if self.objects:
            self._wrap()
        refs = " ".join(f"{x} 0 R" for x in [*self.base, *(o["_x"] for o in self.objects)])
        doc.xref_set_key(self.xref, "Contents", f"[{refs}]")
        if not self.objects and not self.wrapped:
            if doc.xref_get_key(self.xref, KEY)[0] != "null":
                doc.xref_set_key(self.xref, KEY, "null")
            return
        items = [
            {k: v for k, v in o.items() if k != "_x"}
            | {"at": len(self.base) + i, "crc": zlib.crc32(doc.xref_stream(o["_x"]))}
            for i, o in enumerate(self.objects)
        ]
        data = json.dumps({"wrapped": self.wrapped, "objects": items}, separators=(",", ":"))
        doc.xref_set_key(self.xref, KEY, f"{_new_stream(doc, data.encode())} 0 R")

    def find(self, oid: str) -> dict:
        for obj in self.objects:
            if obj["id"] == oid:
                return obj
        raise PdfError("no_object", "Dieses Objekt gibt es nicht mehr.")

    # ------------------------------------------------------------ changes
    def put(self, obj: dict) -> dict:
        """Add an object, or replace the one with the same id. Returns the stored one."""
        page = self.doc[self.pno]
        obj = DEFAULTS | {k: v for k, v in obj.items() if k != "_x"}
        _check(obj)
        old = next((o for o in self.objects if o["id"] == obj.get("id")), None)
        obj["m"] = old["m"] if old else obj.get("m") or list(dataclasses.astuple(_frame(page)))
        obj.setdefault("id", secrets.token_hex(6))
        # Only what differs from the defaults is worth storing.
        stream = _draw(self.doc, page, obj)
        obj["_x"] = _new_stream(self.doc, stream)
        if old:
            self.objects[self.objects.index(old)] = obj
        else:
            self.objects.append(obj)
        return obj

    def remove(self, oid: str) -> dict:
        obj = self.find(oid)
        self.objects.remove(obj)
        if obj["type"] == "image":
            self.forget_image(obj["image"])
        return obj

    def forget_image(self, name: str) -> None:
        """Drop an image that nothing on the page shows any more, so that saving removes it."""
        used = {o["image"] for o in self.objects if o["type"] == "image"}
        if name not in used and f"/{name}".encode() not in self.base_stream():
            drop_resource(self.doc, self.xref, "XObject", name)

    def to_page(self, obj: dict) -> Matrix:
        """Frame -> page space as it is now."""
        return Matrix(*obj["m"]).then(pdf_to_page(self.doc[self.pno]))

    def bounds(self, obj: dict) -> tuple[float, float, float, float]:
        """What the object may paint, in page space."""
        x0, y0, x1, y1 = obj["box"]
        pad = 1.0
        if obj["type"] not in ("text", "image"):
            pad += obj["width"] * (4 if obj["type"] == "arrow" else 1) + 4
        if obj["type"] == "text":
            pad += obj["size"]
        return self.to_page(obj).apply_rect((x0 - pad, y0 - pad, x1 + pad, y1 + pad))


def _new_stream(doc: pymupdf.Document, data: bytes) -> int:
    x = doc.get_new_xref()
    doc.update_object(x, "<<>>")
    doc.update_stream(x, data)
    return x


def pdf_to_page(page: pymupdf.Page) -> Matrix:
    """PDF user space -> page space.

    Not ``page.transformation_matrix``: it ignores the CropBox on rotated pages.
    """
    crop, media = page.cropbox, page.mediabox  # PyMuPDF counts the CropBox from the top
    return Matrix.pdf_to_page((crop.x0, 0, 0, media.y1 - crop.y0))


def _frame(page: pymupdf.Page) -> Matrix:
    """Display space (as the page is seen right now) -> PDF user space."""
    return Matrix(*page.derotation_matrix).then(pdf_to_page(page).inverted())


def _check(obj: dict) -> None:
    ok = (
        obj.get("type") in TYPES
        and len(obj["box"]) == 4
        and all(isinstance(v, int | float) and abs(v) < 20_000 for v in obj["box"])
        and 0 <= obj["opacity"] <= 1
        and 0 <= obj["width"] <= 200
        and 1 <= obj["size"] <= 1000
        and len(obj["text"]) <= MAX_TEXT
        and sum(len(s) for s in obj["points"]) <= MAX_POINTS
    )
    if not ok:
        raise PdfError("bad_object", "Dieses Objekt wird nicht unterstützt.")
    x0, y0, x1, y1 = obj["box"]
    obj["box"] = [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]


# ------------------------------------------------------------------ drawing
def _n(*values: float) -> bytes:
    return b" ".join(f"{v:.4f}".rstrip("0").rstrip(".").encode() or b"0" for v in values)


def _rgb(colour: str) -> tuple[float, float, float]:
    return tuple(int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5))


def _draw(doc: pymupdf.Document, page: pymupdf.Page, obj: dict) -> bytes:
    out = [b"q", _n(*obj["m"]) + b" cm"]
    if obj["opacity"] < 1:
        name = f"PSG{round(obj['opacity'] * 100)}"
        alpha = _n(obj["opacity"]).decode()
        set_resource(doc, page.xref, "ExtGState", name, f"<</CA {alpha}/ca {alpha}>>")
        out.append(f"/{name} gs".encode())
    match obj["type"]:
        case "text":
            out += _text(doc, page, obj)
        case "ocr":
            out += _ocr(doc, page, obj)
        case "image":
            out += _image(doc, page, obj)
        case _:
            out += _shape(obj)
    return b"\n".join([*out, b"Q\n"])


def wrap_text(text: str, code: str, size: float, width: float) -> list[str]:
    lines: list[str] = []
    for paragraph in text.replace("\r\n", "\n").replace("\t", "    ").split("\n"):
        line = ""
        for word in paragraph.split(" "):
            trial = f"{line} {word}" if line else word
            if not line or fonts.length(code, trial, size) <= width + 0.01:
                line = trial
            else:
                lines.append(line)
                line = word
            # One long word.
            while len(chars := symbols.split(line)) > 1 and (
                fonts.length(code, line, size) > width + 0.01
            ):
                cut = len(chars) - 1
                while cut > 1 and fonts.length(code, "".join(chars[:cut]), size) > width:
                    cut -= 1
                lines.append("".join(chars[:cut]))
                line = "".join(chars[cut:])
        lines.append(line)
    return lines


def _text(doc, page, obj) -> list[bytes]:
    code = fonts.font_code(obj["family"], obj["bold"], obj["italic"])
    name, size = fonts.use_font(doc, page, code), obj["size"]
    x0, y0, x1, _ = obj["box"]
    if obj.get("fit"):  # a single click: as wide as the text
        width = max((fonts.length(code, t, size) for t in obj["text"].split("\n")), default=0)
        x1 = x0 + max(width + 1, size)
    lines = wrap_text(obj["text"], code, size, x1 - x0)
    pitch = min(max(obj.get("leading", LINE_HEIGHT), 1.0), 3.0)  # of the font size
    # The box always encloses its text; it never shrinks the text.
    obj["box"] = [x0, y0, x1, y0 + (len(lines) * pitch) * size]
    out = [b"BT", _n(*_rgb(obj["color"])) + b" rg"]
    for i, line in enumerate(lines):
        if not line:
            continue
        free = x1 - x0 - fonts.length(code, line, size)
        x = x0 + free * {"left": 0, "center": 0.5, "right": 1}[obj["align"]]
        y = y0 + (i * pitch + BASELINE) * size
        out.append(_n(1, 0, 0, -1, x, y) + b" Tm")
        for part, sign in fonts.parts(code, line):
            face, data = name, b""
            if sign:
                face, number = symbols.use(doc, page, part)
                data = bytes([number])
            else:
                data = fonts.encode(code, part)
            out.append(f"/{face} ".encode() + _n(size) + b" Tf")
            out.append(b"<" + data.hex().encode() + b"> Tj")
    return [*out, b"ET"]


def _ocr(doc, page, obj) -> list[bytes]:
    """Recognised words, invisible, each exactly over its picture."""
    code = fonts.font_code("sans")
    name, f = fonts.use_font(doc, page, code), fonts.font(code)
    share = f.ascender - f.descender
    out = [b"BT 3 Tr"]
    words = obj["words"]
    for i, word in enumerate(words):
        text = "".join(c for c in word["t"] if f.has_glyph(ord(c)))
        (ax, ay), (bx, by), _, (dx, dy) = word["q"]
        width, height = math.hypot(bx - ax, by - ay), math.hypot(dx - ax, dy - ay)
        if not text.strip() or width < 0.1 or height < 0.1:
            continue
        ux, uy = (bx - ax) / width, (by - ay) / width
        size = height / share
        stretch = 100 * width / f.text_length(text, size)
        x = dx - uy * f.descender * size
        y = dy + ux * f.descender * size
        if i + 1 < len(words) and words[i + 1]["l"] == word["l"]:
            text += " "
        out.append(f"/{name} ".encode() + _n(size) + b" Tf " + _n(min(stretch, 2000)) + b" Tz")
        out.append(_n(ux, uy, uy, -ux, x, y) + b" Tm")
        out.append(b"<" + fonts.encode(code, text).hex().encode() + b"> Tj")
    return [*out, b"ET"]


def _image(doc, page, obj) -> list[bytes]:
    x0, y0, x1, y1 = obj["box"]
    left, t, r, b = obj["crop"]
    if not (0 <= left < r <= 1 and 0 <= t < b <= 1):
        raise PdfError("bad_object", "Dieser Bildausschnitt ist ungültig.")
    w, h = (x1 - x0) / (r - left), (y1 - y0) / (b - t)
    place = Matrix(*obj["unit"]).then(Matrix(w, 0, 0, h, x0 - left * w, y0 - t * h))
    out = []
    if [left, t, r, b] != [0, 0, 1, 1]:
        out.append(_n(x0, y0, x1 - x0, y1 - y0) + b" re W n")
    matrix = (place.a, place.b, place.c, place.d, place.e, place.f)
    return [*out, _n(*matrix) + b" cm", f"/{obj['image']} Do".encode()]


def _shape(obj) -> list[bytes]:
    x0, y0, x1, y1 = obj["box"]
    kind, width = obj["type"], obj["width"]
    closed = kind in ("rect", "ellipse")
    stroke = obj["stroke"] if width > 0 else None
    fill = obj["fill"] if closed else None
    if not stroke and not fill:
        raise PdfError("bad_object", "Eine Form braucht eine Linie oder eine Füllung.")
    out = [b"1 J 1 j"]
    if stroke:
        out.append(_n(*_rgb(stroke)) + b" RG " + _n(width) + b" w")
    if fill:
        out.append(_n(*_rgb(fill)) + b" rg")
    paint = b"B" if stroke and fill else b"S" if stroke else b"f"
    if kind == "rect":
        return [*out, b"0 J 0 j", _n(x0, y0, x1 - x0, y1 - y0) + b" re " + paint]
    if kind == "ellipse":
        cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
        k = 0.5522847498
        curves = (
            (cx + rx, cy + k * ry, cx + k * rx, cy + ry, cx, cy + ry),
            (cx - k * rx, cy + ry, cx - rx, cy + k * ry, cx - rx, cy),
            (cx - rx, cy - k * ry, cx - k * rx, cy - ry, cx, cy - ry),
            (cx + k * rx, cy - ry, cx + rx, cy - k * ry, cx + rx, cy),
        )
        path = [_n(cx + rx, cy) + b" m", *(_n(*c) + b" c" for c in curves)]
        return [*out, *path, b"h " + paint]
    # Points are relative to the box (0..1), so that resizing is only a matter of the box.
    w, h = x1 - x0, y1 - y0
    strokes = [[(x0 + px * w, y0 + py * h) for px, py in s] for s in obj["points"]]
    for s in strokes:
        if len(s) == 1:
            s.append(s[0])  # a dot
        end = s[-1]
        if kind == "arrow":
            head, end = _arrow_head(s[0], s[-1], width)
        out.append(_n(*s[0]) + b" m")
        out += [_n(*p) + b" l" for p in [*s[1:-1], end]]
        out.append(b"S")
        if kind == "arrow":
            out.append(_n(*_rgb(stroke)) + b" rg " + _n(*head[0]) + b" m")
            out += [_n(*p) + b" l" for p in head[1:]]
            out.append(b"h f")
    return out


def _arrow_head(a, b, width):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = (dx * dx + dy * dy) ** 0.5 or 1.0
    ux, uy = dx / length, dy / length
    size = min(max(6.0, width * 4), length)
    bx, by = b[0] - ux * size, b[1] - uy * size
    side = size * 0.45
    head = [b, (bx - uy * side, by + ux * side), (bx + uy * side, by - ux * side)]
    return head, (bx + ux * size * 0.2, by + uy * size * 0.2)
