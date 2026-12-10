"""Strategy A (PRD 6.5 prototype): redact the original glyphs, then re-insert text on top.

Kept only to compare against strategy B in ADR-0002. Uses the same verifier.
"""

from __future__ import annotations

import pymupdf

from pdfunleashed.infrastructure.pdf import text_edit as te


def replace_text(source: bytes, pno: int, needle: str, replacement: str, occurrence: int = 0):
    doc = pymupdf.open("pdf", source)
    te.preflight(doc, pno)
    work = pymupdf.open("pdf", source)
    page = work[pno]
    if any(a.type[0] == pymupdf.PDF_ANNOT_REDACT for a in page.annots()):
        raise te.EditRefused("Vorhandene Schwärzungen würden mit angewendet.")
    target = te.locate(doc[pno], needle, occurrence)
    first = target.line[target.start]
    count = len(te._squash(needle))
    tail = target.line[target.start :]
    end = len(tail)
    for i in range(count, len(tail)):  # stop at a column gap
        if te._along(tail[i]) - te._along(tail[i - 1]) > 2.5 * first.style[1]:
            end = i
            break
    tail = tail[:end]

    font_name, size, color = first.style[:3]
    match = [
        f
        for f in page.get_fonts(full=True)
        if f[3].split("+")[-1].replace(" ", "-") in (font_name, font_name.replace(" ", "-"))
    ]
    if not match:
        raise te.EditRefused("Originalschrift nicht eindeutig gefunden.")
    xref, ext, _, base, *_ = match[0]
    if ext == "n/a":
        codes = {"Helvetica": "helv", "Helvetica-Bold": "hebo"}
        if base not in codes:
            raise te.EditRefused("Nicht eingebettete Schrift.")
        font = pymupdf.Font(codes[base])
    else:
        font = pymupdf.Font(fontbuffer=work.extract_font(xref)[3])
    if missing := {c for c in replacement if not c.isspace() and not font.has_glyph(ord(c))}:
        raise te.EditRefused(f"Zeichen fehlen in der Schrift: {sorted(missing)}")

    for g in tail:  # thin band through each glyph: avoids neighbouring lines
        r = pymupdf.Rect(g.bbox)
        mid = (r.y0 + r.y1) / 2
        page.add_redact_annot(
            pymupdf.Rect(r.x0 + 0.2, mid - 0.5, r.x1 - 0.2, mid + 0.5), fill=False, cross_out=False
        )
    page.apply_redactions(images=0, graphics=0, text=0)
    tw = pymupdf.TextWriter(page.rect)
    delta = font.text_length(replacement, size) - font.text_length(needle, size)
    tw.append((first.x, first.y), replacement, font=font, fontsize=size)
    for g in tail[count:]:
        tw.append((g.x + delta, g.y), g.char, font=font, fontsize=size)
    tw.write_text(page, color=color)
    data = work.tobytes(garbage=1, deflate=True)
    rects = te.verify(doc, pymupdf.open("pdf", data), target, replacement)
    return te.EditResult(data, changed_rects=rects)
