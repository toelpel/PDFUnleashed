"""Removing content for good (PRD A02). The result is a new file; see ADR-0007.

Marking is an ordinary edit: standard redaction annotations. Applying works on a copy, removes
what lies under the marks and everything else that could tell about it, writes a fresh file, and
then examines that file as an attacker would. Whatever cannot be proven to be gone is refused.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path
from urllib.parse import unquote

import pymupdf

from .content_stream import ContentStreamError, operations, splice
from .errors import PdfError
from .objects import pdf_to_page

BLACK = (0, 0, 0)
DPI = 144
MIN_WORD = 4  # shorter words are everywhere and say nothing
_DROP = pymupdf.PDF_ANNOT_TEXT, pymupdf.PDF_ANNOT_POPUP, pymupdf.PDF_ANNOT_FILE_ATTACHMENT
_INVISIBLE = (
    pymupdf.PDF_ANNOT_IS_HIDDEN | pymupdf.PDF_ANNOT_IS_NO_VIEW | pymupdf.PDF_ANNOT_IS_INVISIBLE
)
# What a page and a document need to be shown. Everything else goes.
_PAGE_KEYS = {
    "Type", "Parent", "MediaBox", "CropBox", "BleedBox", "TrimBox", "ArtBox", "Rotate",
    "Contents", "Resources", "Annots", "Group", "UserUnit",
}  # fmt: skip
_CATALOG_KEYS = {
    "Type", "Pages", "Outlines", "PageLabels", "PageMode", "PageLayout", "ViewerPreferences",
    "Lang", "OCProperties", "Version", "Extensions", "OutputIntents",
}  # fmt: skip
_OBJECT_KEYS = ("Metadata", "PieceInfo", "Alternates", "OPI", "Thumb", "LastModified", "AA")

Areas = dict[int, list[pymupdf.Rect]]


class Hidden(PdfError):
    """A removed word is still in the file where it cannot be seen; nothing was written."""

    def __init__(self, word: str, where: str):
        super().__init__(
            "hidden",
            "Nicht gespeichert: Ein geschwärztes Wort steht noch unsichtbar in der Datei.",
        )
        self.word, self.where = word, where


# ------------------------------------------------------------------ marks
def add_marks(page: pymupdf.Page, rects: list[list[float]]) -> list[int]:
    out = []
    bounds = pymupdf.Rect(0, 0, page.cropbox.width, page.cropbox.height)
    for r in rects:
        rect = pymupdf.Rect(r) & bounds
        if rect.is_empty or rect.width < 1 or rect.height < 1:
            continue
        annot = page.add_redact_annot(rect, fill=BLACK, cross_out=False)
        annot.set_colors(stroke=(0.82, 0.1, 0.1))
        annot.update()
        out.append(annot.xref)
    if not out:
        raise PdfError("bad_object", "Diese Markierung wird nicht unterstützt.")
    return out


def marks(doc: pymupdf.Document) -> Areas:
    out: Areas = {}
    for page in doc:
        for annot in page.annots([pymupdf.PDF_ANNOT_REDACT]):
            out.setdefault(page.number, []).extend(_areas(annot))
    return out


def has_marks(doc: pymupdf.Document) -> bool:
    kinds = (a[1] for n in range(doc.page_count) for a in doc.page_annot_xrefs(n))
    return pymupdf.PDF_ANNOT_REDACT in kinds


def _areas(annot: pymupdf.Annot) -> list[pymupdf.Rect]:
    """A mark from another program may consist of several quadrilaterals."""
    points = annot.vertices or []
    quads = [points[i : i + 4] for i in range(0, len(points) - 3, 4)]
    found = [pymupdf.Quad(q).rect for q in quads]
    return [r for r in found if not r.is_empty] or [annot.rect]


def overview(doc: pymupdf.Document) -> dict:
    """What applying will remove besides the marked places."""
    comments = fields = 0
    for page in doc:
        comments += sum(a.type[0] != pymupdf.PDF_ANNOT_REDACT for a in page.annots())
        fields += sum(1 for _ in page.widgets())
    meta = doc.metadata or {}
    return {
        "marks": [[n, len(rects)] for n, rects in marks(doc).items()],
        "comments": comments, "fields": fields, "attachments": doc.embfile_count(),
        "metadata": any(meta.get(k) for k in ("title", "author", "subject", "keywords")),
        "elsewhere": _unmarked(doc), "signed": doc.get_sigflags() > 0, "problem": problem(doc) or "",
    }  # fmt: skip


def _unmarked(doc: pymupdf.Document) -> dict[str, int]:
    """Words under the marks that also stand where nothing is marked: how often."""
    areas = marks(doc)
    words = {w for n, rects in areas.items() for w in _words_in(doc[n], rects)}
    found: Counter = Counter()
    for page in doc if words else ():
        rects = areas.get(page.number, [])
        for x0, y0, x1, y1, word, *_ in page.get_text("words"):
            core = _core(pymupdf.Rect(x0, y0, x1, y1))
            if _fold(word) in words and not any(core.intersects(r) for r in rects):
                found[_fold(word)] += 1
    return dict(found)


def problem(doc: pymupdf.Document) -> str | None:
    """Why this document cannot be made safe, or None."""
    if any(not layer["on"] for layer in doc.get_ocgs().values()):
        return "Das PDF enthält ausgeblendete Ebenen. Was darin steht, lässt sich nicht prüfen."
    return None


# ------------------------------------------------------------------ applying
def apply(
    doc: pymupdf.Document,
    tmp: Path,
    progress: Callable[[int], None] | None = None,
    keep: Iterable[str] = (),
) -> dict:
    """Write ``doc``, which is changed by this, to ``tmp`` without what is marked.

    Words in ``keep`` go only where they are marked; elsewhere they may stay.
    """
    if reason := problem(doc):
        raise PdfError("unsupported", reason)
    areas = marks(doc)
    if not areas:
        raise PdfError("nothing", "Es ist noch nichts zum Schwärzen markiert.")
    words = {n: _words_in(doc[n], rects) for n, rects in areas.items()}
    _flatten(doc)
    before = {n: doc[n].get_pixmap(dpi=DPI, alpha=False) for n in areas}
    left: list[int] = []
    for k, (n, rects) in enumerate(areas.items()):
        if not _clear_page(doc, n, rects):
            left.append(n)
        if progress:
            progress(k + 1)
    secret = {w for found in words.values() for w in found} - {_fold(w) for w in keep}
    links = _drop_links(doc, secret)
    _clean(doc, areas, secret)
    doc.save(tmp, garbage=4, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
    return {
        "words": sorted(secret), "lines_left": left, "links": links,
        "before": before, "areas": areas,
    }  # fmt: skip


def _words_in(page: pymupdf.Page, rects: list[pymupdf.Rect]) -> set[str]:
    out = set()
    for x0, y0, x1, y1, word, *_ in page.get_text("words"):
        box = _core(pymupdf.Rect(x0, y0, x1, y1))
        if any(box.intersects(r) for r in rects):
            out.add(_fold(word))
    return {w for w in out if len(w) >= MIN_WORD}


def _fold(word: str) -> str:
    return word.casefold().strip(".,;:!?()[]{}«»\"'„“”‚‘’…")


def _core(box: pymupdf.Rect) -> pymupdf.Rect:
    """The middle of a letter's box; the letters of close lines overlap at the edges."""
    h, w = 0.4 * box.height, 0.3 * box.width
    return pymupdf.Rect(box.x0 + w, box.y0 + h, box.x1 - w, box.y1 - h)


