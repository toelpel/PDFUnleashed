"""Recognised text as an invisible layer. The picture of the page is never touched."""

from __future__ import annotations

import pymupdf

from .errors import PdfError
from .objects import PageContent

MAX_WORDS = 20_000


def own_words(doc: pymupdf.Document, pno: int) -> list[dict]:
    for obj in PageContent.load(doc, pno).objects:
        if obj["type"] == "ocr":
            return obj["words"]
    return []


LEAST_PICTURE = 36  # points; what is smaller is an icon


def kind(doc: pymupdf.Document, pno: int) -> tuple[str, list[list[float]]]:
    """What recognition can do on a page, and where its real text is, as the page is seen."""
    return look(doc, pno)[:2]


def look(doc: pymupdf.Document, pno: int) -> tuple[str, list[list[float]], list[list[float]]]:
    """Like :func:`kind`, and for "mixed" the pictures that may show text.

    "scan": only pictures; "mixed": pictures next to real text; "text": nothing to recognise;
    "blank": nothing at all.
    """
    page = doc[pno]
    turn = page.rotation_matrix
    skip = set()
    if own_words(doc, pno):
        skip = {
            (round(c[2][0]), round(c[2][1]))
            for s in page.get_texttrace() if s["type"] == 3 for c in s["chars"]
        }  # fmt: skip
    native = []
    for block in page.get_text("rawdict", flags=pymupdf.TEXT_MEDIABOX_CLIP)["blocks"]:
        for line in block.get("lines", ()):
            for span in line["spans"]:
                chars = [
                    c for c in span["chars"]
                    if not c["c"].isspace()
                    and tuple(round(v) for v in c["origin"]) not in skip
                ]  # fmt: skip
                if chars:
                    box = pymupdf.Rect(chars[0]["bbox"])
                    for c in chars[1:]:
                        box |= pymupdf.Rect(c["bbox"])
                    native.append([round(v, 1) for v in (box * turn).normalize()])
    pictures = [
        (pymupdf.Rect(i["bbox"]) * turn).normalize() & pymupdf.Rect(0, 0, *page.rect.br)
        for i in page.get_image_info()
    ]
    if not native:
        drawn = any(abs(p) > 0 for p in pictures) or bool(page.get_cdrawings())
        return ("scan" if drawn else "blank"), [], []
    worth: list[pymupdf.Rect] = []
    for picture in sorted(pictures, key=abs, reverse=True):
        inside = sum(
            picture.contains(pymupdf.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)) for b in native
        )
        large = min(picture.width, picture.height) >= LEAST_PICTURE
        if large and inside < 3 and not any(w.contains(picture) for w in worth):
            worth.append(picture)
    boxes = [[round(v, 1) for v in w] for w in sorted(worth, key=lambda r: (r.y0, r.x0))]
    return ("mixed" if boxes else "text"), native, boxes


def put(doc: pymupdf.Document, pno: int, words: list[dict]) -> None:
    """Replace the recognised text of a page and prove that the page looks the same."""
    from .page_edit import _guarded

    if len(words) > MAX_WORDS:
        raise PdfError("too_large", "Auf dieser Seite ist zu viel Text.")
    content = PageContent.load(doc, pno)

    def change() -> list:
        for old in [o for o in content.objects if o["type"] == "ocr"]:
            content.remove(old["id"])
        if words:
            keep = [
                {"t": w["t"], "q": [[round(v, 1) for v in p] for p in w["q"]], "c": w["c"],
                 "l": w["l"], "ok": bool(w.get("ok"))}
                for w in words
            ]  # fmt: skip
            r = doc[pno].rect
            content.put({"type": "ocr", "box": [0, 0, r.width, r.height], "words": keep})
        return []

    _guarded(doc, pno, content, change)
