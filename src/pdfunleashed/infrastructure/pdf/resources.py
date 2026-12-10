"""Page resources: add and remove single entries without touching other pages."""

from __future__ import annotations

import pymupdf


def _category(doc: pymupdf.Document, page_xref: int, category: str) -> tuple[int, str]:
    """Owner object and path of one resource category, private to this page.

    Dictionaries shared between pages are copied first; their entries are still shared.
    """
    for path in ("Resources", f"Resources/{category}"):
        kind, value = doc.xref_get_key(page_xref, path)
        if kind == "xref":
            value = doc.xref_object(int(value.split()[0]), compressed=True)
            doc.xref_set_key(page_xref, path, value)
        elif kind != "dict":
            doc.xref_set_key(page_xref, path, "<<>>")
    return page_xref, f"Resources/{category}"


def set_resource(
    doc: pymupdf.Document, page_xref: int, category: str, name: str, value: str
) -> None:
    owner, path = _category(doc, page_xref, category)
    doc.xref_set_key(owner, f"{path}/{name}", value)


def drop_resource(doc: pymupdf.Document, page_xref: int, category: str, name: str) -> None:
    set_resource(doc, page_xref, category, name, "null")
