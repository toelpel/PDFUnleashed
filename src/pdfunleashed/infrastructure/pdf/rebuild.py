"""A new PDF with the content of another one in flowing text (PRD O05).

It is read from text, ruled tables and pictures and set anew. That is an approximation, and
the report says what was left out and whether letters got lost on the way.
"""

from __future__ import annotations

import contextlib
import io
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from itertools import groupby
from pathlib import Path

import pymupdf

from pdfunleashed.domain import reflow
from pdfunleashed.domain.ocr import reading_order
from pdfunleashed.domain.reflow import Box, Line, Piece, Run

from .errors import PdfError
from .fonts import describe, similar
from .redaction import has_marks

pymupdf.no_recommend_layout()

SCALES = {"same": 1.0, "larger": 1.3, "large": 1.7}
A4 = (595.28, 841.89)
MARGIN = 57.0
_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP
DRAWING_DPI = 200
FIGURE_WORDS = 15  # more: the drawing is the background of text, not a figure
MAX_PAGES = 2000

_CSS = """
body { font-family: $family; font-size: $size; line-height: 1.35; }
p { margin: 0 0 0.6em 0; } .item { margin: 0 0 0.3em 1.2em; }
h1, h2, h3 { margin: 1em 0 0.4em 0; line-height: 1.2; font-weight: normal; }
table { border-collapse: collapse; width: 100%; margin: 0.8em 0 0.9em 0; }
td { padding: 2pt 5pt 2pt 5pt; text-align: left; vertical-align: top; }
table.ruled td { border: 0.6pt solid #888888; }
.code { font-family: monospace; }
"""


@dataclass
class Source:
    pages: list[list[Line | Box]] = field(default_factory=list)
    heights: list[float] = field(default_factory=list)
    archive: pymupdf.Archive = field(default_factory=pymupdf.Archive)
    serif: int = 0
    sans: int = 0
    drawings: int = 0  # left out
    figures: list[str] = field(default_factory=list)  # letters that are now part of a picture
    scans: int = 0
    letters: Counter[str] = field(default_factory=Counter)


def make(doc: pymupdf.Document, out: Path, options: dict, progress: Callable | None = None) -> dict:
    """``doc`` is changed by this. Options: scale, size ("same" or "a4"), furniture, pages."""
    scale = SCALES.get(options.get("scale", "same"))
    if scale is None:
        raise PdfError("unknown_op", "Unbekannte Anfrage.")
    first = doc[0].rect
    source, dropped, parts = read(doc, options, progress)
    width, height = A4 if options.get("size") == "a4" else (first.width, first.height)
    _write(doc, source, parts, out, (width, height), scale)
    wanted = source.letters.copy()
    for text in [*(x.text for x in dropped), *source.figures]:
        wanted -= _letters(text)
    with pymupdf.open(out) as new:
        got = Counter[str]()
        for page in new:
            got += _letters(page.get_text(flags=_FLAGS))
        return {
            "pages": [{"w": p.rect.width, "h": p.rect.height, "rotation": 0} for p in new],
            "was": doc.page_count,
            "lost": (wanted - got).total(),
            "repeated": len({" ".join(x.text.split()) for x in dropped}),
            "drawings": source.drawings,
            "scans": source.scans,
        }


def read(
    doc: pymupdf.Document, options: dict, progress: Callable | None = None
) -> tuple[Source, list[Line], list[Piece]]:
    """What a document holds, what is left out of it, and it as flowing text."""
    if has_marks(doc):
        raise PdfError(
            "marks",
            "Einige Stellen sind zum Schwärzen markiert. Schwärzen Sie zuerst oder entfernen "
            "Sie die Markierungen.",
        )
    source = Source()
    for page in doc:
        if progress:
            progress(round(80 * page.number / doc.page_count))
        _read(source, page)
    if not source.letters:
        raise PdfError(
            "no_text", "Dieses Dokument enthält keinen Text. Wählen Sie zuerst «Text erkennen»."
        )
    dropped = []
    if not options.get("furniture"):
        dropped = _drop_repeated(source)
    parts = reflow.pieces(source.pages, bool(options.get("pages")))
    return source, dropped, parts


def _letters(text: str) -> Counter[str]:
    """What must be the same afterwards; hyphens at the ends of lines may go."""
    plain = unicodedata.normalize("NFKC", text)
    return Counter(c for c in plain if not c.isspace() and c not in "-­‐‑" and c.isprintable())