def _flatten(doc: pymupdf.Document) -> None:
    """Comments go, what they and form fields draw on the page becomes part of it."""
    for page in doc:
        for annot in list(page.annots()):
            kind = annot.type[0]
            if kind == pymupdf.PDF_ANNOT_REDACT or kind in _DROP or annot.flags & _INVISIBLE:
                page.delete_annot(annot)
        for field in list(page.widgets()):
            if field.field_flags & 2**13 and field.field_type == pymupdf.PDF_WIDGET_TYPE_TEXT:
                raise PdfError("unsupported", "Das PDF enthält ein Passwortfeld.")
            if doc.xref_get_key(field.xref, "F")[0] == "int" and (
                int(doc.xref_get_key(field.xref, "F")[1]) & _INVISIBLE
            ):
                page.delete_widget(field)
    if any(page.first_annot or page.first_widget for page in doc):
        doc.bake(annots=True, widgets=True)


def cut(doc: pymupdf.Document, n: int, rect: list[float]) -> None:
    """Remove what lies in a part of a page. An ordinary edit: the rest of the file stays."""
    if any(annot.type[0] == pymupdf.PDF_ANNOT_REDACT for annot in doc[n].annots()):
        raise PdfError(
            "refused", "Auf dieser Seite ist etwas zum Schwärzen markiert. Bitte zuerst aufheben."
        )
    before = doc[n].get_pixmap(dpi=36).samples
    _empty_page(doc, n, [pymupdf.Rect(rect)])
    if doc[n].get_pixmap(dpi=36).samples == before:
        raise PdfError("nothing", "In diesem Bereich ist nichts, das sich entfernen lässt.")


