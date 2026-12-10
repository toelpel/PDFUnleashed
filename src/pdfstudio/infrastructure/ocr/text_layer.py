"""Write OCR results as an invisible, searchable text layer. The scan image is untouched."""

from __future__ import annotations

import math

import pymupdf

from .provider import OcrToken


def has_native_text(page: pymupdf.Page) -> bool:
    return any(span["chars"] for span in page.get_texttrace())


def add_text_layer(page: pymupdf.Page, tokens: list[OcrToken], image_size: tuple[int, int]) -> int:
    """Return the number of tokens written. Refuses pages that already contain text."""
    if has_native_text(page):
        raise ValueError("Die Seite enthält bereits Text; es entstünde eine doppelte Textschicht.")
    to_page = pymupdf.Matrix(page.rect.width / image_size[0], page.rect.height / image_size[1])
    to_page *= page.derotation_matrix
    font = pymupdf.Font("helv")  # bundled with MuPDF, covers Latin scripts, embedded on write
    written = 0
    for token in tokens:
        tl, tr, _, bl = (pymupdf.Point(p) * to_page for p in token.polygon)
        width, height = abs(tr - tl), abs(bl - tl)
        unit = font.text_length(token.text, 1)
        if not token.text.strip() or width <= 0 or unit <= 0:
            continue
        size = height / (font.ascender - font.descender)
        base = bl + (tl - bl) * (-font.descender / (font.ascender - font.descender))
        angle = math.degrees(math.atan2(tr.y - tl.y, tr.x - tl.x))
        matrix = pymupdf.Matrix(width / (unit * size), 1) * pymupdf.Matrix(-angle)
        tw = pymupdf.TextWriter(page.mediabox)
        tw.append(base, token.text, font=font, fontsize=size)
        tw.write_text(page, render_mode=3, morph=(base, matrix))
        written += 1
    return written
