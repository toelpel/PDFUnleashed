"""Drawing, changing and removing form fields by hand.

The fields are ordinary AcroForm fields that every PDF program can fill. A new field is named after
the words beside it where there are any, like the fields ``form_maker`` finds by itself.
"""

from __future__ import annotations

import pymupdf

from . import blanks, form_maker, forms
from .errors import PdfError

mupdf = pymupdf.mupdf

KINDS = ("text", "lines", "check", "choice")
REQUIRED = 1 << 1
MIN_SIZE = 6.0  # points
BORDER = (0.55, 0.55, 0.55)  # drawn fields have no printed line around them
_FALLBACK = {"text": "Textfeld", "lines": "Textfeld", "check": "Kästchen", "choice": "Auswahl"}
DEFAULT_OPTIONS = ["Auswahl 1", "Auswahl 2"]


def add(doc: pymupdf.Document, pno: int, kind: str, rect: list[float]) -> dict:
    """A new field of ``kind`` in ``rect`` (page space)."""
    if kind not in KINDS:
        raise PdfError("bad_object", "Diese Art Formularfeld gibt es nicht.")
    page = doc[pno]
    box = _box(page, rect)
    taken = {w.field_name for p in doc for w in p.widgets() if w.field_name}
    name = form_maker._unique(_name(page, kind, box, taken), taken)
    w = pymupdf.Widget()
    w.rect = box
    w.field_name = name
    w.field_label = name  # what screen readers and field lists say
    w.border_width = 1
    w.border_color = BORDER
    w.fill_color = None
    if kind == "check":
        w.field_type = pymupdf.PDF_WIDGET_TYPE_CHECKBOX
        w.field_value = False
    elif kind == "choice":
        w.field_type = pymupdf.PDF_WIDGET_TYPE_COMBOBOX
        w.choice_values = list(DEFAULT_OPTIONS)
        w.text_font, w.text_fontsize = "Helv", 0
        w.field_value = ""
    else:
        w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        w.text_font, w.text_fontsize = "Helv", 0  # 0: as large as fits
        if kind == "lines":
            w.field_flags = forms.MULTILINE
            w.text_fontsize = 10
        w.field_value = ""
    made = page.add_widget(w)
    xref = made.xref
    _turn(doc, pno, xref)
    return {"xref": xref, "fields": forms.listing(doc[pno])}


def change(doc: pymupdf.Document, pno: int, xref: int, rect: list[float] | None = None,
           values: dict | None = None) -> dict:  # fmt: skip
    """Move or resize a field, or change what it is called and how it behaves."""
    page = doc[pno]
    w = _widget(page, xref)
    if rect is not None:
        w.rect = _box(page, rect)
    for key, value in (values or {}).items():
        _set(doc, w, key, value)
    w.update()
    _turn(doc, pno, xref)
    return {"xref": xref, "fields": forms.listing(doc[pno])}


def remove(doc: pymupdf.Document, pno: int, xref: int) -> dict:
    page = doc[pno]
    page.delete_widget(_widget(page, xref))
    return {"fields": forms.listing(doc[pno])}


# ------------------------------------------------------------------ helpers
def _widget(page: pymupdf.Page, xref: int) -> pymupdf.Widget:
    for w in page.widgets():
        if w.xref == xref:
            return w
    raise PdfError("no_object", "Dieses Feld gibt es nicht mehr.")


def _box(page: pymupdf.Page, rect: list[float]) -> pymupdf.Rect:
    box = pymupdf.Rect(rect).normalize() & page.rect
    if box.is_empty or box.width < MIN_SIZE or box.height < MIN_SIZE:
        raise PdfError("bad_object", "Das Feld ist zu klein oder liegt neben der Seite.")
    return box


def _name(page: pymupdf.Page, kind: str, box: pymupdf.Rect, taken: set[str]) -> str:
    label = ""
    if not page.rotation:  # words of a turned page run the other way
        words = [w for w in page.get_text("words") if not blanks._GAP.match(w[4])]
        place = {"rect": list(box), "kind": "check" if kind == "check" else "text"}
        label = form_maker._label(place, words)
    if label:
        return label
    n = 1
    while f"{_FALLBACK[kind]} {n}" in taken:
        n += 1
    return f"{_FALLBACK[kind]} {n}"


def _set(doc: pymupdf.Document, w: pymupdf.Widget, key: str, value) -> None:
    shared = doc.xref_get_key(w.xref, "Parent")[0] != "null"
    flags = w.field_flags or 0
    match key:
        case "name":
            name = str(value).replace(".", " ").strip()
            if not name or len(name) > 120:
                raise PdfError("bad_object", "Ein Feld braucht einen Namen.")
            if name == w.field_name:
                return
            if shared:
                raise PdfError("unsupported", "Dieses Feld gehört zu einer Gruppe; sein Name "
                               "lässt sich hier nicht ändern.")  # fmt: skip
            taken = {x.field_name for p in doc for x in p.widgets() if x.xref != w.xref}
            if name in taken:
                raise PdfError("bad_object", "Ein anderes Feld heisst schon so.")
            w.field_name = name
        case "tip":
            w.field_label = str(value).strip()[:200]
        case "required":
            w.field_flags = flags | REQUIRED if value else flags & ~REQUIRED
        case "read_only":
            w.field_flags = flags | forms.READ_ONLY if value else flags & ~forms.READ_ONLY
        case "lines" if w.field_type == pymupdf.PDF_WIDGET_TYPE_TEXT:
            w.field_flags = flags | forms.MULTILINE if value else flags & ~forms.MULTILINE
        case "max" if w.field_type == pymupdf.PDF_WIDGET_TYPE_TEXT:
            w.text_maxlen = max(0, min(int(value), 10_000))
        case "size" if w.field_type in (pymupdf.PDF_WIDGET_TYPE_TEXT, *_CHOICES):
            w.text_fontsize = max(0.0, min(float(value), 72.0))
        case "options" if w.field_type in _CHOICES:
            options = [str(o).strip() for o in value if str(o).strip()]
            if not options:
                raise PdfError("bad_object", "Eine Auswahlliste braucht mindestens einen Eintrag.")
            w.choice_values = options[:500]
            if w.field_value and w.field_value not in options:
                w.field_value = ""
        case "free" if w.field_type == pymupdf.PDF_WIDGET_TYPE_COMBOBOX:
            w.field_flags = flags | forms.EDITABLE if value else flags & ~forms.EDITABLE
        case _:
            raise PdfError("bad_object", "Diese Eigenschaft hat das Feld nicht.")


_CHOICES = (pymupdf.PDF_WIDGET_TYPE_COMBOBOX, pymupdf.PDF_WIDGET_TYPE_LISTBOX)


def _turn(doc: pymupdf.Document, pno: int, xref: int) -> None:
    """On a turned page, the field turns with it, so that its text reads upright."""
    rotation = doc[pno].rotation
    if not rotation:
        return
    doc.xref_set_key(xref, "MK/R", str(rotation))
    page = doc[pno]
    _widget(page, xref).update()  # draws it again, now turned
