"""Find and replace (PRD E08): each hit in the least invasive way that works, or not at all."""

from __future__ import annotations

import re
from collections.abc import Callable

import pymupdf

from pdfunleashed.domain.geometry import Matrix

from . import fonts, page_edit, scan_edit, text_flow
from .errors import PdfError
from .font_codec import FontUnsupported
from .objects import LINE_HEIGHT, PageContent, wrap_text
from .resources import PageState
from .text_edit import EditRefused, edit_text

# How a hit was replaced
SAME, FLOW, FONT, OBJECT, SCAN = "same", "flow", "font", "object", "scan"


def replace_on_page(
    doc: pymupdf.Document, pno: int, hits: list[dict], replacement: str, substitute: bool = False,
    progress: Callable[[int], None] | None = None,
) -> list[dict]:  # fmt: skip
    """``hits`` are ``{"x", "y", "text"}`` in reading order. One answer for each, in that order."""
    out: list[dict] = []
    # From the last to the first, so that a change never moves hits that are still to come.
    left = list(reversed(hits))
    while left:
        state = PageState(doc, pno)
        many = _replace_many(doc, pno, left, replacement, substitute, state)
        for hit in left[: many or 1]:
            if many:
                out.append({"how": FLOW})
                continue
            try:
                out.append({"how": _replace(doc, pno, hit, replacement, substitute)})
            except FontUnsupported as exc:
                state.restore()
                out.append({"problem": str(exc), "code": "font"})
            except (EditRefused, PdfError) as exc:
                state.restore()
                out.append({"problem": str(exc), "code": "refused"})
        del left[: many or 1]
        if progress:
            progress(len(out))
    return out[::-1]


def _replace_many(doc, pno, hits, replacement, substitute, state: PageState) -> int:
    """Several hits in one paragraph are one change, which is faster and breaks lines once."""
    if len(hits) < 2 or PageContent.load(doc, pno).objects:
        return 0
    spots = [(h["x"], h["y"], h["text"]) for h in hits if h["text"] != replacement]
    if len(spots) < len(hits):
        return 0
    try:
        return text_flow.replace_in_block(doc, pno, spots, replacement, substitute=substitute)[1]
    except EditRefused, FontUnsupported, PdfError:
        state.restore()
        return 0


def _replace(doc, pno, hit: dict, replacement: str, substitute: bool) -> str:
    x, y, text = hit["x"], hit["y"], hit["text"]
    if hit["text"] == replacement:
        raise EditRefused("Der Text ist unverändert.")
    content = PageContent.load(doc, pno)
    for obj in reversed(content.objects):
        if obj["type"] == "text" and _inside(content.to_page(obj), obj["box"], x, y):
            if obj.get("role"):
                raise EditRefused(
                    "Kopf-/Fusszeilen und Wasserzeichen werden im Reiter «Seiten» geändert."
                )
            _replace_in_object(doc, pno, content, obj, hit, replacement)
            return OBJECT
        if obj["type"] == "ocr":
            for number, words in scan_edit.lines(obj["words"]).items():
                box = scan_edit._bounds(scan_edit.quad(words))
                if _inside(content.to_page(obj), box, x, y):
                    line = " ".join(w["t"] for w in words)
                    spots = [w["q"][0][0] for w in words for _ in (*w["t"], " ")]
                    px = content.to_page(obj).inverted().apply(x, y)[0]
                    at = _nearest(line, text, lambda i, s=spots, px=px: abs(s[i] - px))
                    new = line[:at] + replacement + line[at + len(text) :]
                    scan_edit.edit_line(doc, pno, number, new)
                    return SCAN
    one_line = not any(c.isspace() and c != " " for c in text)

    def in_line() -> str:
        edit_text(doc, pno, text, replacement, near=(x, y))
        return SAME

    def in_block() -> str:
        made, _ = text_flow.replace_in_block(
            doc, pno, [(x, y, text)], replacement, substitute=substitute
        )
        return FONT if made["how"] == "font" else FLOW

    # Longer text may run past the margin, which only the block knows.
    ways = [in_block, in_line] if len(replacement) > len(text) else [in_line, in_block]
    reasons: list[Exception] = []
    state = PageState(doc, pno)
    for way in ways:
        if way is in_line and not one_line:
            continue
        try:
            return way()
        except (EditRefused, FontUnsupported) as exc:
            reasons.append(exc)
            state.restore()
    # Why the block could not be changed says more, unless there never was one.
    reasons.sort(
        key=lambda r: (isinstance(r, text_flow.NoBlock), not isinstance(r, FontUnsupported))
    )
    raise reasons[0]


def _inside(m: Matrix, box, x: float, y: float) -> bool:
    px, py = m.inverted().apply(x, y)
    return box[0] - 1 <= px <= box[2] + 1 and box[1] <= py <= box[3]


def _nearest(line: str, text: str, distance) -> int:
    found = [m.start() for m in re.finditer(re.escape(text), line)]
    if not found:
        raise EditRefused("Der Text wurde an dieser Stelle nicht gefunden.")
    return min(found, key=distance)


def _replace_in_object(doc, pno, content, obj, hit, replacement) -> None:
    text = hit["text"]
    code = fonts.font_code(obj["family"], obj["bold"], obj["italic"])
    x0, y0, x1, _ = obj["box"]
    px, py = content.to_page(obj).inverted().apply(hit["x"], hit["y"])
    row = int((py - y0) / (obj["size"] * obj.get("leading", LINE_HEIGHT)))
    font = fonts.font(code)
    best, spot, at = None, 1e9, 0
    for n, line in enumerate(wrap_text(obj["text"], code, obj["size"], x1 - x0)):
        start = obj["text"].find(line, at)  # wrapping only ever drops spaces and line breaks
        for m in re.finditer(re.escape(text), line):
            far = abs(x0 + font.text_length(line[: m.start()], obj["size"]) - px)
            far += 1000 * abs(n - row)
            if far < spot:
                best, spot = start + m.start(), far
        at = max(at, start + len(line))
    if best is None:
        raise EditRefused("Der Text wurde an dieser Stelle nicht gefunden.")
    new = obj["text"][:best] + replacement + obj["text"][best + len(text) :]
    args = {"id": obj["id"], "values": {"text": new}} if new.strip() else {"ids": [obj["id"]]}
    page_edit.apply(doc, pno, "update" if new.strip() else "remove", args)
