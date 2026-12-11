"""The fonts for new text: free, bundled with MuPDF, embedded once per document."""

from __future__ import annotations

from functools import cache

import pymupdf

from . import symbols
from .errors import PdfError
from .resources import set_resource

# family -> regular, bold, italic, bold italic
_CODES = {
    "sans": ("helv", "hebo", "heit", "hebi"),
    "serif": ("tiro", "tibo", "tiit", "tibi"),
    "mono": ("cour", "cobo", "coit", "cobi"),
}
PREFIX = "Nimbus"  # what the names inside these font files start with
_KEY = "PDFStudioFonts"


def font_code(family: str, bold: bool = False, italic: bool = False) -> str:
    return _CODES[family][bool(bold) + 2 * bool(italic)]


def describe(code: str) -> tuple[str, bool, bool]:
    """Family, bold and italic of a bundled font."""
    for family, codes in _CODES.items():
        if code in codes:
            n = codes.index(code)
            return family, bool(n & 1), bool(n & 2)
    raise KeyError(code)


@cache
def font(code: str) -> pymupdf.Font:
    return pymupdf.Font(code)


def similar(name: str, flags: int) -> str:
    """The bundled font closest to one found in a document."""
    low = name.lower()
    bold = bool(flags & pymupdf.TEXT_FONT_BOLD) or any(
        w in low for w in ("bold", "black", "heavy", "semib")
    )
    italic = bool(flags & pymupdf.TEXT_FONT_ITALIC) or "italic" in low or "oblique" in low
    # By name: the serif flag in real files is unreliable.
    serif = ("times", "roman", "georgia", "garamond", "cambria", "palatino", "book", "minion", "cm")
    if flags & pymupdf.TEXT_FONT_MONOSPACED or any(w in low for w in ("mono", "courier", "consol")):
        family = "mono"
    elif "sans" not in low and ("serif" in low or any(w in low for w in serif)):
        family = "serif"
    else:
        family = "sans"
    return font_code(family, bold, italic)


def use_font(doc: pymupdf.Document, page: pymupdf.Page, code: str) -> str:
    """Make the font available on the page; returns its resource name."""
    set_resource(doc, page.xref, "Font", f"PS{code}", f"{font_xref(doc, page, code)} 0 R")
    return f"PS{code}"


def font_xref(doc: pymupdf.Document, page: pymupdf.Page, code: str) -> int:
    """The embedded font; ``page`` takes it in if the document does not have it yet."""
    catalog = doc.pdf_catalog()
    kind, value = doc.xref_get_key(catalog, f"{_KEY}/{code}")
    xref = int(value.split()[0]) if kind == "xref" else 0
    if not 0 < xref < doc.xref_length() or doc.xref_get_key(xref, "Type")[1] != "/Font":
        xref = page.insert_font(fontname=f"PS{code}", fontbuffer=font(code).buffer)
        if doc.xref_get_key(catalog, _KEY)[0] == "null":
            doc.xref_set_key(catalog, _KEY, "<<>>")
        doc.xref_set_key(catalog, f"{_KEY}/{code}", f"{xref} 0 R")
    return xref


def parts(code: str, text: str) -> list[tuple[str, bool]]:
    """The text in pieces, and whether a piece is an emoji or sign that the font does not have."""
    f, out = font(code), []
    for char in symbols.split(text):
        foreign = symbols.is_emoji(char) or (
            symbols.is_sign(char) and not f.has_glyph(ord(char))
        )  # fmt: skip
        if foreign and symbols.available(char):
            out.append((char, True))
        elif out and not out[-1][1]:
            out[-1] = (out[-1][0] + char, False)
        else:
            out.append((char, False))
    return out


def length(code: str, text: str, size: float) -> float:
    f = font(code)
    return sum(
        symbols.width(t) * size if sign else f.text_length(t, size) for t, sign in parts(code, text)
    )


def encode(code: str, text: str) -> bytes:
    """Glyph codes for the embedded (Identity-H) font."""
    f = font(code)
    if missing := sorted({c for c in text if not f.has_glyph(ord(c))}):
        raise PdfError("missing_glyph", "Diese Zeichen sind nicht verfügbar: " + " ".join(missing))
    return b"".join(f.has_glyph(ord(c)).to_bytes(2) for c in text)
