"""Filling existing form fields (PRD A03). Scripts in the PDF are never run.

MuPDF writes the values and draws the fields. Its gaps are closed here: letters outside Western
European fonts at automatic size, the visible name of a choice, and the marked row of a list.
"""

from __future__ import annotations

import re

import pymupdf

from .errors import PdfError

mupdf = pymupdf.mupdf

_KINDS = {
    pymupdf.PDF_WIDGET_TYPE_TEXT: "text", pymupdf.PDF_WIDGET_TYPE_CHECKBOX: "check",
    pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: "radio", pymupdf.PDF_WIDGET_TYPE_COMBOBOX: "choice",
    pymupdf.PDF_WIDGET_TYPE_LISTBOX: "choice",
}  # fmt: skip
READ_ONLY, MULTILINE, PASSWORD, EDITABLE = 1, 1 << 12, 1 << 13, 1 << 18
_UNSEEN = (
    pymupdf.PDF_ANNOT_IS_HIDDEN | pymupdf.PDF_ANNOT_IS_NO_VIEW | pymupdf.PDF_ANNOT_IS_INVISIBLE
)
_LOCKED = pymupdf.PDF_ANNOT_IS_READ_ONLY
DPI = 108


def listing(page: pymupdf.Page) -> list[dict]:
    """The fields of a page that can be filled, in their order."""
    out = []
    doc = page.parent
    for w in page.widgets():
        kind, flags = _KINDS.get(w.field_type), w.field_flags or 0
        shown = _integer(doc, w.xref, "F")
        if kind is None or shown & _UNSEEN:
            continue
        options = [
            tuple(o) if isinstance(o, list | tuple) else (o, o) for o in w.choice_values or ()
        ]
        value = w.field_value
        item = {
            "xref": w.xref, "kind": kind, "rect": [round(v, 2) for v in w.rect],
            "name": w.field_label or w.field_name or "",
            "value": value if isinstance(value, str) else "",
            "locked": bool(flags & READ_ONLY or shown & _LOCKED or (flags & PASSWORD
                           and kind == "text")),
            "computed": bool(w.script_calc),
            # For changing the field itself; see form_design.
            "field": w.field_name or "", "tip": w.field_label or "",
            "required": bool(flags & 2), "read_only": bool(flags & READ_ONLY),
            "shared": doc.xref_get_key(w.xref, "Parent")[0] != "null",
        }  # fmt: skip
        if kind == "text":
            item |= {"lines": bool(flags & MULTILINE), "max": w.text_maxlen or 0,
                     "size": w.text_fontsize or 0}  # fmt: skip
        elif kind == "choice":
            item |= {"options": options, "free": bool(
                flags & EDITABLE and w.field_type == pymupdf.PDF_WIDGET_TYPE_COMBOBOX)}  # fmt: skip
        else:
            item["on"] = w.on_state() or "Yes"
            item["value"] = item["on"] if value == item["on"] else ""
        out.append(item)
    return out


def set_value(doc: pymupdf.Document, pno: int, xref: int, value: str) -> dict:
    """Fill one field. ``value`` of a box or button: its name when on, empty when off.

    Returns the pages that look different; the same field may stand on several.
    """
    page = doc[pno]
    field = next((f for f in listing(page) if f["xref"] == xref), None)
    if field is None:
        raise PdfError("no_object", "Dieses Feld gibt es nicht mehr.")
    if field["locked"]:
        raise PdfError("refused", "Dieses Feld kann nicht ausgefüllt werden.")
    pages = _pages(doc, xref, pno)
    if value == field["value"]:
        return {"pages": []}
    before = _picture(page, field["rect"])
    _, widget = _widget(doc, pno, xref)
    owner = _owner(doc, xref)
    drawn: dict[int, str] = {}
    match field["kind"]:
        case "text":
            drawn = _set_text(doc, widget, owner, xref, field, value)
        case "choice":
            _set_choice(doc, widget, owner, field, value)
        case _:
            if value and value != field["on"]:
                raise PdfError("bad_object", "Diesen Wert hat das Feld nicht.")
            mupdf.pdf_toggle_widget(widget)
    for n in pages:
        mupdf.pdf_update_page(pymupdf._as_pdf_page(doc[n]))
    for kid, old in drawn.items():
        doc.xref_set_key(kid, "DA", old)
    page = doc[pno]
    if field["kind"] == "choice":
        _finish_choice(doc, page, owner, xref, field, value)
        page = doc[pno]
    after = _picture(page, field["rect"])
    if value.strip() != field["value"].strip() and before == after:
        raise PdfError("refused", "Der Eintrag wäre in diesem Feld nicht sichtbar.")
    return {"pages": pages}