# ------------------------------------------------------------------ reading
def _read(source: Source, page: pymupdf.Page) -> None:
    _upright(page)
    area = page.rect
    lines = _lines(source, page)
    boxes = _tables(page, area) if lines else []
    kept = [box.rect for box in boxes]
    for rect in _figures(source, page, kept, lines):
        name = _snapshot(source, page, rect)
        boxes.append(Box(tuple(rect), picture=name, page=page.number))
        source.figures += [x.text for x in lines if _inside(x.rect, rect)]
    for rect, name in _pictures(source, page, [b.rect for b in boxes], bool(lines)):
        boxes.append(Box(tuple(rect), picture=name, page=page.number))
    if not lines and boxes:
        source.scans += 1
    covering = [b.rect for b in boxes if b.rows is not None or b.picture.startswith("figure")]
    items: list[Line | Box] = [
        x for x in lines if not any(_inside(x.rect, r) for r in covering)
    ] + boxes  # fmt: skip
    order = reading_order([x.rect for x in items])
    source.pages.append([items[i] for i in order])
    source.heights.append(area.height)


def _upright(page: pymupdf.Page) -> None:
    """Turn the page so that most of its text can be read."""
    if page.rotation:
        page.remove_rotation()
    ways: Counter[tuple[int, int]] = Counter()
    for block in page.get_text("dict", flags=_FLAGS)["blocks"]:
        for line in block.get("lines", ()):
            ways[tuple(round(v) for v in line["dir"])] += sum(len(s["text"]) for s in line["spans"])
    if ways and (turn := {(0, -1): 90, (-1, 0): 180, (0, 1): 270}.get(ways.most_common(1)[0][0])):
        page.set_rotation(turn)
        page.remove_rotation()


def _inside(rect, area) -> bool:
    x, y = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    return area[0] <= x <= area[2] and area[1] <= y <= area[3]


def _lines(source: Source, page: pymupdf.Page) -> list[Line]:
    links = [(x["from"], x["uri"]) for x in page.get_links() if x.get("uri", "").startswith(
        ("http://", "https://", "mailto:"))]  # fmt: skip
    out = []
    for block in page.get_text("dict", flags=_FLAGS)["blocks"]:
        for line in block.get("lines", ()):
            runs = []
            for s in line["spans"]:
                if not s["text"]:
                    continue
                family, bold, italic = describe(similar(s["font"], s["flags"]))
                if family == "serif":
                    source.serif += len(s["text"])
                elif family == "sans":
                    source.sans += len(s["text"])
                link = next((uri for r, uri in links if _inside(s["bbox"], r)), "")
                raised = bool(s["flags"] & pymupdf.TEXT_FONT_SUPERSCRIPT)
                runs.append(Run(
                    _clean(s["text"]), round(s["size"], 1), bold, italic, family == "mono",
                    raised, _colour(s), link,
                ))  # fmt: skip
            if runs and "".join(r.text for r in runs).strip():
                # A small raised figure does not make the line another size.
                big = max(r.size for r in runs)
                runs = [r._replace(size=big) if r.raised else r for r in runs]
                out.append(Line(tuple(line["bbox"]), runs, page.number))
                source.letters += _letters(out[-1].text)
    return out


def _clean(text: str) -> str:
    return "".join(c if c.isprintable() or c.isspace() else "" for c in text)


def _colour(span: dict) -> str:
    """Colour of the letters if it can be read on white."""
    if span.get("alpha", 255) == 0:  # recognised text under a picture
        return ""
    rgb = span["color"]
    r, g, b = rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255
    if max(r, g, b) < 60 or 0.3 * r + 0.59 * g + 0.11 * b > 150:
        return ""
    return f"#{rgb:06x}"


def _tables(page: pymupdf.Page, area: pymupdf.Rect) -> list[Box]:
    out = []
    with contextlib.suppress(RuntimeError, ValueError, IndexError, TypeError):
        if not page.get_cdrawings():
            return []
        for t in page.find_tables(strategy="lines_strict").tables:
            rows = [[" ".join((c or "").split()) for c in row] for row in t.extract()]
            filled = sum(bool(c) for row in rows for c in row)
            if len(rows) < 2 or len(rows[0]) < 2 or filled < 0.4 * len(rows) * len(rows[0]):
                continue
            if abs(pymupdf.Rect(t.bbox)) > 0.95 * abs(area):
                continue
            # What the cells do not hold would be lost.
            inside = page.get_text(clip=t.bbox, flags=_FLAGS)
            lost = _letters(inside) - _letters("".join(c for row in rows for c in row))
            if lost.total():
                continue
            out.append(Box(tuple(t.bbox), rows, page=page.number, head=_bold_top(page, t)))
    return out


def _bold_top(page: pymupdf.Page, table) -> bool:
    x0, y0, x1, _ = table.bbox
    bottom = max((c[3] for c in table.rows[0].cells if c), default=y0)
    blocks = page.get_text("dict", clip=(x0, y0, x1, bottom), flags=_FLAGS)["blocks"]
    spans = [s for b in blocks for x in b.get("lines", ()) for s in x["spans"] if s["text"].strip()]
    return bool(spans) and all(s["flags"] & pymupdf.TEXT_FONT_BOLD for s in spans)


