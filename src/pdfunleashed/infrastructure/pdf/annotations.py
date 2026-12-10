"""Native PDF annotations: markup, comments and stamps. All coordinates are page space."""

from __future__ import annotations

import pymupdf

from . import fonts
from .errors import PdfError
from .objects import _rgb, pdf_to_page

MARKUP = {"highlight", "underline", "strikeout"}
_MARKUP_TYPES = {
    pymupdf.PDF_ANNOT_HIGHLIGHT, pymupdf.PDF_ANNOT_UNDERLINE, pymupdf.PDF_ANNOT_STRIKE_OUT,
    pymupdf.PDF_ANNOT_SQUIGGLY,
}  # fmt: skip
_HIDDEN = {pymupdf.PDF_ANNOT_LINK, pymupdf.PDF_ANNOT_WIDGET, pymupdf.PDF_ANNOT_POPUP}
_MOVABLE = {pymupdf.PDF_ANNOT_TEXT, pymupdf.PDF_ANNOT_STAMP}
STAMP_SIZE = 18.0


def listing(page: pymupdf.Page) -> list[dict]:
    """Annotations the user can select, with rectangles in page space."""
    out = []
    for annot in page.annots():
        kind = annot.type[0]
        if kind in _HIDDEN or annot.flags & pymupdf.PDF_ANNOT_IS_HIDDEN:
            continue
        out.append({
            "xref": annot.xref, "kind": annot.type[1], "rect": [round(v, 2) for v in annot.rect],
            "text": annot.info.get("content", ""), "author": annot.info.get("title", ""),
            "markup": kind in _MARKUP_TYPES, "movable": kind in _MOVABLE,
        })  # fmt: skip
    return out


def overview(doc: pymupdf.Document) -> list[dict]:
    """All annotations of a document with what they are about, from top to bottom."""
    out = []
    for page in doc:
        found = []
        for annot in page.annots():
            kind = annot.type[0]
            if kind in _HIDDEN or annot.flags & pymupdf.PDF_ANNOT_IS_HIDDEN:
                continue
            about = ""
            if kind in _MARKUP_TYPES:
                points = annot.vertices or []
                boxes = [pymupdf.Quad(points[i : i + 4]).rect for i in range(0, len(points) - 3, 4)]
                parts = []
                for r in boxes or [annot.rect]:
                    inner = pymupdf.Rect(r.x0, r.y0 + r.height / 4, r.x1, r.y1 - r.height / 4)
                    parts.append(page.get_text("text", clip=inner))
                about = " ".join(" ".join(parts).split())
            info = annot.info
            found.append({
                "page": page.number, "xref": annot.xref, "kind": annot.type[1],
                "rect": [round(v, 2) for v in annot.rect], "about": about[:400],
                "text": info.get("content", "").strip(), "author": info.get("title", ""),
            })  # fmt: skip
        seen = page.rotation_matrix
        out += sorted(found, key=lambda a, m=seen: (pymupdf.Rect(a["rect"]) * m).y0)
    return out


def _find(page: pymupdf.Page, xref: int) -> pymupdf.Annot:
    for annot in page.annots():
        if annot.xref == xref:
            return annot
    raise PdfError("no_object", "Diese Anmerkung gibt es nicht mehr.")


def _now() -> str:
    return pymupdf.get_pdf_now()


def _finish(annot: pymupdf.Annot, text: str) -> int:
    annot.set_info(content=text, title="", creationDate=_now(), modDate=_now())
    annot.update()
    return annot.xref


def add_markup(page: pymupdf.Page, kind: str, rects: list[list[float]], colour: str) -> int:
    if kind not in MARKUP or not rects:
        raise PdfError("bad_object", "Diese Markierung wird nicht unterstützt.")
    add = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot,
           "strikeout": page.add_strikeout_annot}[kind]  # fmt: skip
    annot = add(quads=[pymupdf.Rect(r).quad for r in rects])
    annot.set_colors(stroke=_rgb(colour))
    return _finish(annot, "")