def _empty_page(doc: pymupdf.Document, n: int, rects: list[pymupdf.Rect]) -> pymupdf.Page:
    doc.xref_set_key(doc.page_xref(n), "PDFStudioObjects", "null")
    _drop_descriptions(doc, doc[n])  # first: they may stand in for the real letters
    page = doc[n]
    touched = _needs_all_drawings(doc, page, rects)
    _clear_masks(doc, page, rects)
    page = doc[n]
    # Letters first, by their middle: a whole rectangle would also take those of close lines.
    for core in _letters(page, rects):
        page.add_redact_annot(core, fill=False, cross_out=False)
    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        text=pymupdf.PDF_REDACT_TEXT_REMOVE,
    )  # fmt: skip
    page = doc[n]
    for r in rects:
        page.add_redact_annot(r, fill=False, cross_out=False)
    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
        graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED if touched
        else pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
        text=pymupdf.PDF_REDACT_TEXT_NONE,
    )  # fmt: skip
    page = doc[n]
    page.clean_contents(sanitize=True)
    page = doc[n]
    if text := _letters_in(page, rects):
        raise PdfError(
            "refused",
            f"Auf Seite {n + 1} liess sich Text nicht sicher entfernen ({text[:20]!r}).",
        )
    return page


def _clear_page(doc: pymupdf.Document, n: int, rects: list[pymupdf.Rect]) -> bool:
    """Whether nothing at all is left under the marks; lines that only cross them may be."""
    page = _empty_page(doc, n, rects)
    pix = page.get_pixmap(dpi=DPI, alpha=False)
    plain = all(_plain(pix, _pixels(page, r, pix, inset=2)) for r in rects)
    page.wrap_contents()
    back = pdf_to_page(page).inverted()  # drawing through PyMuPDF misses turned, cropped pages
    art = []
    for r in rects:
        x0, y0, x1, y1 = back.apply_rect(tuple(r))
        art.append(f"{x0:.3f} {y0:.3f} {x1 - x0:.3f} {y1 - y0:.3f} re")
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, f"q 0 g {' '.join(art)} f Q".encode())
    content = " ".join(f"{x} 0 R" for x in (*page.get_contents(), xref))
    doc.xref_set_key(page.xref, "Contents", f"[{content}]")
    return plain


def _needs_all_drawings(doc, page: pymupdf.Page, rects) -> bool:
    """Whether a drawing under a mark could tell something, like a letter made of curves.

    Such drawings must go completely. Straight lines and boxes that only pass under a mark, as
    in a table, may stay; removing them would break the rest of the page for nothing.
    """
    todo, seen = [page.xref], set()
    while todo:  # patterns and masks can carry text and show it through a harmless box
        xref = todo.pop()
        if xref in seen:
            continue
        seen.add(xref)
        source = doc.xref_object(xref, compressed=True)
        if "/Pattern" in source or re.search(r"/SMask\s*(<<|\d+ 0 R)", source):
            return True
        for key in ("Resources", "Resources/XObject", "Resources/ExtGState", "XObject"):
            kind, value = doc.xref_get_key(xref, key)
            if kind != "null":
                todo += [int(m) for m in re.findall(r"(\d+) 0 R", value)]
    for drawing in page.get_cdrawings():
        for item in drawing["items"]:
            points = _points(item)
            box = pymupdf.Rect(
                min(p[0] for p in points), min(p[1] for p in points),
                max(p[0] for p in points), max(p[1] for p in points),
            )  # fmt: skip
            for r in rects:
                over = box.x0 < r.x1 and box.x1 > r.x0 and box.y0 < r.y1 and box.y1 > r.y0
                if not over:
                    continue
                straight = item[0] == "re" or (item[0] == "l" and min(box.width, box.height) < 0.01)
                inside = r.contains(box.tl) and r.contains(box.br)
                alone = len(drawing["items"]) == 1
                if not straight or (inside and not alone):
                    return True
    return False


