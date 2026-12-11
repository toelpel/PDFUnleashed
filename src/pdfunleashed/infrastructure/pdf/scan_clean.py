"""Tidying up scans (PRD O03): straightening, blank pages, a white background.

Straightening only turns the drawing of the page, so pictures keep all their pixels and
recognised text stays in its place. Only a white background changes the pictures themselves.
"""

from __future__ import annotations

import math
from collections import Counter

import pymupdf

from pdfunleashed.domain.geometry import Matrix

from .objects import PageContent, _new_stream
from .page_layout import _move_annotation, _shown

LOOK_PIXELS = 900  # longest side of the picture that is examined
MAX_ANGLE, LEAST_ANGLE = 8.0, 0.25
WIDE_ANGLE = 25.0  # for a page somebody looks at
MAX_POINTS = 5000
COVERING = 0.6  # of the page; then it is a scan


def _scans(page: pymupdf.Page) -> list[dict]:
    area = abs(page.rect)
    return [
        i for i in page.get_image_info(xrefs=True)
        if i["xref"] and abs(pymupdf.Rect(i["bbox"]) * page.rotation_matrix & page.rect)
        > COVERING * area
    ]  # fmt: skip


def examine(doc: pymupdf.Document, pno: int) -> dict:
    """What could be tidied up on a page."""
    page = doc[pno]
    scans = _scans(page)
    if not scans:
        empty = not page.get_text().strip() and not page.get_images() and not page.get_cdrawings()
        busy = page.first_annot or page.first_widget
        return {"scan": False, "blank": bool(empty and not busy), "angle": 0.0, "grey": False}
    scale = min(2.0, LOOK_PIXELS / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY,
                          alpha=False, annots=False)  # fmt: skip
    rows = [pix.samples[y * pix.stride : y * pix.stride + pix.width] for y in range(pix.height)]
    paper = _paper(b"".join(rows))
    blank = _is_blank(rows, paper) and not page.first_annot and not page.first_widget
    grey = any(_levels(doc, i["xref"]) for i in scans)
    angle = 0.0 if blank or page.first_widget else _skew(rows, paper) or 0.0
    return {"scan": True, "blank": blank, "angle": angle, "grey": grey and not blank}


def _paper(samples: bytes) -> int:
    """The most frequent light tone."""
    counts = Counter(samples)
    return max(range(110, 256), key=lambda v: counts.get(v, 0))


def _is_blank(rows: list[bytes], paper: int) -> bool:
    h, w = len(rows), len(rows[0])
    top, left = h // 20, w // 20  # shadows and holes are at the edges
    dark = sum(1 for row in rows[top : h - top] for v in row[left : w - left] if v < paper - 45)
    return dark < 0.0002 * (h - 2 * top) * (w - 2 * left)


def tilt(doc: pymupdf.Document, pno: int) -> float | None:
    """Degrees by which the lines of a page go down to the right as it is seen; None if unclear."""
    page = doc[pno]
    turn, ways = page.rotation_matrix, Counter()
    for span in page.get_texttrace():
        if span["type"] != 3:  # seen
            x, y = span["dir"]
            angle = math.degrees(math.atan2(x * turn.b + y * turn.d, x * turn.a + y * turn.c))
            ways[round((angle + 45) % 90 - 45, 1)] += len(span["chars"])
    if sum(ways.values()) >= 20:
        angle, count = ways.most_common(1)[0]
        near = sum(n for a, n in ways.items() if abs(a - angle) <= 0.15)
        return angle if count and near > 0.5 * sum(ways.values()) else None
    scale = min(2.0, LOOK_PIXELS / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY,
                          alpha=False, annots=False)  # fmt: skip
    rows = [pix.samples[y * pix.stride : y * pix.stride + pix.width] for y in range(pix.height)]
    return _skew(rows, _paper(pix.samples), WIDE_ANGLE)