def _figures(source: Source, page: pymupdf.Page, taken, lines) -> list[pymupdf.Rect]:
    """Drawings that show something; lines and backgrounds are left out."""
    drawings = [d for d in page.get_drawings() if d["rect"]]
    if not drawings:
        return []
    out = []
    for rect in page.cluster_drawings(drawings=drawings):
        rect = pymupdf.Rect(rect) & page.rect
        if rect.is_empty or any(_inside(rect, t) or rect.intersects(t) for t in taken):
            continue
        inside = [d for d in drawings if _inside(d["rect"], rect)]
        words = sum(len(x.text.split()) for x in lines if _inside(x.rect, rect))
        shapes = any(i[0] != "re" for d in inside for i in d["items"]) or len(inside) > 5
        if (
            min(rect.width, rect.height) >= 40 and shapes and len(inside) >= 3
            and words <= FIGURE_WORDS and abs(rect) < 0.6 * abs(page.rect)
        ):  # fmt: skip
            out.append(rect)
        else:
            source.drawings += 1
    return out


def _snapshot(source: Source, page: pymupdf.Page, rect, kind: str = "figure") -> str:
    name = f"{kind}-{page.number}-{len(source.archive.entry_list)}.png"
    pix = page.get_pixmap(clip=rect, dpi=DRAWING_DPI, annots=False)
    source.archive.add(pix.tobytes("png"), name)
    return name


def _pictures(source: Source, page: pymupdf.Page, taken, text: bool):
    for info in page.get_image_info(xrefs=True):
        rect = pymupdf.Rect(info["bbox"]) & page.rect
        if rect.is_empty or min(rect.width, rect.height) < 12:
            continue
        if any(_inside(rect, t) for t in taken):
            continue
        if text and abs(rect) > 0.7 * abs(page.rect):
            continue  # the picture of a page whose text was recognised, or a background
        yield rect, _picture(source, page, info, rect)


def _picture(source: Source, page: pymupdf.Page, info: dict, rect: pymupdf.Rect) -> str:
    """The picture as it is stored, else as it is seen."""
    a, b, c, d, *_ = info["transform"]
    plain = abs(b) < 0.01 and abs(c) < 0.01 and a > 0 and d > 0
    if plain and info["xref"]:
        with contextlib.suppress(RuntimeError, ValueError):
            data = page.parent.extract_image(info["xref"])
            if (
                data["ext"] in ("jpeg", "png")
                and not data["smask"]
                and data["colorspace"] in (1, 3)
            ):
                name = f"picture-{info['xref']}.{data['ext']}"
                if name not in _names(source):
                    source.archive.add(data["image"], name)
                return name
    return _snapshot(source, page, rect, "picture")


def _names(source: Source) -> set[str]:
    return {n for e in source.archive.entry_list for n in e["entries"]}


def _drop_repeated(source: Source) -> list[Line]:
    lines = [[x for x in p if isinstance(x, Line)] for p in source.pages]
    gone = reflow.repeated(lines, source.heights)
    ids = {id(x) for x in gone}
    seen: Counter[tuple] = Counter(
        (x.picture, *(round(v / 6) for v in x.rect))
        for p in source.pages for x in p if isinstance(x, Box) and x.picture
    )  # fmt: skip
    shown: set[tuple] = set()
    for page in source.pages:
        kept = []
        for x in page:
            if isinstance(x, Box) and x.picture:  # a logo stays on its first page
                key = (x.picture, *(round(v / 6) for v in x.rect))
                if seen[key] >= 3 and key in shown:
                    continue
                shown.add(key)
            if id(x) not in ids:
                kept.append(x)
        page[:] = kept
    return gone


def headings(doc: pymupdf.Document) -> list[dict]:
    """Entries for a table of contents, from how the text looks."""
    source, pages = Source(), []
    for page in doc:
        lines = [] if page.rotation else _lines(source, page)
        pages.append([lines[i] for i in reading_order([x.rect for x in lines])])
    return reflow.headings(pages, [page.rect.height for page in doc])