def add_note(page: pymupdf.Page, x: float, y: float, text: str) -> int:
    annot = page.add_text_annot((x, y), text, icon="Comment")
    annot.set_colors(stroke=(1, 0.82, 0.25))
    return _finish(annot, text)


def add_stamp(page: pymupdf.Page, x: float, y: float, text: str, colour: str) -> int:
    """A stamp with its own drawing, so that every viewer shows the same words."""
    doc, label, code = page.parent, text.strip().upper(), "hebo"
    if not label or len(label) > 60:
        raise PdfError("bad_object", "Der Stempeltext ist leer oder zu lang.")
    codes = fonts.encode(code, label).hex()
    w, h = fonts.font(code).text_length(label, STAMP_SIZE) + 28, STAMP_SIZE + 16
    turned = page.rotation % 180
    rw, rh = (h, w) if turned else (w, h)
    width, height = page.cropbox.width, page.cropbox.height
    cx = min(max(x, rw / 2), max(rw / 2, width - rw / 2))
    cy = min(max(y, rh / 2), max(rh / 2, height - rh / 2))
    annot = page.add_stamp_annot(pymupdf.Rect(cx - rw / 2, cy - rh / 2, cx + rw / 2, cy + rh / 2))
    annot.set_info(subject=label)
    xref = _finish(annot, text.strip())
    rgb = " ".join(f"{c:.3f}" for c in _rgb(colour))
    art = (
        f"{rgb} RG {rgb} rg 2 w 1 j 2 2 {w - 4:.2f} {h - 4:.2f} re S "
        f"BT /F {STAMP_SIZE} Tf 14 {h / 2 - STAMP_SIZE * 0.36:.2f} Td <{codes}> Tj ET"
    )
    # Turned against the page rotation, so that it reads upright as the page is shown.
    matrix = {0: "1 0 0 1", 90: "0 1 -1 0", 180: "-1 0 0 -1", 270: "0 -1 1 0"}[page.rotation]
    form = doc.get_new_xref()
    doc.update_object(form, (
        f"<</Type/XObject/Subtype/Form/BBox[0 0 {w:.2f} {h:.2f}]/Matrix[{matrix} 0 0]"
        f"/Resources<</Font<</F {fonts.font_xref(doc, page, code)} 0 R>>>>>>"
    ))  # fmt: skip
    doc.update_stream(form, art.encode())
    doc.xref_set_key(xref, "AP", f"<</N {form} 0 R>>")
    doc.xref_set_key(xref, "Name", "/PDFUnleashed")
    _place(page, xref, (cx - rw / 2, cy - rh / 2, cx + rw / 2, cy + rh / 2))
    return xref


def _place(page: pymupdf.Page, xref: int, rect) -> None:
    """Set the rectangle only: going through MuPDF would redraw the appearance."""
    r = pdf_to_page(page).inverted().apply_rect(tuple(rect))
    page.parent.xref_set_key(xref, "Rect", "[{:.3f} {:.3f} {:.3f} {:.3f}]".format(*r))


def set_text(page: pymupdf.Page, xref: int, text: str) -> None:
    annot = _find(page, xref)
    annot.set_info(content=text, modDate=_now())
    if annot.type[0] == pymupdf.PDF_ANNOT_FREE_TEXT:
        annot.update()


def set_colour(page: pymupdf.Page, xref: int, colour: str) -> None:
    annot = _find(page, xref)
    annot.set_colors(stroke=_rgb(colour))
    annot.update()


def move(page: pymupdf.Page, xref: int, dx: float, dy: float) -> None:
    annot = _find(page, xref)
    if annot.type[0] not in _MOVABLE:
        raise PdfError("unsupported", "Diese Anmerkung gehört zu ihrem Text.")
    _place(page, xref, annot.rect + pymupdf.Rect(dx, dy, dx, dy))


def remove(page: pymupdf.Page, xref: int) -> None:
    page.delete_annot(_find(page, xref))
