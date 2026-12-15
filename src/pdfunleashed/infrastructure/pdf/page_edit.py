"""Changes to what a page shows. Every one is checked: nothing else on the page may change."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pymupdf

from . import (
    annotations,
    fonts,
    form_design,
    images,
    redaction,
    symbols,
    system_fonts,
    text_flow,
    text_section,
)
from .errors import PdfError
from .font_codec import FontUnsupported
from .objects import PageContent, pdf_to_page
from .resources import PageState, set_resource
from .text_edit import EditRefused, Substitute, edit_text

CHECK_PIXELS = 1_500_000

LABELS = {
    "text": "Text ersetzen",
    "scan_text": "Text im Scan ersetzen",
    "paragraph": "Absatz ändern",
    "section": "Abschnitt umschreiben",
    "move_text": "Text verschieben",
    "replace": "Text ersetzen",
    "add": "Objekt hinzufügen",
    "update": "Objekt ändern",
    "style": "Aussehen ändern",
    "resize_picture": "Bild ändern",
    "crop_picture": "Bild zuschneiden",
    "remove": "Objekte löschen",
    "move": "Objekte verschieben",
    "place": "Position und Grösse ändern",
    "order": "Objekt anordnen",
    "image_replace": "Bild ersetzen",
    "markup": "Text markieren",
    "cut": "Bereich ausschneiden",
    "clean": "Scan aufräumen",
    "redact": "Zum Schwärzen markieren",
    "note": "Kommentar hinzufügen",
    "stamp": "Stempel hinzufügen",
    "measure": "Messung ins PDF übernehmen",
    "field_add": "Formularfeld hinzufügen",
    "field_change": "Formularfeld ändern",
    "field_remove": "Formularfeld löschen",
    "annot_text": "Kommentar ändern",
    "annot_colour": "Farbe ändern",
}


# ------------------------------------------------------------------ reading
def describe(doc: pymupdf.Document, pno: int) -> dict:
    """Everything on a page that can be selected or edited, in page space."""
    page = doc[pno]
    content = PageContent.load(doc, pno)
    objects, scanned = [], []
    for obj in content.objects:
        if obj["type"] == "ocr":
            scanned += _scan_lines(content, obj)
            continue
        m = content.to_page(obj)
        objects.append({k: v for k, v in obj.items() if k not in ("_x", "m")} | {
            "frame": [m.a, m.b, m.c, m.d, m.e, m.f],
            "rect": list(m.apply_rect(obj["box"])),
        })  # fmt: skip
    to_page = pdf_to_page(page)
    pictures = [
        {"index": i, "rect": list(hit.ctm.then(to_page).apply_rect((0, 0, 1, 1)))}
        for i, hit in enumerate(images.find_images(content))
    ]
    return {
        "paras": text_section.paragraphs(doc, pno),
        "objects": objects,
        "images": pictures,
        "annots": annotations.listing(page),
        "runs": _text_runs(page, [o for o in objects if o["type"] == "text"]) + scanned,
    }


def _scan_lines(content: PageContent, layer: dict) -> list[dict]:
    """Recognised lines: they are clicked and edited like real text."""
    from .scan_edit import lines, quad

    m, out = content.to_page(layer), []
    for number, words in lines(layer["words"]).items():
        points = [m.apply(*p) for p in quad(words)]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        out.append({
            "text": " ".join(w["t"] for w in words), "scan": number,
            "rect": [round(v, 2) for v in (min(xs), min(ys), max(xs), max(ys))],
            "origin": [round(v, 2) for v in points[3]], "size": 0, "font": "Scan",
            "color": "#000000", "code": "helv", "dir": [1, 0],
        })  # fmt: skip
    return out


def _scan_text(doc, pno, **args):
    from .scan_edit import edit_line

    return edit_line(doc, pno, **args)


def _text_runs(page: pymupdf.Page, own: list[dict]) -> list[dict]:
    """Pieces of one line in one style: what a click offers for editing."""
    flags = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP
    # Slanted text (watermarks) lies across other text: there only slanted runs are its own.
    mine = [(pymupdf.Rect(o["rect"]), all(abs(v) > 1e-3 for v in o["frame"][:4])) for o in own]
    out = []
    blocks = page.get_text("rawdict", flags=flags)["blocks"]
    symbols.mend(page, [
        span["chars"] for b in blocks for ln in b.get("lines", ()) for span in ln["spans"]
    ])  # fmt: skip
    for block in blocks:
        for line in block.get("lines", ()):
            last = None
            for span in line["spans"]:
                style = (span["font"], round(span["size"], 2), span["color"])
                if last and last["style"] == style:
                    last["chars"] += span["chars"]
                else:
                    last = {"style": style, "chars": list(span["chars"]), "dir": line["dir"],
                            "flags": span["flags"]}  # fmt: skip
                    out.append(last)
    hidden = _invisible(page)
    runs = []
    for run in out:
        chars = run["chars"]
        while chars and chars[0]["c"].isspace():
            chars.pop(0)
        while chars and chars[-1]["c"].isspace():
            chars.pop()
        if not chars:
            continue
        rect = pymupdf.Rect(chars[0]["bbox"])
        for c in chars[1:]:
            rect |= pymupdf.Rect(c["bbox"])
        if tuple(round(v) for v in chars[0]["origin"]) in hidden:
            continue  # a recognised word; what is seen is a picture
        middle = (rect.tl + rect.br) / 2
        slanted = all(abs(v) > 1e-3 for v in run["dir"])
        if any(r.contains(middle) and slanted == s for r, s in mine):
            continue  # text objects are edited as objects
        font, size, colour = run["style"]
        runs.append({
            "text": "".join(c["c"] for c in chars), "rect": [round(v, 2) for v in rect],
            "origin": [round(v, 2) for v in chars[0]["origin"]], "size": size,
            "font": font.split("+")[-1], "color": f"#{colour:06x}",
            "code": fonts.similar(font, run["flags"]), "dir": list(run["dir"]),
        })  # fmt: skip
    return runs


def _invisible(page: pymupdf.Page) -> set[tuple[int, int]]:
    """Where characters start that nobody sees, such as recognised text."""
    return {
        (round(c[2][0]), round(c[2][1]))
        for span in page.get_texttrace() if span["type"] == 3 for c in span["chars"]
    }  # fmt: skip


# ------------------------------------------------------------------ changing
def apply(doc: pymupdf.Document, pno: int, action: str, args: dict) -> dict:
    """Run one action on the open, unsaved document.

    On any error the caller must drop the document's unsaved state.
    Returns what happened, e.g. the ids of new objects.
    """
    handler = _ACTIONS.get(action)
    if handler is None:
        raise PdfError("unknown_op", "Unbekannte Anfrage.")
    try:
        return handler(doc, pno, **args) or {}
    except text_flow.NoRoom as exc:
        raise PdfError("no_room", str(exc)) from exc
    except EditRefused as exc:
        raise PdfError("refused", str(exc)) from exc
    except FontUnsupported as exc:
        raise PdfError("font", str(exc)) from exc


def _replace_text(doc, pno, needle, replacement, x, y, code="", font="", substitute=False):
    stand_in = None
    if substitute and (file := system_fonts.find(font)):
        xref = system_fonts.embed(doc, file, set(needle + replacement))
        set_resource(doc, doc.page_xref(pno), "Font", f"PSW{xref}", f"{xref} 0 R")
        name = system_fonts.usable_name(Path(file))
        stand_in = Substitute(f"PSW{xref}", system_fonts.load(file), name)
    elif substitute:
        stand_in = Substitute(fonts.use_font(doc, doc[pno], code), fonts.font(code))
    signs = [c for c in symbols.split(needle + replacement)
             if symbols.is_emoji(c) or symbols.is_sign(c)]  # fmt: skip
    state = PageState(doc, pno)
    try:
        rects = edit_text(doc, pno, needle, replacement, near=(x, y), substitute=stand_in)
    except EditRefused, FontUnsupported:
        if not signs:
            raise
        state.restore()  # the block knows how to draw them
        text_flow.replace_in_block(
            doc, pno, [(x, y, needle)], replacement, substitute=substitute
        )  # fmt: skip
        return {"rects": []}
    return {"rects": [list(r) for r in rects]}


def _paragraph(doc, pno, **args):
    return text_flow.edit_block(doc, pno, **args)


def _section(doc, pno, rect, old, text):
    return text_section.rewrite(doc, pno, rect, old, text)


def _move_text(doc, pno, **args):
    return text_section.move(doc, pno, **args)


def _replace_hits(doc, pno, hits, replacement, substitute=False):
    from .replacing import replace_on_page

    found = replace_on_page(doc, pno, hits, replacement, substitute)
    for answer in found:
        if "problem" in answer and len(found) == 1:
            raise PdfError(answer["code"], answer["problem"])
    return {"answers": found}


def _snapshot(doc, pno, pixels: int = CHECK_PIXELS) -> pymupdf.Pixmap:
    page = doc[pno]
    area = max(1.0, page.rect.width * page.rect.height)
    scale = min(1.5, (pixels / area) ** 0.5)
    return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)


BLEND_TOLERANCE = 2  # of 255 per channel


def _guarded(
    doc, pno, content: PageContent, change: Callable[[], list], pixels: int = CHECK_PIXELS,
    tolerance: int = 0,
):  # fmt: skip
    """Store what ``change`` did and prove that only the areas it returns look different."""
    before = _snapshot(doc, pno, pixels)
    areas = change()
    content.store()
    after = _snapshot(doc, pno, pixels)
    page = doc[pno]
    scale = before.width / max(1.0, page.rect.width)
    masks = []
    for area in areas:
        r = pymupdf.Rect(area) * page.rotation_matrix * pymupdf.Matrix(scale, scale)
        r.normalize()
        box = (r.x0 - 2, r.y0 - 2, r.x1 + 3, r.y1 + 3)
        masks.append([
            int(min(max(v, 0), limit))
            for v, limit in zip(box, (before.width, before.height) * 2, strict=True)
        ])  # fmt: skip
    if strays(before, after, masks, tolerance):
        raise EditRefused("Andere Inhalte der Seite würden sich verändern.")


def strays(a: pymupdf.Pixmap, b: pymupdf.Pixmap, masks, tolerance: int = 0) -> int:
    """Rows that differ outside the masks by more than ``tolerance`` per channel."""
    if (a.width, a.height, a.n) != (b.width, b.height, b.n):
        return max(a.height, b.height)
    sa, sb, n, count = a.samples, b.samples, a.n, 0
    for y in range(a.height):
        at = y * a.stride
        ra, rb = sa[at : at + a.width * n], sb[at : at + a.width * n]
        if ra == rb:
            continue
        ra, rb = bytearray(ra), bytearray(rb)
        for x0, y0, x1, y1 in masks:
            if y0 <= y < y1 and x1 > x0:
                ra[x0 * n : x1 * n] = rb[x0 * n : x1 * n] = bytes((x1 - x0) * n)
        if ra != rb and any(abs(p - q) > tolerance for p, q in zip(ra, rb, strict=True)):
            count += 1
    return count


def _add(doc, pno, objects: list[dict]):
    content = PageContent.load(doc, pno)
    made: list[str] = []

    def change():
        areas = []
        for obj in objects:
            obj = dict(obj)
            path = obj.pop("path", None)
            clone = obj.pop("clone", None)
            if path:
                _embed(doc, pno, obj, Path(path))
            elif clone:
                obj = _clone(content, obj, **clone)
            stored = content.put(obj)
            made.append(stored["id"])
            areas.append(content.bounds(stored))
        return areas

    # A picture with transparency makes MuPDF blend the whole page, which shifts the edges
    # of other text by one level. Real changes to other content differ far more than that.
    pictures = any(o.get("path") or o.get("clone") for o in objects)
    _guarded(doc, pno, content, change, tolerance=BLEND_TOLERANCE if pictures else 0)
    return {"made": made}


def _clone(content: PageContent, obj: dict, page: int, id="", picture=None) -> dict:
    """A copy of an object or picture, possibly from another page."""
    doc = content.doc
    if picture is not None:
        other = PageContent.load(doc, page)
        name = images.find_images(other)[picture].name
        source = images.describe_image(other, picture)
    else:
        source = (content if page == content.pno else PageContent.load(doc, page)).find(id)
        name = source.get("image")
    if page != content.pno:
        source = {k: v for k, v in source.items() if k != "m"}
        if name:
            xref = next(i[0] for i in doc[page].get_images(full=True) if i[7] == name)
            source["image"] = f"PSI{xref}"
            set_resource(doc, content.xref, "XObject", source["image"], f"{xref} 0 R")
    return {k: v for k, v in source.items() if k not in ("_x", "id")} | obj


def _embed(doc, pno, obj: dict, path: Path) -> None:
    from .document import _read_image

    data, w, h, dpi, turn = _read_image(path)
    obj["image"] = images.add_image_resource(doc, pno, data)
    # Counter-clockwise turn that shows a photo upright, as unit square -> box.
    obj["unit"] = {0: [1, 0, 0, -1, 0, 1], 90: [0, -1, -1, 0, 1, 1],
                   180: [-1, 0, 0, 1, 1, 0], 270: [0, 1, 1, 0, 0, 0]}[turn]  # fmt: skip
    if turn % 180:
        w, h = h, w
    page = doc[pno].rect
    x0, y0, x1, y1 = obj.pop("box", None) or (0, 0, 0, 0)
    if x1 - x0 < 8 or y1 - y0 < 8:  # a click: natural size, at most 60 % of the page
        s = min(72 / dpi, page.width * 0.6 / w, page.height * 0.6 / h)
        bw, bh = w * s, h * s
        x0 = min(max(0, x0 - bw / 2), page.width - bw)
        y0 = min(max(0, y0 - bh / 2), page.height - bh)
    else:
        s = min((x1 - x0) / w, (y1 - y0) / h)
        bw, bh = w * s, h * s
    obj["box"] = [x0, y0, x0 + bw, y0 + bh]


def _update(doc, pno, id: str, values: dict):
    content = PageContent.load(doc, pno)

    def change():
        old = content.find(id)
        area = content.bounds(old)
        new = content.put({**old, **values, "id": id, "type": old["type"]})
        return [area, content.bounds(new)]

    _guarded(doc, pno, content, change)
    return {"made": [id]}


def _style(doc, pno, ids: list[str], values: dict):
    content = PageContent.load(doc, pno)

    def change():
        areas = []
        for oid in ids:
            old = content.find(oid)
            areas += [content.bounds(old), content.bounds(content.put({**old, **values}))]
        return areas

    _guarded(doc, pno, content, change)
    return {"made": ids}


def _adopt(doc, pno, index: int) -> str:
    """Make a picture of the page movable, if that does not change how it looks."""
    content = PageContent.load(doc, pno)
    before = _snapshot(doc, pno)
    obj = images.adopt_image(content, index)
    content.store()
    if strays(before, _snapshot(doc, pno), [], tolerance=6):
        raise EditRefused(
            "Dieses Bild ist mit anderen Inhalten verbunden oder überdeckt und lässt sich nicht "
            "bewegen. Löschen und Ersetzen sind möglich."
        )
    return obj["id"]


def _move(doc, pno, dx=0.0, dy=0.0, ids=(), annots=(), pictures=(), boxes=None):
    """Move by a page-space distance; ``boxes`` gives new frame boxes by id instead."""
    made = list(ids)
    # Adopting removes a picture from the list, so later ones move up: go from the back.
    made += [_adopt(doc, pno, i) for i in sorted(pictures, reverse=True)]
    content = PageContent.load(doc, pno)

    def change():
        areas = []
        for oid in made:
            old = content.find(oid)
            areas.append(content.bounds(old))
            m = content.to_page(old)
            # Page-space distance in the object's own frame.
            fx = (dx * m.d - dy * m.c) / (m.a * m.d - m.b * m.c)
            fy = (dy * m.a - dx * m.b) / (m.a * m.d - m.b * m.c)
            x0, y0, x1, y1 = old["box"]
            new = content.put({**old, "box": [x0 + fx, y0 + fy, x1 + fx, y1 + fy]})
            areas.append(content.bounds(new))
        return areas

    if made:
        _guarded(doc, pno, content, change)
    page = doc[pno]
    for xref in annots:
        annotations.move(page, xref, dx, dy)
    return {"made": made}


def _place(doc, pno, ids=(), pictures=(), rects=()):
    """Give objects and pictures of the page new page-space rectangles, in one step.

    ``rects`` belong to ``ids`` first, then to ``pictures``.
    """
    if len(rects) != len(ids) + len(pictures):
        raise EditRefused("Die Angaben passen nicht zur Auswahl.")
    wanted = list(zip(ids, rects[: len(ids)], strict=True))
    by_picture = dict(zip(pictures, rects[len(ids) :], strict=True))
    # Adopting removes a picture from the list, so later ones move up: go from the back.
    for index in sorted(pictures, reverse=True):
        wanted.append((_adopt(doc, pno, index), by_picture[index]))
    content = PageContent.load(doc, pno)

    def change():
        areas = []
        for oid, rect in wanted:
            old = content.find(oid)
            areas.append(content.bounds(old))
            m = content.to_page(old)
            x0, y0, x1, y1 = old["box"]
            was = m.apply_rect((x0, y0, x1, y1))
            if all(abs((rect[i + 2] - rect[i]) - (was[i + 2] - was[i])) < 0.01 for i in (0, 1)):
                # Only moved: a turned object keeps its size instead of filling its outline.
                inv = m.inverted()
                ax, ay = inv.apply(was[0], was[1])
                bx, by = inv.apply(rect[0], rect[1])
                box = [x0 + bx - ax, y0 + by - ay, x1 + bx - ax, y1 + by - ay]
            else:
                box = list(m.inverted().apply_rect(tuple(rect)))
            values = {"box": box}
            resized = (
                abs((box[2] - box[0]) - (x1 - x0)) > 0.01
                or abs((box[3] - box[1]) - (y1 - y0)) > 0.01
            )
            if old["type"] == "text" and resized:
                values["fit"] = False
            areas.append(content.bounds(content.put({**old, **values})))
        return areas

    if wanted:
        _guarded(doc, pno, content, change)
    return {"made": [oid for oid, _ in wanted]}


def _resize_picture(doc, pno, index: int, rect: list[float]):
    """Adopt a picture and give it a new page-space rectangle."""
    oid = _adopt(doc, pno, index)
    content = PageContent.load(doc, pno)
    obj = content.find(oid)
    box = content.to_page(obj).inverted().apply_rect(tuple(rect))
    return _update(doc, pno, oid, {"box": list(box)})


def _crop_picture(doc, pno, index: int, crop: list[float], box: list[float]):
    oid = _adopt(doc, pno, index)
    content = PageContent.load(doc, pno)
    frame = content.to_page(content.find(oid)).inverted().apply_rect(tuple(box))
    return _update(doc, pno, oid, {"crop": crop, "box": list(frame)})


def _remove(doc, pno, ids=(), annots=(), pictures=()):
    content = PageContent.load(doc, pno)

    def change():
        areas = [content.bounds(content.remove(oid)) for oid in ids]
        to_page = pdf_to_page(doc[pno])
        for i in sorted(pictures, reverse=True):
            hit = images.find_images(content)[i]
            areas.append(hit.ctm.then(to_page).apply_rect((0, 0, 1, 1)))
            images.remove_image(content, i)
        return areas

    if ids or pictures:
        _guarded(doc, pno, content, change)
    page = doc[pno]
    for xref in annots:
        annotations.remove(page, xref)


def _order(doc, pno, ids: list[str], front: bool):
    content = PageContent.load(doc, pno)

    def change():
        chosen = [content.find(i) for i in ids]
        rest = [o for o in content.objects if o not in chosen]
        content.objects = [*rest, *chosen] if front else [*chosen, *rest]
        return [content.bounds(o) for o in chosen]

    _guarded(doc, pno, content, change)
    return {"made": ids}


def _image_replace(doc, pno, path: str, id: str | None = None, index: int | None = None):
    from .document import _read_image

    content = PageContent.load(doc, pno)
    if id is not None:
        old = content.find(id)
        source: dict = {}
        x0, y0, x1, y1 = old["box"]
        _embed(doc, pno, source := {"box": [x0, y0, x1, y1]}, Path(path))
        sx0, sy0, sx1, sy1 = source["box"]  # fitted: centre it in the old place
        ox, oy = (x1 - x0 - (sx1 - sx0)) / 2, (y1 - y0 - (sy1 - sy0)) / 2

        def change():
            area = content.bounds(old)
            new = content.put({**old, **source, "crop": [0, 0, 1, 1],
                               "box": [sx0 + ox, sy0 + oy, sx1 + ox, sy1 + oy]})  # fmt: skip
            content.forget_image(old["image"])
            return [area, content.bounds(new)]

        _guarded(doc, pno, content, change)
        return {"made": [id]}
    data, w, h, _, turn = _read_image(Path(path))
    if turn:
        raise PdfError("unsupported", "Bitte das Foto zuerst gedreht speichern.")
    name = images.add_image_resource(doc, pno, data)

    def swap():
        hits = images.find_images(content)
        area = hits[index].ctm.then(pdf_to_page(doc[pno]))
        images.replace_image(content, index, name, w, h)
        return [area.apply_rect((0, 0, 1, 1))]

    _guarded(doc, pno, content, swap)
    return {}


def _markup(doc, pno, kind, rects, colour):
    return {"annot": annotations.add_markup(doc[pno], kind, rects, colour)}


def _redact(doc, pno, rects):
    return {"annots": redaction.add_marks(doc[pno], rects)}


def _cut(doc, pno, rect):
    redaction.cut(doc, pno, rect)


def _note(doc, pno, x, y, text):
    return {"annot": annotations.add_note(doc[pno], x, y, text)}


def _stamp(doc, pno, x, y, text, colour):
    return {"annot": annotations.add_stamp(doc[pno], x, y, text, colour)}


def _measure(doc, pno, items, colour):
    made = []
    for item in items:
        made += annotations.add_measure(
            doc[pno], item["kind"], item["points"], item["text"], colour
        )
    return {"annots": made}


def _field_add(doc, pno, kind, rect):
    return form_design.add(doc, pno, kind, rect)


def _field_change(doc, pno, xref, rect=None, values=None):
    return form_design.change(doc, pno, xref, rect, values)


def _field_remove(doc, pno, xref):
    return form_design.remove(doc, pno, xref)


def _annot_text(doc, pno, xref, text):
    annotations.set_text(doc[pno], xref, text)
    return {"annot": xref}


def _annot_colour(doc, pno, xref, colour):
    annotations.set_colour(doc[pno], xref, colour)
    return {"annot": xref}


def _repeated(doc, pno, role, items, values):
    from .page_layout import put_repeated

    return put_repeated(doc, pno, role, items, values)


def _crop_page(doc, pno, margins):
    from .page_layout import crop

    crop(doc, pno, margins)


def _clean(doc, pno, angle=0.0, white=False):
    from .scan_clean import clean

    clean(doc, pno, angle, white)


_ACTIONS = {
    "measure": _measure,
    "field_add": _field_add,
    "field_change": _field_change,
    "field_remove": _field_remove,
    "clean": _clean,
    "text": _replace_text,
    "scan_text": _scan_text,
    "paragraph": _paragraph,
    "section": _section,
    "move_text": _move_text,
    "replace": _replace_hits,
    "add": _add,
    "update": _update,
    "style": _style,
    "move": _move,
    "place": _place,
    "resize_picture": _resize_picture,
    "crop_picture": _crop_picture,
    "remove": _remove,
    "order": _order,
    "image_replace": _image_replace,
    "markup": _markup,
    "cut": _cut,
    "redact": _redact,
    "note": _note,
    "stamp": _stamp,
    "annot_text": _annot_text,
    "annot_colour": _annot_colour,
    "repeated": _repeated,
    "crop_page": _crop_page,
}