def _points(item) -> list:
    if item[0] == "re":
        r = item[1]
        return [(r[0], r[1]), (r[2], r[3])]
    if item[0] == "qu":
        q = item[1]
        return [q[0], q[1], q[2], q[3]] if len(q) == 4 else [(q[0], q[1]), (q[2], q[3])]
    return list(item[1:])


def _clear_masks(doc: pymupdf.Document, page: pymupdf.Page, rects) -> None:
    """Make the transparency of pictures opaque under the marks; it shows their outline."""
    mine: dict[int, int] = {}  # picture -> its new mask
    for info in page.get_image_info(xrefs=True):
        box = pymupdf.Rect(info["bbox"])
        if not any(box.intersects(r) for r in rects):
            continue
        xref = info["xref"]
        if not xref:
            continue
        for key in ("SMask", "Mask"):
            kind, value = doc.xref_get_key(xref, key)
            if kind != "xref":
                continue
            if xref in mine:
                mask = mine[xref]
            else:
                mask = _copy_mask(doc, int(value.split()[0]))
                mine[xref] = mask
                doc.xref_set_key(xref, key, f"{mask} 0 R")
            _fill_mask(doc, mask, pymupdf.Matrix(info["transform"]), rects, key == "Mask")


def _copy_mask(doc: pymupdf.Document, xref: int) -> int:
    pix = pymupdf.Pixmap(doc, xref)
    if pix.n != 1:
        pix = pymupdf.Pixmap(pymupdf.csGRAY, pix)
    copy = doc.get_new_xref()
    doc.update_object(copy, (
        f"<</Type/XObject/Subtype/Image/Width {pix.width}/Height {pix.height}"
        "/ColorSpace/DeviceGray/BitsPerComponent 8>>"
    ))  # fmt: skip
    doc.update_stream(copy, pix.samples)
    return copy


def _fill_mask(doc, xref: int, to_page: pymupdf.Matrix, rects, stencil: bool) -> None:
    w, h = (int(doc.xref_get_key(xref, k)[1]) for k in ("Width", "Height"))
    data = bytearray(doc.xref_stream(xref))
    if stencil:
        raise PdfError("unsupported", "Ein Bild unter einer Markierung hat eine feste Maske.")
    back = pymupdf.Matrix(to_page)
    if back.invert():
        raise PdfError("unsupported", "Ein Bild unter einer Markierung ist nicht lesbar.")
    for r in rects:
        unit = pymupdf.Rect(r) * back
        x0, x1 = (round(max(0, min(1, v)) * w) for v in (unit.x0, unit.x1))
        y0, y1 = (round(max(0, min(1, v)) * h) for v in (unit.y0, unit.y1))
        x0, y0, x1, y1 = max(0, x0 - 1), max(0, y0 - 1), min(w, x1 + 1), min(h, y1 + 1)
        for y in range(y0, y1):
            data[y * w + x0 : y * w + x1] = b"\xff" * (x1 - x0)
    doc.update_stream(xref, bytes(data))


