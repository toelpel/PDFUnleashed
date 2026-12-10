"""Pictures that are already in the PDF, occurrence by occurrence.

Only the one ``Do`` operator the user pointed at is changed; other places that show the same
image data stay as they are.
"""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf

from pdfstudio.domain.geometry import Matrix

from .content_stream import ContentStreamError, operations, splice
from .errors import PdfError
from .objects import PageContent

_UPRIGHT = 0.01  # tolerance for "not skewed", relative to the size


@dataclass(slots=True)
class Occurrence:
    name: str
    start: int
    end: int
    ctm: Matrix  # image unit square -> PDF user space


def find_images(content: PageContent) -> list[Occurrence]:
    """Pictures drawn directly by the page (not those inside form objects)."""
    doc = content.doc
    names = {
        img[7] for img in doc[content.pno].get_images(full=True) if not img[9]
    }  # img[9]: the form object that shows it
    try:
        ops = list(operations(content.base_stream()))
    except ContentStreamError:
        return []
    ctm, stack, out = Matrix(), [], []
    for op in ops:
        match op.operator:
            case "q":
                stack.append(ctm)
            case "Q":
                ctm = stack.pop() if stack else ctm
            case "cm" if len(op.operands) == 6:
                ctm = Matrix(*(float(t.value) for t in op.operands)).then(ctm)
            case "Do" if op.operands:
                name = op.operands[-1].value.decode("latin-1")
                if name in names:
                    out.append(Occurrence(name, op.start, op.end, ctm))
    return out


def _at(content: PageContent, index: int) -> Occurrence:
    found = find_images(content)
    if not 0 <= index < len(found):
        raise PdfError("no_object", "Dieses Bild gibt es nicht mehr.")
    return found[index]


def _rewrite(content: PageContent, hit: Occurrence, new: bytes) -> None:
    content.set_base(splice(content.base_stream(), [(hit.start, hit.end, new)]))


def remove_image(content: PageContent, index: int) -> None:
    hit = _at(content, index)
    _rewrite(content, hit, b"")
    content.forget_image(hit.name)


def replace_image(content: PageContent, index: int, name: str, width: int, height: int) -> None:
    """Show another image in the same place, as large as fits without distortion."""
    hit = _at(content, index)
    m = hit.ctm
    slot = ((m.a**2 + m.b**2) ** 0.5) / max(1e-6, (m.c**2 + m.d**2) ** 0.5)
    own = width / height
    sx, sy = (own / slot, 1.0) if own < slot else (1.0, slot / own)
    fit = f"q {sx:.6f} 0 0 {sy:.6f} {(1 - sx) / 2:.6f} {(1 - sy) / 2:.6f} cm /{name} Do Q"
    _rewrite(content, hit, fit.encode())
    content.forget_image(hit.name)


def describe_image(content: PageContent, index: int) -> dict:
    """The object that would show the same picture in the same place."""
    hit = _at(content, index)
    page = content.doc[content.pno]
    to_frame = Matrix(*page.transformation_matrix).then(Matrix(*page.rotation_matrix))
    m = hit.ctm.then(to_frame)
    size = abs(m.a) + abs(m.b) + abs(m.c) + abs(m.d)
    straight = max(abs(m.b), abs(m.c)) < _UPRIGHT * size
    turned = max(abs(m.a), abs(m.d)) < _UPRIGHT * size
    x0, y0, x1, y1 = m.apply_rect((0, 0, 1, 1))
    if not (straight or turned) or x1 - x0 < 0.5 or y1 - y0 < 0.5:
        raise PdfError("unsupported", "Schräg gestellte Bilder lassen sich nicht bewegen.")
    unit = m.then(Matrix(1 / (x1 - x0), 0, 0, 1 / (y1 - y0), -x0 / (x1 - x0), -y0 / (y1 - y0)))
    return {
        "type": "image", "image": hit.name, "box": [x0, y0, x1, y1],
        "unit": [unit.a, unit.b, unit.c, unit.d, unit.e, unit.f],
    }  # fmt: skip


def adopt_image(content: PageContent, index: int) -> dict:
    """Turn a picture of the page into a movable object. The caller verifies the appearance."""
    obj = describe_image(content, index)
    _rewrite(content, _at(content, index), b"")
    return content.put(obj)


def add_image_resource(doc: pymupdf.Document, pno: int, data: bytes) -> str:
    """Embed image data as it is (no recompression); returns its resource name on the page."""
    page = doc[pno]
    before = doc.xref_get_key(page.xref, "Contents")[1]
    xref = page.insert_image(pymupdf.Rect(0, 0, 1, 1), stream=data)
    doc.xref_set_key(page.xref, "Contents", before)  # it is drawn by our own stream instead
    return next(img[7] for img in doc[pno].get_images(full=True) if img[0] == xref)
