"""Cropping, paper size, and text that repeats on many pages (numbers, headers, watermarks)."""

from __future__ import annotations

import math

import pymupdf

from pdfunleashed.domain.geometry import Matrix

from . import fonts, page_edit
from .errors import PdfError
from .objects import LINE_HEIGHT, PageContent, _frame, _new_stream, pdf_to_page

MIN_PAGE, MAX_PAGE = 20.0, 14400.0
ROLES = {"number", "header", "watermark", "bates"}
MAX_ITEMS = 12
# Coordinates in annotations that have to move together with the page content.
_POINTS = ("Rect", "QuadPoints", "Vertices", "L", "CL")


# ------------------------------------------------------------------ crop
def _set_box(doc: pymupdf.Document, page: pymupdf.Page, key: str, rect) -> None:
    doc.xref_set_key(page.xref, key, "[{:.3f} {:.3f} {:.3f} {:.3f}]".format(*rect))


def _shown(page: pymupdf.Page) -> tuple[float, float, float, float]:
    """The visible part of the page in PDF coordinates."""
    r = page.rect * page.derotation_matrix
    return pdf_to_page(page).inverted().apply_rect((r.x0, r.y0, r.x1, r.y1))


def crop(doc: pymupdf.Document, pno: int, margins: list[float]) -> None:
    """Show less (or again more) of a page; ``margins`` left, top, right, bottom as it is seen.

    What lies outside stays in the file: this is not a way to remove anything.
    """
    page = doc[pno]
    left, top, right, bottom = margins
    seen = pymupdf.Rect(left, top, page.rect.width - right, page.rect.height - bottom)
    if seen.width < MIN_PAGE or seen.height < MIN_PAGE:
        raise PdfError("bad_size", "Der Ausschnitt ist zu klein.")
    r = seen * page.derotation_matrix
    box = pdf_to_page(page).inverted().apply_rect((r.x0, r.y0, r.x1, r.y1))
    media = _media(doc, page)
    box = (max(box[0], media[0]), max(box[1], media[1]),
           min(box[2], media[2]), min(box[3], media[3]))  # fmt: skip
    _set_box(doc, page, "CropBox", box)


def uncrop(doc: pymupdf.Document, pno: int) -> None:
    doc.xref_set_key(doc.page_xref(pno), "CropBox", "null")


def _media(doc, page) -> list[float]:
    _, value = doc.xref_get_key(page.xref, "MediaBox")
    x0, y0, x1, y1 = (float(v) for v in value.strip("[] ").split())
    return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]


def content_margins(page: pymupdf.Page) -> list[float]:
    """Width of the white border around everything that is visible."""
    scale = min(1.0, 900 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY,
                          alpha=False)  # fmt: skip
    w, h, data = pix.width, pix.height, pix.samples
    rows = [data[y * pix.stride : y * pix.stride + w] for y in range(h)]
    # Slightly off-white counts as paper.
    dark = [y for y, row in enumerate(rows) if min(row) < 245]
    if not dark:
        return [0.0, 0.0, 0.0, 0.0]
    columns = [min(row[x] for row in rows) for x in range(w)]
    wide = [x for x, v in enumerate(columns) if v < 245]
    edges = (wide[0] - 1, dark[0] - 1, w - wide[-1] - 2, h - dark[-1] - 2)
    return [max(0.0, e / scale) for e in edges]


# ------------------------------------------------------------------ paper size
def resize(doc: pymupdf.Document, pno: int, width: float, height: float, scale: bool) -> None:
    """Give a page a new size (as it is seen), with its content centred or scaled to fit."""
    if not (MIN_PAGE <= width <= MAX_PAGE and MIN_PAGE <= height <= MAX_PAGE):
        raise PdfError("bad_size", "Diese Seitengrösse wird nicht unterstützt.")
    page = doc[pno]
    if page.rotation % 180:
        width, height = height, width
    x0, y0, x1, y1 = _shown(page)
    s = min(width / (x1 - x0), height / (y1 - y0)) if scale else 1.0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    m = Matrix(s, 0, 0, s, width / 2 - s * cx, height / 2 - s * cy)
    content = PageContent.load(doc, pno)
    content._wrap()
    # What was cropped away before must not reappear on the larger sheet.
    clip = f"{x0:.3f} {y0:.3f} {x1 - x0:.3f} {y1 - y0:.3f} re W n\n"
    values = f"{m.a:.6f} 0 0 {m.d:.6f} {m.e:.4f} {m.f:.4f} cm\n"
    head = _new_stream(doc, f"q\n{values}{clip}".encode())
    content.base = [head, *content.base, _new_stream(doc, b"\nQ\n")]
    old, content.objects = content.objects, []
    for obj in old:
        moved = Matrix(*obj["m"]).then(m)
        content.put({**obj, "m": [moved.a, moved.b, moved.c, moved.d, moved.e, moved.f]})
    content.store()
    for annot in page.annot_xrefs():
        _move_annotation(doc, annot[0], m)
    for key in ("CropBox", "TrimBox", "BleedBox", "ArtBox"):
        doc.xref_set_key(page.xref, key, "null")
    _set_box(doc, page, "MediaBox", (0, 0, width, height))


