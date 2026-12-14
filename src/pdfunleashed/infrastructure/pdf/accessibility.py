"""What keeps a PDF from being read aloud and navigated, and the parts that can be put right here.

The checks follow the machine-checkable parts of PDF/UA (ISO 14289-1) and WCAG 2: tags, title,
language, text instead of pictures of text, descriptions of figures and form fields, tab order and
the permission for assistive technology. Tags themselves cannot be made here: a structure guessed
from the look of a page would claim a reading order nobody checked (ADR-0015).
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterator

import pymupdf

from pdfunleashed.domain import language_tags

from .content_stream import ContentStreamError, operations
from .errors import PdfError
from .text_layer import kind as page_kind

MOST_PAGES = 500  # pages read for text; the rest are counted as fine
MOST_ELEMENTS = 100_000  # structure elements walked
MOST_FIGURES = 200  # listed with their place, to be described
_ROLE = re.compile(r"/([^\s/<>\[\]()]+)\s*/([^\s/<>\[\]()]+)")
_REF = re.compile(r"(\d+) 0 R")
# Words that are frequent in one language and rare in the others.
_WORDS = {
    "de": {"und", "der", "die", "das", "nicht", "mit", "ist", "für", "auf", "sie", "ein", "eine"},
    "fr": {"et", "le", "la", "les", "des", "est", "pour", "une", "dans", "pas", "qui", "avec"},
    "it": {"e", "il", "di", "che", "la", "per", "non", "una", "sono", "del", "della", "con"},
    "en": {"and", "the", "of", "to", "is", "for", "with", "that", "this", "are", "not", "you"},
}


def look(doc: pymupdf.Document) -> dict:
    """Everything that stands in the way of assistive technology."""
    cat = doc.pdf_catalog()
    meta = doc.metadata or {}
    root = _ref(doc.xref_get_key(cat, "StructTreeRoot"))
    marked = doc.xref_get_key(cat, "MarkInfo/Marked") == ("bool", "true")
    figures = _figures(doc, root) if root else []
    scanned, unreadable = [], []
    for n in range(min(doc.page_count, MOST_PAGES)):
        page = doc[n]
        what = page_kind(doc, n)[0]
        if what == "scan":
            scanned.append(n)
        elif what == "text" and _garbled(page.get_text()):
            unreadable.append(n)
    tabs = [n for n in range(doc.page_count) if _wants_tabs(doc, n)]
    fields, unnamed = 0, 0
    for page in doc:
        for w in page.widgets():
            fields += 1
            unnamed += not (w.field_label or "").strip()
    encrypted = bool(meta.get("encryption"))
    return {
        "tagged": bool(root) and marked,
        "structure": bool(root),
        "title": (meta.get("title") or "").strip(),
        "shows_title": doc.xref_get_key(cat, "ViewerPreferences/DisplayDocTitle")
        == ("bool", "true"),
        "language": _string(doc.xref_get_key(cat, "Lang")),
        "suggested_title": _suggested_title(doc),
        "suggested_language": _suggested_language(doc),
        "pages": doc.page_count,
        "scanned": scanned,
        "unreadable": unreadable,
        "figures": figures,
        "fields": fields,
        "unnamed_fields": unnamed,
        "tabs": tabs if root else [],
        "blocked": encrypted and not doc.permissions & pymupdf.PDF_PERM_ACCESSIBILITY,
    }


def fix(doc: pymupdf.Document, wanted: dict) -> None:
    """Put right what was chosen: ``title``, ``language``, ``alt`` {xref: text}, ``tabs``,
    ``marked`` (tags that are there count)."""
    cat = doc.pdf_catalog()
    if wanted.get("marked"):
        if not _ref(doc.xref_get_key(cat, "StructTreeRoot")):
            raise PdfError("untagged", "Dieses PDF hat keine Tags.")
        doc.xref_set_key(cat, "MarkInfo", "<</Marked true>>")
    if (title := wanted.get("title")) is not None:
        title = " ".join(str(title).split())
        if not title:
            raise PdfError("bad_title", "Der Titel darf nicht leer sein.")
        meta = {k: v for k, v in (doc.metadata or {}).items()
                if v and k not in ("format", "encryption")}  # fmt: skip
        doc.set_metadata({**meta, "title": title, "modDate": pymupdf.get_pdf_now()})
        doc.del_xml_metadata()  # it repeats the old title, and viewers prefer it
        if doc.xref_get_key(cat, "ViewerPreferences")[0] == "xref":
            prefs = _ref(doc.xref_get_key(cat, "ViewerPreferences"))
            doc.xref_set_key(prefs, "DisplayDocTitle", "true")
        else:
            doc.xref_set_key(cat, "ViewerPreferences/DisplayDocTitle", "true")
    if (language := wanted.get("language")) is not None:
        if not language_tags.valid(language):
            raise PdfError("bad_language", "Diese Sprachangabe ist ungültig, z. B. de-CH.")
        doc.xref_set_key(cat, "Lang", pymupdf.get_pdf_str(language))
    alt = {int(k): " ".join(str(v).split()) for k, v in (wanted.get("alt") or {}).items()}
    if alt:
        root = _ref(doc.xref_get_key(cat, "StructTreeRoot"))
        known = {f["xref"] for f in _figures(doc, root)} if root else set()
        if not set(alt) <= known:
            raise PdfError("bad_figure", "Diese Abbildung gibt es im Dokument nicht mehr.")
        for xref, text in alt.items():
            doc.xref_set_key(xref, "Alt", pymupdf.get_pdf_str(text) if text else "null")
    if wanted.get("tabs"):
        for n in range(doc.page_count):
            if _wants_tabs(doc, n):
                doc.xref_set_key(doc.page_xref(n), "Tabs", "/S")


# ------------------------------------------------------------ structure
def _figures(doc: pymupdf.Document, root: int) -> list[dict]:
    """Every figure of the structure tree, with its description and where it is shown."""
    roles = _roles(doc, root)
    pages = {doc.page_xref(n): n for n in range(doc.page_count)}
    out: list[dict] = []
    wanted: dict[int, dict[int, dict]] = {}  # page -> MCID -> figure
    for xref, page in _elements(doc, root):
        tag = _name(doc.xref_get_key(xref, "S"))
        if roles.get(tag, tag) != "Figure":
            continue
        n = pages.get(page, -1) if page else -1
        alt = _string(doc.xref_get_key(xref, "Alt")) or _string(
            doc.xref_get_key(xref, "ActualText")
        )
        figure = {"xref": xref, "page": n, "alt": alt.strip(), "rect": None}
        out.append(figure)
        for mcid, on in _contents(doc, xref, page):
            if (m := pages.get(on, -1)) >= 0:
                wanted.setdefault(m, {})[mcid] = figure
    for n, by_mcid in list(wanted.items())[:MOST_FIGURES]:
        for mcid, rect in _marked_areas(doc, n, set(by_mcid)).items():
            figure = by_mcid[mcid]
            if figure["page"] < 0:
                figure["page"] = n
            if figure["page"] == n:
                box = pymupdf.Rect(rect) | (figure["rect"] or rect)
                figure["rect"] = [round(v, 1) for v in box]
    return out


def _roles(doc: pymupdf.Document, root: int) -> dict[str, str]:
    """Own tag names mapped to standard ones, followed to the end."""
    kind, value = doc.xref_get_key(root, "RoleMap")
    if kind == "xref":
        value = doc.xref_object(_ref((kind, value)), compressed=True)
    elif kind != "dict":
        return {}
    pairs = {_unescape(a): _unescape(b) for a, b in _ROLE.findall(value)}
    out = {}
    for tag in pairs:
        seen, name = {tag}, pairs[tag]
        while name in pairs and name not in seen:
            seen.add(name)
            name = pairs[name]
        out[tag] = name
    return out


def _elements(doc: pymupdf.Document, root: int) -> Iterator[tuple[int, int]]:
    """Structure elements below ``root``, each with the page it belongs to (0: none given)."""
    todo, seen = [(root, 0)], {root}
    while todo:
        if len(seen) > MOST_ELEMENTS:
            raise PdfError("too_large", "Die Struktur dieses PDFs ist zu gross für die Prüfung.")
        xref, page = todo.pop()
        page = _ref(doc.xref_get_key(xref, "Pg")) or page
        if xref != root:
            yield xref, page
        kind, value = doc.xref_get_key(xref, "K")
        for kid in reversed(_REF.findall(value) if kind in ("xref", "array") else []):
            kid = int(kid)
            if kid in seen or doc.xref_get_key(kid, "Type")[1] in ("/MCR", "/OBJR"):
                continue
            seen.add(kid)
            todo.append((kid, page))


def _contents(doc: pymupdf.Document, xref: int, page: int) -> list[tuple[int, int]]:
    """The marked content of one element, as (MCID, page xref)."""
    kind, value = doc.xref_get_key(xref, "K")
    if kind == "int":
        return [(int(value), page)]
    out = []
    if kind == "array":
        # numbers, references to marked-content references, and such dictionaries written out
        parts = re.findall(r"<<.*?>>|\d+ 0 R|\d+", value[1:-1], re.S)
        for part in parts:
            if part.startswith("<<"):
                mcid = re.search(r"/MCID\s+(\d+)", part)
                on = re.search(r"/Pg\s+(\d+) 0 R", part)
                if mcid:
                    out.append((int(mcid[1]), int(on[1]) if on else page))
            elif part.endswith(" R"):
                kid = int(part.split()[0])
                if doc.xref_get_key(kid, "Type")[1] == "/MCR":
                    mcid = doc.xref_get_key(kid, "MCID")
                    on = _ref(doc.xref_get_key(kid, "Pg")) or page
                    if mcid[0] == "int":
                        out.append((int(mcid[1]), on))
            else:
                out.append((int(part), page))
    elif kind == "dict":
        mcid = re.search(r"/MCID\s+(\d+)", value)
        on = re.search(r"/Pg\s+(\d+) 0 R", value)
        if mcid:
            out.append((int(mcid[1]), int(on[1]) if on else page))
    return out


def _marked_areas(doc: pymupdf.Document, n: int, mcids: set[int]) -> dict[int, list[float]]:
    """Where the marked content ``mcids`` of page ``n`` is drawn, as shown on screen."""
    page = doc[n]
    try:
        data = page.read_contents()
    except RuntimeError, ValueError:
        return {}
    to_screen = page.transformation_matrix * page.rotation_matrix
    ctm, stack, marks = pymupdf.Matrix(1, 1), [], []  # marks: MCID or None per BDC/BMC
    found: dict[int, pymupdf.Rect] = {}
    numbers: list[float] = []

    def add(rect: pymupdf.Rect) -> None:
        open_ = next((m for m in reversed(marks) if m is not None), None)
        if open_ in mcids:
            box = (rect * ctm * to_screen).normalize()
            found[open_] = found[open_] | box if open_ in found else box

    try:
        for op in operations(data):
            numbers = [float(t.value) for t in op.operands if t.kind == "num"]
            match op.operator:
                case "q":
                    stack.append(ctm)
                case "Q":
                    ctm = stack.pop() if stack else ctm
                case "cm" if len(numbers) == 6:
                    ctm = pymupdf.Matrix(*numbers) * ctm
                case "BDC":
                    marks.append(_mcid(op))
                case "BMC":
                    marks.append(None)
                case "EMC":
                    if marks:
                        marks.pop()
                case "Do" | "EI" | "sh":
                    add(_drawn(doc, page, op) if op.operator == "Do" else pymupdf.Rect(0, 0, 1, 1))
                case "re" if len(numbers) == 4:
                    x, y, w, h = numbers
                    add(pymupdf.Rect(x, y, x + w, y + h))
                case "m" | "l" | "c" | "v" | "y" if len(numbers) >= 2:
                    xs, ys = numbers[0::2], numbers[1::2]
                    add(pymupdf.Rect(min(xs), min(ys), max(xs), max(ys)))
    except ContentStreamError, ValueError, IndexError:
        pass  # a broken stream: the places found so far
    shown = page.rect
    return {m: list(r & shown) for m, r in found.items() if not (r & shown).is_empty}


def _mcid(op) -> int | None:
    values = op.operands
    for a, b in itertools.pairwise(values):
        if a.kind == "name" and a.value == b"MCID" and b.kind == "num":
            return int(float(b.value))
    return None


def _drawn(doc: pymupdf.Document, page: pymupdf.Page, op) -> pymupdf.Rect:
    """What a ``Do`` covers before the current matrix: a picture the unit square."""
    unit = pymupdf.Rect(0, 0, 1, 1)
    if not op.operands or op.operands[0].kind != "name":
        return unit
    name = op.operands[0].value.decode("latin-1")
    xref = _ref(doc.xref_get_key(page.xref, f"Resources/XObject/{name}"))
    if not xref or doc.xref_get_key(xref, "Subtype")[1] != "/Form":
        return unit
    box = [float(v) for v in re.findall(r"-?[\d.]+", doc.xref_get_key(xref, "BBox")[1])]
    if len(box) != 4:
        return unit
    matrix = [float(v) for v in re.findall(r"-?[\d.]+", doc.xref_get_key(xref, "Matrix")[1])]
    rect = pymupdf.Rect(box)
    return rect * pymupdf.Matrix(*matrix) if len(matrix) == 6 else rect


def _wants_tabs(doc: pymupdf.Document, n: int) -> bool:
    """A page with links or fields whose tab order does not follow the structure."""
    xref = doc.page_xref(n)
    if doc.xref_get_key(xref, "Annots")[0] == "null":
        return False
    return doc.xref_get_key(xref, "Tabs") != ("name", "/S")


# ------------------------------------------------------------ suggestions
def _suggested_title(doc: pymupdf.Document) -> str:
    """The largest line on the first page: mostly the heading."""
    if not doc.page_count:
        return ""
    best, size = "", 0.0
    for block in doc[0].get_text("dict", sort=True)["blocks"]:
        for line in block.get("lines", ()):
            spans = [s for s in line["spans"] if s["text"].strip()]
            text = " ".join("".join(s["text"] for s in line["spans"]).split())
            if spans and 3 <= len(text) <= 150:
                biggest = max(s["size"] for s in spans)
                if biggest > size + 0.5:
                    best, size = text, biggest
    return best


def _suggested_language(doc: pymupdf.Document) -> str:
    """The language most of the first pages are written in, or nothing if unsure."""
    counts = dict.fromkeys(_WORDS, 0)
    for n in range(min(doc.page_count, 5)):
        for word in re.findall(r"\w+", doc[n].get_text().lower()):
            for language, words in _WORDS.items():
                counts[language] += word in words
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    (first, a), (_, b) = ranked[0], ranked[1]
    if a < 10 or a < 1.5 * b:
        return ""
    return {"de": "de-CH", "fr": "fr-CH", "it": "it-CH", "en": "en-GB"}[first]


def _garbled(text: str) -> bool:
    """Text that comes out as replacement characters is read aloud as nonsense."""
    letters = [c for c in text if not c.isspace()]
    if len(letters) < 20:
        return False
    bad = sum(c == "�" or ("" <= c <= "") for c in letters)
    return bad > 0.1 * len(letters)


# ------------------------------------------------------------ small helpers
def _ref(item: tuple[str, str]) -> int:
    kind, value = item
    return int(value.split()[0]) if kind == "xref" else 0


def _name(item: tuple[str, str]) -> str:
    kind, value = item
    return _unescape(value[1:]) if kind == "name" else ""


def _unescape(name: str) -> str:
    return re.sub(r"#([0-9A-Fa-f]{2})", lambda m: chr(int(m[1], 16)), name)


def _string(item: tuple[str, str]) -> str:
    kind, value = item
    if kind != "string":
        return ""
    return value