def _drop_descriptions(doc: pymupdf.Document, page: pymupdf.Page) -> None:
    """Marked content may repeat the text it describes, for screen readers."""
    streams, todo = list(page.get_contents()), [page.xref]
    while todo:
        owner = todo.pop()
        for key in ("Resources", "Resources/XObject", "XObject"):
            kind, value = doc.xref_get_key(owner, key)
            if kind == "null":
                continue
            for xref in (int(m) for m in re.findall(r"(\d+) 0 R", value)):
                if xref not in streams and xref not in todo:
                    todo.append(xref)
                    if doc.xref_get_key(xref, "Subtype") == ("name", "/Form"):
                        streams.append(xref)
        if doc.xref_get_key(owner, "Resources/Properties")[0] == "dict":
            _drop_properties(doc, owner, "Resources/Properties")
        elif doc.xref_get_key(owner, "Properties")[0] == "dict":
            _drop_properties(doc, owner, "Properties")
        if len(todo) > 5000:
            raise PdfError("unsupported", "Der Aufbau dieser Seite ist zu verschachtelt.")
    for xref in dict.fromkeys(streams):
        data = doc.xref_stream(xref) or b""
        edits = []
        try:
            for op in operations(data):
                if op.operator in ("BDC", "DP") and op.operands:
                    tag = op.operands[0].value
                    if tag != b"OC":
                        plain = b"/Span BMC" if op.operator == "BDC" else b"/Span MP"
                        edits.append((op.start, op.end, plain))
        except ContentStreamError as exc:
            raise PdfError("unsupported", "Der Seiteninhalt lässt sich nicht lesen.") from exc
        if edits:
            doc.update_stream(xref, splice(data, edits))


def _drop_properties(doc, owner: int, path: str) -> None:
    for name in _keys(doc, doc.xref_get_key(owner, path)[1]):
        kind, value = doc.xref_get_key(owner, f"{path}/{name}")
        if kind == "dict" or (kind == "xref" and not _is_layer(doc, value)):
            doc.xref_set_key(owner, f"{path}/{name}", "null")


def _is_layer(doc, reference: str) -> bool:
    kind = doc.xref_get_key(int(reference.split()[0]), "Type")[1]
    return kind in ("/OCG", "/OCMD")


def _keys(doc: pymupdf.Document, source: str) -> list[str]:
    """The names in a dictionary that is not an object of its own."""
    xref = doc.get_new_xref()
    doc.update_object(xref, source)
    return list(doc.xref_get_keys(xref))


def _clean(doc: pymupdf.Document, areas: Areas, secret: set[str]) -> None:
    """Everything that does not show on a page but may tell about it."""
    for item in doc.embfile_names():
        doc.embfile_del(item)
    _explicit_destinations(doc)
    catalog = doc.pdf_catalog()
    for key in doc.xref_get_keys(catalog):
        if key not in _CATALOG_KEYS:
            doc.xref_set_key(catalog, key, "null")  # with Names and Dests, now unused
    for n in range(doc.page_count):
        page = doc.page_xref(n)
        for key in doc.xref_get_keys(page):
            if key not in _PAGE_KEYS and not (key == "PDFStudioObjects" and n not in areas):
                doc.xref_set_key(page, key, "null")
    live = {doc.page_xref(i) for i in range(doc.page_count)}
    for xref in range(1, doc.xref_length()):
        if not doc.xref_object(xref, compressed=True).startswith("<<"):
            continue
        keys = doc.xref_get_keys(xref)
        for key in _OBJECT_KEYS:
            if key in keys:
                doc.xref_set_key(xref, key, "null")
        if xref not in live and doc.xref_get_key(xref, "Type") == ("name", "/Page"):
            for key in ("Contents", "Resources", "Annots"):
                if key in keys:
                    doc.xref_set_key(xref, key, "null")
    doc.set_metadata({})
    doc.del_xml_metadata()
    for k, item in enumerate(doc.get_toc(simple=False)):
        if {_fold(w) for w in item[1].split()} & secret:
            doc.set_toc_item(k, title="Geschwärzt")