def flatten(doc: pymupdf.Document) -> None:
    """Make what the fields show part of the pages; they can no longer be filled."""
    from .page_edit import strays

    if not any(page.first_widget for page in doc):
        raise PdfError("nothing", "Dieses PDF hat keine Formularfelder.")
    before = [page.get_pixmap(dpi=72) for page in doc]
    doc.bake(annots=False, widgets=True)
    for page, old in zip(doc, before, strict=True):
        if strays(old, page.get_pixmap(dpi=72), [], 24):
            raise PdfError("refused", "Die Felder würden danach anders aussehen.")
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm", "null")


# ------------------------------------------------------------------ helpers
def _integer(doc, xref: int, key: str) -> int:
    kind, value = doc.xref_get_key(xref, key)
    return int(value) if kind == "int" else 0


def _owner(doc: pymupdf.Document, xref: int) -> int:
    """The object that holds the value: a field may have several widgets."""
    kind, parent = doc.xref_get_key(xref, "Parent")
    if kind == "xref" and doc.xref_get_key(xref, "T")[0] == "null":
        return int(parent.split()[0])
    return xref


def _kids(doc: pymupdf.Document, xref: int) -> set[int]:
    """All widgets of the same field."""
    owner = _owner(doc, xref)
    if owner == xref:
        return {xref}
    return {int(m) for m in re.findall(r"(\d+) 0 R", doc.xref_get_key(owner, "Kids")[1])}


def _pages(doc: pymupdf.Document, xref: int, pno: int) -> list[int]:
    kids = _kids(doc, xref)
    return [
        n for n in range(doc.page_count)
        if n == pno or kids & {a[0] for a in doc.page_annot_xrefs(n)}
    ]  # fmt: skip


def _widget(doc: pymupdf.Document, pno: int, xref: int):
    page = pymupdf._as_pdf_page(doc[pno])
    widget = mupdf.pdf_first_widget(page)
    while widget.m_internal:
        if mupdf.pdf_to_num(mupdf.pdf_annot_obj(widget)) == xref:
            return page, widget
        widget = mupdf.pdf_next_widget(widget)
    raise PdfError("no_object", "Dieses Feld gibt es nicht mehr.")


def _picture(page: pymupdf.Page, rect: list[float]) -> bytes:
    clip = pymupdf.Rect(rect) * page.rotation_matrix
    return page.get_pixmap(dpi=DPI, clip=clip.normalize()).samples


def _set_text(doc, widget, owner: int, xref: int, field: dict, value: str) -> dict[int, str]:
    """Returns what to put back after drawing."""
    if not field["lines"]:
        value = " ".join(value.splitlines())
    if field["max"] and len(value) > field["max"]:
        raise PdfError("refused", f"In dieses Feld passen höchstens {field['max']} Zeichen.")
    doc.xref_set_key(owner, "RV", "null")  # a formatted twin of the old value
    drawn: dict[int, str] = {}
    try:
        value.encode("cp1252")
    except UnicodeEncodeError:
        for kid in _kids(doc, xref):
            size, colour = _da(doc, kid)
            if size:
                continue
            # MuPDF would draw these letters at size 0, invisible.
            x0, y0, x1, y1 = doc.xref_get_key(kid, "Rect")[1].strip("[]").split()
            height = min(abs(float(y1) - float(y0)), abs(float(x1) - float(x0)))
            size = 12 if field["lines"] else max(4, min(12, round(0.6 * height, 1)))
            kind, old = doc.xref_get_key(kid, "DA")
            drawn[kid] = f"({old})" if kind == "string" else "null"
            doc.xref_set_key(kid, "DA", f"(/Helv {size} Tf {colour})")
    mupdf.pdf_set_text_field_value(widget, value)
    return drawn


