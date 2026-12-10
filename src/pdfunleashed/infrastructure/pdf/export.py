"""New files made from documents: some pages, several PDFs in one, pictures, plain text."""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

import pymupdf

from . import word
from .document import (
    PdfDocument,
    _replace,
    _strip_unreachable_pages,
    add_image_pages,
    open_pdf,
)
from .errors import PdfError

MAX_PIXELS = 120_000_000
_IO = "Die Datei konnte nicht geschrieben werden."
_LOCKED = "Die Datei ist schreibgeschützt oder in einem anderen Programm geöffnet."


def _write(target: Path, make: Callable[[Path], None]) -> None:
    """Through a temporary neighbour, so that a failure never leaves half a file."""
    tmp = target.with_name(f".{target.stem[:40]}-{uuid.uuid4().hex[:8]}{target.suffix}")
    try:
        make(tmp)
        _replace(tmp, target)
    except PermissionError as exc:
        raise PdfError("locked", _LOCKED) from exc
    except (OSError, RuntimeError, ValueError) as exc:
        raise PdfError("io", _IO) from exc
    finally:
        tmp.unlink(missing_ok=True)


def may_copy(source: PdfDocument) -> bool:
    return not source._restricted or bool(source.doc.permissions & pymupdf.PDF_PERM_COPY)


def _check_copy(source: PdfDocument) -> None:
    if not may_copy(source):
        raise PdfError("protected", "Aus diesem PDF dürfen keine Inhalte entnommen werden.")


def extract(source: PdfDocument, pages: Sequence[int], target: Path) -> None:
    """A PDF with only these pages; password and features of the document are kept."""
    _check_copy(source)
    if not pages or min(pages) < 0 or max(pages) >= source.doc.page_count:
        raise PdfError("bad_page", "Diese Seiten gibt es nicht.")

    def make(tmp: Path) -> None:
        doc, _ = open_pdf(source.copy.path, source.password)
        with doc:
            doc.select(list(pages))
            _strip_unreachable_pages(doc)
            doc.save(tmp, garbage=1, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
        _check(tmp, len(pages), source.password)

    _write(target, make)


def _check(path: Path, count: int, password: str | None = None) -> None:
    doc, _ = open_pdf(path, password)
    with doc:
        if doc.page_count != count or doc.is_repaired:
            raise PdfError("invalid", "Die neue Datei hat die Prüfung nicht bestanden.")


def merge(items: Sequence[dict], target: Path) -> int:
    """Join PDFs in the given order; each one's bookmarks move below an entry with its name."""
    if not items:
        raise PdfError("bad_page", "Es wurden keine Dateien gewählt.")
    count = 0

    def make(tmp: Path) -> None:
        nonlocal count
        with pymupdf.open() as out:
            toc: list[list] = []
            for item in items:
                path = Path(item["path"])
                try:
                    doc, restricted = open_pdf(path, item.get("password"))
                except PdfError as exc:
                    raise PdfError(exc.code, f"{path.name}: {exc}") from exc
                with doc:
                    if restricted and not doc.permissions & pymupdf.PDF_PERM_COPY:
                        raise PdfError(
                            "protected", f"{path.name}: Daraus dürfen keine Seiten kopiert werden."
                        )
                    first = out.page_count
                    out.insert_pdf(doc)
                    toc.append([1, path.stem, first + 1])
                    toc += [
                        [lvl + 1, title, page + first]
                        for lvl, title, page in doc.get_toc()
                        if page > 0
                    ]
            count = out.page_count
            if len(items) > 1:
                out.set_toc(toc)
            out.save(tmp, garbage=3, deflate=True)
        _check(tmp, count)

    _write(target, make)
    return count


def create(target: Path, size: Sequence[float] | None, images: Sequence[str]) -> int:
    """A new PDF: one page per image, or a single blank page."""
    count = 0

    def make(tmp: Path) -> None:
        nonlocal count
        with pymupdf.open() as doc:
            if images:
                add_image_pages(doc, 0, [Path(p) for p in images], size)
            else:
                w, h = size or (595.28, 841.89)
                doc.new_page(width=w, height=h)
            count = doc.page_count
            doc.save(tmp, garbage=1, deflate=True)
        _check(tmp, count)

    _write(target, make)
    return count


def picture(source: PdfDocument, page: int, target: Path, dpi: int) -> None:
    _check_copy(source)
    if not 0 <= page < source.doc.page_count:
        raise PdfError("bad_page", "Diese Seite gibt es nicht.")
    p = source.doc[page]
    if not 10 <= dpi <= 1200 or p.rect.width * p.rect.height * (dpi / 72) ** 2 > MAX_PIXELS:
        raise PdfError("too_large", f"Seite {page + 1} ist für {dpi} dpi zu gross.")

    def make(tmp: Path) -> None:
        pix = p.get_pixmap(dpi=dpi, alpha=False)
        pix.set_dpi(dpi, dpi)
        if target.suffix.lower() in (".jpg", ".jpeg"):
            pix.save(tmp, output="jpg", jpg_quality=92)
        else:
            pix.save(tmp, output="png")

    _write(target, make)


def word_file(
    source: PdfDocument, pages: Sequence[int], target: Path, progress: Callable | None = None
) -> dict:
    """Text, tables and pictures as a Word document."""
    _check_copy(source)
    report: dict = {}

    def make(tmp: Path) -> None:
        with open_pdf(source.copy.path, source.password)[0] as doc:
            report.update(word.make(doc, tmp, list(pages), progress))

    _write(target, make)
    return report


def plain_text(source: PdfDocument, pages: Sequence[int], target: Path) -> int:
    """Text of the pages; returns how many characters there were."""
    _check_copy(source)
    parts = [source.doc[n].get_text("text", sort=True).strip() for n in pages]

    def make(tmp: Path) -> None:
        text = "\n\n".join(parts) + "\n"
        with tmp.open("w", encoding="utf-8", newline=os.linesep) as f:
            f.write(text)

    _write(target, make)
    return sum(len(p) for p in parts)