def _explicit_destinations(doc: pymupdf.Document) -> None:
    """Links and bookmarks to named places point at the page itself; the names go.

    Programs name places after their headings ("Austritt-von-Anna-Muster"), so a name can
    repeat a removed word. Where a name leads nowhere, the link leads nowhere either.
    """
    m = pymupdf.mupdf
    pdf = m.pdf_document_from_fz_document(doc.this)
    goto = m.pdf_new_name("GoTo")
    for xref in range(1, doc.xref_length()):
        if not doc.xref_object(xref, compressed=True).startswith("<<"):
            continue
        holder = m.pdf_load_object(pdf, xref)
        key = "Dest"
        action = m.pdf_dict_gets(holder, "A")
        if not m.pdf_dict_gets(holder, key).m_internal and m.pdf_is_dict(action):
            if not m.pdf_name_eq(m.pdf_dict_gets(action, "S"), goto):
                continue
            holder, key = action, "D"
        name = m.pdf_dict_gets(holder, key)
        if not (m.pdf_is_name(name) or m.pdf_is_string(name)):
            continue
        place = m.pdf_lookup_dest(pdf, name)
        if not place.m_internal and m.pdf_is_string(name):  # with /Dests, MuPDF skips the tree
            place = m.pdf_lookup_name(pdf, m.pdf_new_name("Dests"), name)
        if m.pdf_is_dict(place):
            place = m.pdf_dict_gets(place, "D")
        if m.pdf_is_array(place):
            m.pdf_dict_puts(holder, key, m.pdf_copy_array(place))
        else:
            m.pdf_dict_dels(holder, key)


# ------------------------------------------------------------------ the gate
def check(doc: pymupdf.Document, made: dict) -> dict:
    """Examine the written file; raises if anything that should be gone is still there."""
    failed = PdfError(
        "invalid", "Die geschwärzte Datei hat die Sicherheitsprüfung nicht bestanden."
    )
    areas: Areas = made["areas"]
    changed = []
    if doc.is_repaired or doc.embfile_count() or any((doc.metadata or {}).get(k) for k in (
            "title", "author", "subject", "keywords", "creator")):  # fmt: skip
        raise failed
    for n, rects in areas.items():
        page = doc[n]
        pix, old = page.get_pixmap(dpi=DPI, alpha=False), made["before"][n]
        if _letters_in(page, rects) or (pix.width, pix.height) != (old.width, old.height):
            raise failed
        if page.first_annot and any(a.type[0] == pymupdf.PDF_ANNOT_REDACT for a in page.annots()):
            raise failed
        if any(not _black(pix, _pixels(page, r, pix, inset=2)) for r in rects):
            raise failed
        if _changed_outside(page, old, pix, rects):
            changed.append(n)
    elsewhere = _elsewhere(doc, set(made["words"]))
    hidden = [w for w in made["words"] if w not in elsewhere]
    if found := _hidden(doc, hidden):
        raise Hidden(*found)
    return {
        "places": sum(map(len, areas.values())), "pages": sorted(areas),
        "elsewhere": elsewhere, "changed": changed, "lines_left": made["lines_left"],
        "links": made["links"],
    }  # fmt: skip


def _letters(page: pymupdf.Page, rects) -> dict[pymupdf.Rect, str]:
    """The letters under the marks, by the middle of their boxes."""
    out: dict[pymupdf.Rect, str] = {}
    for block in page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                for char in span["chars"]:
                    core = _core(pymupdf.Rect(char["bbox"]))
                    if any(core.intersects(r) for r in rects) and not char["c"].isspace():
                        out[core] = char["c"]
    return out


def _letters_in(page: pymupdf.Page, rects) -> str:
    return "".join(_letters(page, rects).values())


def _pixels(page: pymupdf.Page, rect, pix: pymupdf.Pixmap, inset: int = 0):
    scale = DPI / 72
    r = pymupdf.Rect(rect) * page.rotation_matrix * pymupdf.Matrix(scale, scale)
    return (
        max(0, round(r.x0) + inset), max(0, round(r.y0) + inset),
        min(pix.width, round(r.x1) - inset), min(pix.height, round(r.y1) - inset),
    )  # fmt: skip


def _rows(pix: pymupdf.Pixmap, box):
    x0, y0, x1, y1 = box
    data = pix.samples
    for y in range(y0, y1):
        if x1 > x0:
            yield data[y * pix.stride + x0 * pix.n : y * pix.stride + x1 * pix.n]