def _skew(rows: list[bytes], paper: int, most: float = MAX_ANGLE) -> float | None:
    """Degrees by which lines of text go down to the right; None if that is not clear."""
    h, w = len(rows), len(rows[0])
    top, left, limit = h // 25, w // 25, int(paper * 0.65)
    dark = bytes(1 if v < limit else 0 for v in range(256))
    points = []
    for y in range(top, h - top - 1):  # lower edges of letters: they line up best
        here, below = rows[y].translate(dark), rows[y + 1].translate(dark)
        points += [(x, y) for x in range(left, w - left) if here[x] and not below[x]]
    if len(points) < 150:
        return None
    points = points[:: max(1, len(points) // MAX_POINTS)]

    def merit(angle: float) -> float:
        slope = math.tan(math.radians(angle))
        bins = Counter(round(y - x * slope) for x, y in points)
        return sum(n * n for n in bins.values())

    coarse = {a / 2: merit(a / 2) for a in range(int(-2 * most), int(2 * most) + 1)}
    best = max(coarse, key=coarse.get)
    fine = {best + k / 20: merit(best + k / 20) for k in range(-10, 11)}
    angle = max(fine, key=fine.get)
    usual = sorted(coarse.values())[len(coarse) // 2]
    if fine[angle] < 1.6 * usual or abs(angle) >= most:
        return None
    if fine[angle] < 1.05 * coarse[0.0]:
        return 0.0
    return round(angle, 2) if abs(angle) >= LEAST_ANGLE else 0.0


# ------------------------------------------------------------------ changing
def clean(doc: pymupdf.Document, pno: int, angle: float = 0.0, white: bool = False) -> None:
    if white:
        for image in _scans(doc[pno]):
            whiten(doc, pno, image["xref"])
    if angle:
        straighten(doc, pno, angle)


def straighten(doc: pymupdf.Document, pno: int, angle: float) -> None:
    """Turn what is on the page back by ``angle`` (degrees, clockwise as it is seen)."""
    page = doc[pno]
    x0, y0, x1, y1 = _shown(page)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    m = Matrix(c, s, -s, c, cx - c * cx + s * cy, cy - s * cx - c * cy)
    content = PageContent.load(doc, pno)
    content._wrap()
    # What lies outside the page must not turn up in the corners.
    clip = f"{x0:.3f} {y0:.3f} {x1 - x0:.3f} {y1 - y0:.3f} re W n\n"
    values = " ".join(f"{v:.6f}" for v in (m.a, m.b, m.c, m.d, m.e, m.f))
    head = _new_stream(doc, f"q\n{values} cm\n{clip}".encode())
    content.base = [head, *content.base, _new_stream(doc, b"\nQ\n")]
    old, content.objects = content.objects, []
    for obj in old:
        moved = Matrix(*obj["m"]).then(m)
        content.put({**obj, "m": [moved.a, moved.b, moved.c, moved.d, moved.e, moved.f]})
    content.store()
    for annot in page.annot_xrefs():
        _move_annotation(doc, annot[0], m)


def _channels(doc: pymupdf.Document, xref: int) -> pymupdf.Pixmap | None:
    data = doc.extract_image(xref)
    if not data or data["bpc"] != 8 or data["smask"] or data["colorspace"] not in (1, 3):
        return None  # black and white already, transparent, or for printing presses
    pix = pymupdf.Pixmap(doc, xref)
    return pix if not pix.alpha and pix.n in (1, 3) and len(pix.samples) < 400_000_000 else None


def _levels(doc: pymupdf.Document, xref: int) -> list[tuple[int, int]] | None:
    """Per colour the darkest and the paper's tone; None if the paper is white already."""
    pix = _channels(doc, xref)
    if pix is None:
        return None
    out = []
    step = max(1, len(pix.samples) // pix.n // 400_000)
    for c in range(pix.n):
        tones = pix.samples[c :: pix.n * step]
        paper, ordered = _paper(tones), sorted(tones)
        dark = ordered[len(ordered) // 100]
        out.append((min(dark, 90), paper))
    if min(p for _, p in out) >= 250:
        return None
    return out


def whiten(doc: pymupdf.Document, pno: int, xref: int) -> None:
    levels = _levels(doc, xref)
    if not levels:
        return
    pix = _channels(doc, xref)
    data = bytearray(pix.samples)
    for c, (dark, paper) in enumerate(levels):
        light = max(dark + 40, paper * 0.93)  # the paper itself is never quite even
        table = bytes(
            max(0, min(255, round((v - dark) * 255 / (light - dark)))) for v in range(256)
        )
        data[c :: pix.n] = data[c :: pix.n].translate(table)
    bright = pymupdf.Pixmap(pix.colorspace, pix.width, pix.height, bytes(data), False)
    page = doc[pno]
    before = doc.xref_get_key(page.xref, "Contents")[1]
    known = {i[7] for i in page.get_images(full=True)}
    new = page.insert_image(pymupdf.Rect(0, 0, 1, 1), stream=bright.tobytes("jpeg", jpg_quality=85))
    doc.xref_set_key(page.xref, "Contents", before)
    doc.xref_copy(new, xref)  # every place that shows the picture
    name = next(i[7] for i in doc[pno].get_images(full=True) if i[7] not in known)
    kind, resources = doc.xref_get_key(page.xref, "Resources")
    owner = int(resources.split()[0]) if kind == "xref" else page.xref
    doc.xref_set_key(owner, ("" if kind == "xref" else "Resources/") + f"XObject/{name}", "null")