def _da(doc, xref: int) -> tuple[float, str]:
    """Size and colour of the text, as PDF operators."""
    at: int | None = xref
    text = ""
    while at and not text:
        kind, value = doc.xref_get_key(at, "DA")
        text = value if kind == "string" else ""
        kind, parent = doc.xref_get_key(at, "Parent")
        at = int(parent.split()[0]) if kind == "xref" else None
    text = text or doc.xref_get_key(doc.pdf_catalog(), "AcroForm/DA")[1]
    size = re.search(r"([\d.]+)\s+Tf", text)
    colour = re.search(r"(?:[\d.]+\s+){1,4}(?:g|rg|k)\b", text)
    return float(size[1]) if size else 0.0, colour[0] if colour else "0 g"


def _set_choice(doc, widget, owner: int, field: dict, value: str) -> None:
    names = dict(field["options"])
    if value and value not in names and not field["free"]:
        raise PdfError("bad_object", "Diesen Wert hat das Feld nicht.")
    # Drawn from the value, but people should see the name that belongs to it.
    mupdf.pdf_set_choice_field_value(widget, names.get(value, value))


def _finish_choice(doc, page, owner: int, xref: int, field: dict, value: str) -> None:
    doc.xref_set_key(owner, "V", pymupdf.get_pdf_str(value))
    doc.xref_set_key(owner, "I", "null")
    widget = next(w for w in page.widgets() if w.xref == xref)
    if widget.field_type != pymupdf.PDF_WIDGET_TYPE_LISTBOX:
        return
    kind, ref = doc.xref_get_key(xref, "AP/N")
    if kind != "xref":
        return
    stream = int(ref.split()[0])
    x0, y0, x1, y1 = field["rect"]
    w, h = x1 - x0, y1 - y0
    size, colour = _da(doc, xref)
    size = size or 12
    step = size * 1.2
    rows = max(1, int((h - 4) / step))
    keys = [o[0] for o in field["options"]]
    at = keys.index(value) if value in keys else -1
    first = max(0, at - rows + 1)
    art = ["/Tx BMC q", f"1 1 {w - 2:g} {h - 2:g} re W n"]
    for k, (key, name) in enumerate(field["options"][first : first + rows]):
        y = h - 2 - (k + 1) * step
        if key == value:
            art.append(f"0.6 0.75 0.86 rg 1 {y:.2f} {w - 2:g} {step:.2f} re f")
        try:
            data = name.encode("cp1252")
        except UnicodeEncodeError as exc:
            raise PdfError("refused", "Diese Liste kann nicht ausgefüllt werden.") from exc
        art.append(f"BT {colour} /Helv {size:g} Tf 3 {y + 0.28 * step:.2f} Td <{data.hex()}> Tj ET")
    art.append("Q EMC")
    doc.xref_set_key(stream, "BBox", f"[0 0 {w:g} {h:g}]")
    if doc.xref_get_key(stream, "Resources/Font/Helv")[0] == "null":
        font = doc.get_new_xref()
        doc.update_object(
            font, "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"
        )
        doc.xref_set_key(stream, "Resources", f"<</Font<</Helv {font} 0 R>>>>")
    border = b""
    kind, value = doc.xref_get_key(xref, "MK/BC")
    if kind == "array" and (c := value.strip("[]").split()) and len(c) in (1, 3):
        op = "G" if len(c) == 1 else "RG"
        border = f"q {' '.join(c)} {op} 0.5 0.5 {w - 1:g} {h - 1:g} re S Q ".encode()
    doc.update_stream(stream, border + " ".join(art).encode())