def _plain(pix: pymupdf.Pixmap, box) -> bool:
    rows = list(_rows(pix, box))
    return not rows or all(r == rows[0][: pix.n] * (len(r) // pix.n) for r in rows)


def _black(pix: pymupdf.Pixmap, box) -> bool:
    return not any(any(r) for r in _rows(pix, box))


def _changed_outside(page, old: pymupdf.Pixmap, new: pymupdf.Pixmap, rects) -> bool:
    from .page_edit import strays

    masks = []
    for r in rects:
        x0, y0, x1, y1 = _pixels(page, r, new)
        m = 3 + round(0.25 * min(x1 - x0, y1 - y0, 40))  # letters reach beyond their boxes
        masks.append((max(0, x0 - m), max(0, y0 - m), min(new.width, x1 + m),
                      min(new.height, y1 + m)))  # fmt: skip
    return bool(strays(old, new, masks, 24))


def _elsewhere(doc: pymupdf.Document, words: set[str]) -> dict[str, list[int]]:
    """Removed words that can still be read on some page."""
    out: dict[str, list[int]] = {}
    if not words:
        return out
    for page in doc:
        seen = Counter(_fold(w[4]) for w in page.get_text("words"))
        for word in words & seen.keys():
            out.setdefault(word, []).append(page.number)
    return out


_OPAQUE = re.compile(
    r"/FontFile|/Subtype\s*/(?:Image|Type1C|CIDFontType0C|OpenType)|/CMap|/Length1"
)


def _hidden(doc: pymupdf.Document, words: list[str]) -> tuple[str, str] | None:
    """A removed word that is still in the file without being shown, and where."""
    if not words:
        return None
    plain = _pattern(words, r"(?<![/\w])")
    cmaps = set()
    for xref in range(1, doc.xref_length()):
        kind, value = doc.xref_get_key(xref, "ToUnicode")
        if kind == "xref":
            cmaps.add(int(value.split()[0]))
        for key in ("FontFile", "FontFile2", "FontFile3", "CIDToGIDMap"):
            kind, value = doc.xref_get_key(xref, key)
            if kind == "xref":
                cmaps.add(int(value.split()[0]))
    for xref in range(1, doc.xref_length()):
        source = doc.xref_object(xref, compressed=True)
        texts = [source, *_utf16_strings(source)]
        if doc.xref_is_stream(xref) and xref not in cmaps and not _OPAQUE.search(source):
            data = doc.xref_stream(xref) or b""
            texts += [data.decode("latin-1"), data.decode("utf-8", "ignore")]
            texts += _utf16_strings(texts[-2])
        for text in texts:
            if m := plain.search(text):
                return m[0], _where(doc, xref, source)
    return None


def _where(doc: pymupdf.Document, xref: int, source: str) -> str:
    """The kind of place a hidden word is in; the window says it in words."""
    if "/URI" in source:
        return "link_address"
    if "/Dest" in source or "/GoTo" in source or "/Subtype/Link" in source:
        return "link_target"
    if "/Title" in source and ("/Parent" in source or "/First" in source):
        return "bookmark"
    if "/FT" in source or "/Widget" in source:
        return "field"
    if "/Annot" in source:
        return "comment"
    if "/Subtype/Form" in source or "/PatternType" in source:
        return "part"
    if any(xref in page.get_contents() for page in doc):
        return "page"
    if "/PageLabels" in source or "/Nums" in source:
        return "page_label"
    if re.search(r"/Type/Font|/FontDescriptor|/CMapName", source):
        return "font"
    return "data"


def _pattern(words: Iterable[str], before: str = r"(?<!\w)") -> re.Pattern:
    options = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    return re.compile(rf"{before}(?:{options})(?!\w)", re.IGNORECASE)


def _drop_links(doc: pymupdf.Document, secret: set[str]) -> int:
    """Links whose address names a removed word go: "mailto:anna.muster@…" tells it all."""
    if not secret:
        return 0
    plain, gone = _pattern(secret), 0
    for page in doc:
        for link in page.get_links():
            address = unquote(link.get("uri") or link.get("file") or "")
            if address and plain.search(address):
                page.delete_link(link)
                gone += 1
    return gone


def _utf16_strings(source: str) -> list[str]:
    out = []
    for m in re.finditer(r"<([0-9A-Fa-f]{8,})>", source):
        raw = bytes.fromhex(m[1][: len(m[1]) // 2 * 2])
        out.append(raw.decode("utf-16-be", "ignore").lstrip("﻿"))
        out.append(raw.decode("latin-1"))
    return out