def _move_annotation(doc: pymupdf.Document, xref: int, m: Matrix) -> None:
    for key in _POINTS:
        kind, value = doc.xref_get_key(xref, key)
        if kind == "array" and "[" not in value[1:]:
            doc.xref_set_key(xref, key, _moved(value, m))
    kind, value = doc.xref_get_key(xref, "InkList")
    if kind == "array":
        strokes = [s for s in value.replace("]", " ").split("[") if s.strip()]
        doc.xref_set_key(xref, "InkList", "[" + "".join(_moved(s, m) for s in strokes) + "]")


def _moved(numbers: str, m: Matrix) -> str:
    v = [float(n) for n in numbers.strip("[] ").split()]
    pairs = [m.apply(v[i], v[i + 1]) for i in range(0, len(v) - 1, 2)]
    return "[" + " ".join(f"{x:.3f} {y:.3f}" for x, y in pairs) + "]"


# ------------------------------------------------------------------ repeating text
def repeated(role: str, items: list[dict], values: dict[str, str], page: pymupdf.Page):
    """The objects of one page. ``values`` replaces {seite}, {seiten}, {datum}, {datei}, {bates}."""
    out = []
    for item in items:
        text = item["text"]
        for name, value in values.items():
            text = text.replace("{" + name + "}", value)
        if text.strip():
            make = _watermark if item["place"] in ("diagonal", "middle") else _line
            out.append({**make(page, item, text.strip()), "role": role})
    return out


def _style(item: dict) -> dict:
    keys = ("size", "family", "bold", "italic", "color", "opacity")
    return {"type": "text"} | {k: item[k] for k in keys if item.get(k) is not None}


def _line(page: pymupdf.Page, item: dict, text: str) -> dict:
    w, h = page.rect.width, page.rect.height
    size, margin = item.get("size", 10), min(item.get("margin", 34), w / 3, h / 3)
    tall = size * LINE_HEIGHT * len(text.split("\n"))
    y = margin if item["place"][0] == "t" else h - margin - tall
    align = {"l": "left", "c": "center", "r": "right"}[item["place"][1]]
    return {**_style(item), "text": text, "align": align,
            "box": [margin, y, w - margin, y + tall]}  # fmt: skip


def _watermark(page: pymupdf.Page, item: dict, text: str) -> dict:
    w, h = page.rect.width, page.rect.height
    f = fonts.font(fonts.font_code(item.get("family", "sans"), item.get("bold"),
                                   item.get("italic")))  # fmt: skip
    angle = math.atan2(h, w) if item["place"] == "diagonal" else 0.0
    room = math.hypot(w, h) * 0.62 if angle else w * 0.8
    size = item.get("size") or min(200.0, 100 * room / max(1.0, f.text_length(text, 100)))
    half, tall = f.text_length(text, size) / 2 + 1, size * LINE_HEIGHT / 2
    c, s = math.cos(angle), math.sin(angle)
    m = Matrix(c, -s, s, c, w / 2, h / 2).then(_frame(page))
    return {**_style(item), "size": size, "text": text, "align": "center",
            "box": [-half, -tall, half, tall], "m": [m.a, m.b, m.c, m.d, m.e, m.f]}  # fmt: skip


def put_repeated(doc, pno: int, role: str, items: list[dict], values: dict[str, str]) -> dict:
    """Set the repeating text of one kind on a page; no items remove it."""
    if role not in ROLES or len(items) > MAX_ITEMS:
        raise PdfError("bad_object", "Dieses Objekt wird nicht unterstützt.")
    content = PageContent.load(doc, pno)
    old = [o["id"] for o in content.objects if o.get("role") == role]
    if not old and not items:
        return {}

    def change():
        areas = [content.bounds(content.remove(i)) for i in old]
        for obj in repeated(role, items, values, doc[pno]):
            areas.append(content.bounds(content.put(obj)))
        return areas

    page_edit._guarded(doc, pno, content, change, pixels=250_000)
    return {}


def has_role(doc: pymupdf.Document, pno: int, role: str) -> bool:
    if doc.xref_get_key(doc.page_xref(pno), "PDFStudioObjects")[0] != "xref":
        return False
    return any(o.get("role") == role for o in PageContent.load(doc, pno).objects)