# ------------------------------------------------------------------ writing
def _write(doc, source: Source, parts: list[Piece], out: Path, size, scale: float) -> None:
    w, h = size
    frame = pymupdf.Rect(MARGIN, MARGIN, w - MARGIN, h - MARGIN)
    if frame.is_empty or min(frame.width, frame.height) < 100:
        edge = 0.08 * min(w, h)
        frame = pymupdf.Rect(edge, edge, w - edge, h - edge)
    body = reflow.body_size([x for p in source.pages for x in p if isinstance(x, Line)])
    css = _CSS.replace("$family", "serif" if source.serif > source.sans else "sans-serif")
    css = css.replace("$size", f"{body * scale:.1f}pt")
    toc: list[list] = []

    def rects(number: int, _filled):
        if number > MAX_PAGES:
            raise PdfError("too_large", "Das Dokument ist zu gross, um es neu aufzubauen.")
        return pymupdf.Rect(0, 0, w, h), frame, None

    def placed(position) -> None:
        if position.heading and position.open_close & 1 and position.text.strip():
            level = min(position.heading, toc[-1][0] + 1 if toc else 1)
            toc.append([level, " ".join(position.text.split()), position.page_num])

    html = _html(parts, body, scale, frame)
    story = pymupdf.Story(html=html, user_css=css, em=body * scale, archive=source.archive)
    with story.write_with_links(rects, placed) as new:
        if toc:
            new.set_toc(toc)
        old = doc.metadata or {}
        new.set_metadata({k: old.get(k) or "" for k in ("title", "author", "subject", "keywords")}
                         | {"producer": "PDF Unleashed"})  # fmt: skip
        kind, lang = doc.xref_get_key(doc.pdf_catalog(), "Lang")
        if kind == "string":
            new.set_language(lang)
        whole = [p.get_text() for p in new]
        buffer = io.BytesIO()
        new.save(buffer, garbage=3, deflate=True, deflate_fonts=True)
        with contextlib.suppress(RuntimeError, ValueError):
            new.subset_fonts()
        new.save(out, garbage=3, deflate=True, deflate_fonts=True, use_objstms=1)
    with pymupdf.open(out) as check:
        same = [p.get_text() for p in check] == whole
    if not same:  # rather larger than wrong
        out.write_bytes(buffer.getvalue())


def _html(parts: list[Piece], body: float, scale: float, frame: pymupdf.Rect) -> str:
    out, broken = [], False
    for p in parts:
        style = ' style="page-break-before:always"' if broken else ""
        if p.kind == "page":
            broken = True
            continue
        broken = False
        if p.kind == "heading":
            out.append(f"<h{p.level}{style}>{_runs(p.runs, body, scale)}</h{p.level}>")
        elif p.kind == "table":
            # A page break belongs to a paragraph; tables do not obey it.
            out += [f"<p{style}></p>"] if style else []
            out.append(_table(p))
        elif p.kind == "picture":
            width = min(p.width, frame.width)
            out.append(f'<p{style}><img src="{p.picture}" style="width:{width:.0f}pt;'
                       f'max-height:{0.9 * frame.height:.0f}pt"/></p>')  # fmt: skip
        else:
            css = ' class="item"' if p.kind == "item" else ""
            out.append(f"<p{css}{style}>{_runs(p.runs, body, scale)}</p>")
    return "<body>" + "\n".join(out) + "</body>"


def _runs(runs: list[Run], body: float, scale: float) -> str:
    out = []
    for look, group in groupby(runs, key=lambda r: r._replace(text="")):
        text = escape("".join(r.text for r in group))
        css = []
        if abs(look.size - body) > 0.12 * body:
            css.append(f"font-size:{look.size * scale:.1f}pt")
        if look.colour and not look.link:
            css.append(f"color:{look.colour}")
        if look.mono:
            text = f'<span class="code">{text}</span>'
        if css:
            text = f'<span style="{";".join(css)}">{text}</span>'
        for on, tag in ((look.bold, "b"), (look.italic, "i"), (look.raised, "sup")):
            if on and text.strip():
                text = f"<{tag}>{text}</{tag}>"
        if look.link:
            text = f'<a href="{escape(look.link)}">{text}</a>'
        out.append(text)
    return "".join(out)


_NUMBER = set("0123456789.,'’ -–+%CHFEURUSD€$()")


def number_columns(rows: list[list[str]]) -> set[int]:
    """Columns that are set to the right."""
    return {
        c for c in range(max(map(len, rows)))
        if (cells := [r[c] for r in rows[1:] if c < len(r) and r[c]])
        and all(set(t) <= _NUMBER and any(x.isdigit() for x in t) for t in cells)
    }  # fmt: skip


def _table(p: Piece) -> str:
    rows = p.rows or []
    right = number_columns(rows)
    out = []
    for n, row in enumerate(rows):
        cells = []
        for c, text in enumerate(row):
            inner = escape(text) or " "
            if p.head and n == 0 and text:
                inner = f"<b>{inner}</b>"
            align = ' style="text-align:right"' if c in right else ""
            cells.append(f"<td{align}>{inner}</td>")
        out.append("<tr>" + "".join(cells) + "</tr>")
    css = ' class="ruled"' if p.ruled else ""
    return f"<table{css}>{''.join(out)}</table>"
