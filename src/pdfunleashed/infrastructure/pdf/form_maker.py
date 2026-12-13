"""Real form fields from the empty places of a form as printed (lines, gaps, boxes).

Anyone can then fill the form in any PDF program. The places are the ones ``blanks.find`` offers
for filling in; each field is named after the words next to it, so that lists of fields and
screen readers say «Name», not «Feld 1».
"""

from __future__ import annotations

import re

import pymupdf

from . import blanks
from .errors import PdfError

MAX_LABEL = 40
_TRIM = re.compile(r"[\s:.…_*]+$")


def make(doc: pymupdf.Document) -> dict:
    """Fields on every page that has none yet. Pages turned sideways are left out."""
    taken = {w.field_name for page in doc for w in page.widgets() if w.field_name}
    made, pages, turned = 0, [], []
    for page in doc:
        if page.first_widget:
            continue
        places = blanks.find(page)
        if not places:
            continue
        if page.rotation:
            # The text would run along the paper, not along the screen.
            turned.append(page.number)
            continue
        words = [w for w in page.get_text("words") if not blanks._GAP.match(w[4])]
        for place in places:
            name = _unique(_label(place, words) or _fallback(place, made), taken)
            _add(page, place, name)
            made += 1
        pages.append(page.number)
    if not made:
        if turned:
            raise PdfError("unsupported", "Auf quer gedrehten Seiten lassen sich noch keine "
                           "Felder erstellen.")  # fmt: skip
        raise PdfError("nothing", "Es wurden keine leeren Linien oder Kästchen gefunden.")
    return {"fields": made, "pages": pages, "turned": turned}


def _add(page: pymupdf.Page, place: dict, name: str) -> None:
    w = pymupdf.Widget()
    w.rect = pymupdf.Rect(place["rect"])
    w.field_name = name
    w.field_label = name  # what screen readers and field lists say
    if place["kind"] == "check":
        w.field_type = pymupdf.PDF_WIDGET_TYPE_CHECKBOX
        w.field_value = False
    else:
        w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        w.text_font = "Helv"
        w.text_fontsize = place["size"] or 0  # 0: as large as fits
        w.field_value = ""
    w.border_width = 0  # the printed line or box is the border
    w.fill_color = None
    page.add_widget(w)


def _label(place: dict, words: list) -> str:
    r = pymupdf.Rect(place["rect"])
    if place["kind"] == "check":  # the text right of the box
        row = [w for w in words if w[0] >= r.x1 - 1 and _same_line(w, r)]
        row.sort(key=lambda w: w[0])
        return _join(_run(row, r.x1, forward=True))
    row = [w for w in words if w[2] <= r.x0 + 2 and _same_line(w, r)]
    row.sort(key=lambda w: -w[2])
    text = _join(reversed(_run(row, r.x0, forward=False)))
    if text:
        return text
    above = [w for w in words if r.y0 - 22 <= w[3] <= r.y0 + 2 and w[0] < r.x1 and w[2] > r.x0 - 4]
    above.sort(key=lambda w: (round(w[3]), w[0]))
    line = [w for w in above if round(w[3]) == round(above[-1][3])] if above else []
    return _join(sorted(line, key=lambda w: w[0]))


def _same_line(w, r: pymupdf.Rect) -> bool:
    top, bottom = w[1], w[3]
    return bottom > r.y0 + 0.3 * r.height and top < r.y1 + 4


def _run(row: list, edge: float, forward: bool) -> list:
    """Words next to the place, up to the first wide gap."""
    out = []
    for w in row:
        gap = w[0] - edge if forward else edge - w[2]
        if gap > 18:
            break
        out.append(w)
        edge = w[2] if forward else w[0]
    return out


def _join(words) -> str:
    text = _TRIM.sub("", " ".join(w[4] for w in words)).strip()
    if len(text) > MAX_LABEL:
        text = text[:MAX_LABEL].rsplit(" ", 1)[0]
    return text


def _fallback(place: dict, made: int) -> str:
    return f"{'Kästchen' if place['kind'] == 'check' else 'Feld'} {made + 1}"


def _unique(name: str, taken: set[str]) -> str:
    name = name.replace(".", " ").strip()  # a dot would make it part of another field
    candidate, n = name, 1
    while candidate in taken:
        n += 1
        candidate = f"{name} {n}"
    taken.add(candidate)
    return candidate
