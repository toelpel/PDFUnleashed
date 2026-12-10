"""Making files smaller (PRD X02): first without any loss, then with smaller pictures."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from .errors import PdfError

# level -> picture resolution above which pictures shrink, the new resolution, JPEG quality
LEVELS: dict[str, tuple[int, int, int] | None] = {
    "exact": None,
    "good": (260, 200, 80),
    "small": (160, 120, 60),
}
CHECKED_PAGES = 60


def make(doc: pymupdf.Document, out: Path, level: str, password: str | None = None) -> None:
    """Write a smaller version of ``doc``, which is changed by this, and check it."""
    if level not in LEVELS:
        raise PdfError("unknown_op", "Unbekannte Anfrage.")
    if doc.get_sigflags() > 0:
        raise PdfError(
            "signed",
            "Das PDF ist digital signiert. Verkleinern würde die Signatur ungültig machen.",
        )
    count = doc.page_count
    sample = _sample(count)
    texts = {n: doc[n].get_text() for n in sample}
    looks = {n: _look(doc[n]) for n in sample}
    for page in doc:  # small pictures of the pages for viewers; they make their own
        doc.xref_set_key(page.xref, "Thumb", "null")
    if pictures := LEVELS[level]:
        threshold, target, quality = pictures
        doc.rewrite_images(
            dpi_threshold=threshold, dpi_target=target, quality=quality,
            lossy=True, lossless=True, bitonal=False, color=True, gray=True,
        )  # fmt: skip
    doc.save(
        out, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, use_objstms=1,
        encryption=pymupdf.PDF_ENCRYPT_KEEP,
    )  # fmt: skip
    _check(out, password, count, texts, looks if level == "exact" else {}, sample)


def _check(out: Path, password: str | None, count: int, texts, looks, sample) -> None:
    problem = PdfError("invalid", "Die verkleinerte Datei hat die Prüfung nicht bestanden.")
    with pymupdf.open(out) as new:
        if new.needs_pass and not new.authenticate(password or ""):
            raise problem
        if new.is_repaired or new.page_count != count:
            raise problem
        for n in sample:
            if new[n].get_text() != texts[n] or (looks and _look(new[n]) != looks[n]):
                raise problem


def _sample(count: int) -> list[int]:
    step = max(1, count // CHECKED_PAGES)
    return sorted({*range(0, count, step), count - 1})


def _look(page: pymupdf.Page) -> bytes:
    return page.get_pixmap(dpi=48).samples


def picture_pages(doc: pymupdf.Document) -> list[int]:
    """Pages with pictures, the largest pictures first."""
    sizes = []
    for n in range(doc.page_count):
        area = sum(i[2] * i[3] for i in doc.get_page_images(n))
        if area:
            sizes.append((-area, n))
    return [n for _, n in sorted(sizes)]
