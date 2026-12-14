"""What could go along by mistake when a PDF is passed on, and a cleaned copy without it.

The cleaned copy keeps every page as it looks; only what the person chose is left out. It is
read back and compared before it is handed over.
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from .errors import PdfError
from .redaction import marks

INFO_KEYS = ("author", "creator", "producer", "title", "subject", "keywords")
CHOICES = ("info", "comments", "attachments", "javascript", "versions")  # versions: always gone
_KEPT_ANNOTS = (pymupdf.PDF_ANNOT_LINK, pymupdf.PDF_ANNOT_WIDGET, pymupdf.PDF_ANNOT_REDACT)
_MOST_OBJECTS = 200_000
_SCRIPT = re.compile(r"/(?:JavaScript|JS)(?![A-Za-z0-9])")


def look(doc: pymupdf.Document, untouched: bool) -> dict:
    """Everything worth a second look; ``untouched``: the file would be passed on byte for byte."""
    meta = doc.metadata or {}
    comments = 0
    for page in doc:
        comments += sum(a.type[0] not in _KEPT_ANNOTS for a in page.annots())
    signed = doc.get_sigflags() > 0
    return {
        "info": [[k, meta[k].strip()] for k in INFO_KEYS if (meta.get(k) or "").strip()],
        "xmp": bool(doc.get_xml_metadata().strip()),
        "comments": comments,
        "marks": sum(len(r) for r in marks(doc).values()),
        "attachments": [doc.embfile_info(n).get("filename") or n for n in doc.embfile_names()],
        "javascript": _javascript(doc),
        "layers": sum(not layer["on"] for layer in doc.get_ocgs().values()),
        # A saved change rewrites the whole file; an untouched one keeps its earlier versions.
        "versions": doc.version_count - 1 if untouched and not signed else 0,
        "signed": signed,
    }


def _javascript(doc: pymupdf.Document) -> bool:
    for xref in range(1, min(doc.xref_length(), _MOST_OBJECTS)):
        try:
            text = doc.xref_object(xref, compressed=True)
        except RuntimeError:
            continue
        if _SCRIPT.search(text):
            return True
    return False


def clean(doc: pymupdf.Document, tmp: Path, chosen: list[str]) -> None:
    """Write ``doc``, which this changes, to ``tmp`` without what was chosen."""
    if set(chosen) - set(CHOICES):
        raise PdfError("bad_choice", "Unbekannte Auswahl.")
    if "comments" in chosen:
        if marks(doc):
            raise PdfError(
                "marked", "Zuerst schwärzen: Es sind noch Stellen zum Schwärzen markiert."
            )
        for page in doc:
            for annot in [a for a in page.annots() if a.type[0] not in _KEPT_ANNOTS]:
                page.delete_annot(annot)
    if "javascript" in chosen:
        _drop_scripts(doc)
    if "attachments" in chosen and doc.xref_get_key(doc.pdf_catalog(), "PageMode")[1] == (
        "/UseAttachments"
    ):
        doc.xref_set_key(doc.pdf_catalog(), "PageMode", "/UseNone")
    doc.scrub(
        attached_files="attachments" in chosen, embedded_files="attachments" in chosen,
        javascript="javascript" in chosen,
        metadata="info" in chosen, xml_metadata="info" in chosen, thumbnails=True,
        clean_pages=False, hidden_text=False, redactions=False, redact_images=0,
        remove_links=False, reset_fields=False, reset_responses=False,
    )  # fmt: skip
    # Written anew, without earlier versions and without objects nothing refers to any more.
    doc.save(tmp, garbage=4, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)


def _drop_scripts(doc: pymupdf.Document) -> None:
    """Every action that runs a script: on opening, on events, behind links, in the name tree."""

    def runs_script(kind: str, value: str) -> bool:
        if kind == "xref":
            target = int(value.split()[0])
            return bool(_SCRIPT.search(doc.xref_object(target, compressed=True)))
        return kind == "dict" and bool(_SCRIPT.search(value))

    for xref in range(1, min(doc.xref_length(), _MOST_OBJECTS)):
        try:
            keys = doc.xref_get_keys(xref)
        except RuntimeError:
            continue
        if "AA" in keys:
            doc.xref_set_key(xref, "AA", "null")
        for key in ("A", "OpenAction"):
            if key in keys and runs_script(*doc.xref_get_key(xref, key)):
                doc.xref_set_key(xref, key, "null")
    if doc.xref_get_key(doc.pdf_catalog(), "Names/JavaScript")[0] != "null":
        doc.xref_set_key(doc.pdf_catalog(), "Names/JavaScript", "null")


def check(original: pymupdf.Document, written: pymupdf.Document, chosen: list[str]) -> dict:
    """The copy must show the same pages with the same text, and nothing chosen may be left."""
    problem = PdfError("invalid", "Die bereinigte Kopie hat die Prüfung nicht bestanden.")
    if written.is_repaired or written.page_count != original.page_count:
        raise problem
    for a, b in zip(original, written, strict=True):
        if a.rect != b.rect or a.get_text() != b.get_text():
            raise problem
    left = look(written, untouched=True)
    if ("info" in chosen and _personal(left["info"])) or (
        "comments" in chosen and left["comments"]
    ):
        raise problem
    if ("attachments" in chosen and left["attachments"]) or (
        "javascript" in chosen and left["javascript"]
    ):
        raise problem
    return left


def _personal(info: list) -> bool:
    """Writing a file names MuPDF as producer again; that is not about the person."""
    return any(k != "producer" for k, _v in info)
