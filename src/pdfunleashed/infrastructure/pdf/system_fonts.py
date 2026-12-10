"""The typeface of a document, if the same one is installed in Windows.

Documents usually contain only the characters they use. To type another one in exactly the same
typeface, its installed font is taken and only the needed characters are embedded. Fonts that
forbid embedding or subsetting are never used.
"""

from __future__ import annotations

import os
import struct
from functools import cache
from pathlib import Path

import pymupdf

RESTRICTED, NO_SUBSET = 0x0002, 0x0100


def _folders() -> list[Path]:
    return [
        Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "Fonts",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts",
    ]


@cache
def _installed() -> dict[str, str]:
    """PostScript name -> file of every usable TrueType font."""
    out: dict[str, str] = {}
    for folder in _folders():
        try:
            files = sorted(folder.glob("*.ttf"))
        except OSError:
            continue
        for file in files:
            try:
                name = usable_name(file)
            except OSError, ValueError, KeyError, struct.error:
                continue
            if name:
                out.setdefault(name, str(file))
    return out


def usable_name(file: Path) -> str:
    """The PostScript name, or nothing if the font may not be embedded."""
    with file.open("rb") as f:
        head = f.read(12)
        if head[:4] not in (b"\0\1\0\0", b"true"):
            return ""
        count = struct.unpack(">H", head[4:6])[0]
        tables = {}
        for _ in range(count):
            tag, _sum, at, length = struct.unpack(">4sIII", f.read(16))
            tables[tag] = (at, min(length, 1_000_000))

        def table(tag: bytes) -> bytes:
            f.seek(tables[tag][0])
            return f.read(tables[tag][1])

        rights = struct.unpack(">H", table(b"OS/2")[8:10])[0]
        if rights & 0xF == RESTRICTED or rights & NO_SUBSET:
            return ""
        names = table(b"name")
    count, start = struct.unpack(">HH", names[2:6])
    for i in range(count):
        platform, _, _, which, length, at = struct.unpack(">6H", names[6 + 12 * i : 18 + 12 * i])
        if which == 6:
            raw = names[start + at : start + at + length]
            return raw.decode("utf-16-be" if platform in (0, 3) else "latin-1", "replace")
    return ""


def find(base_font: str) -> str | None:
    """File of the installed font with this name in a PDF, e.g. ``ABCDEF+Calibri-Bold``."""
    name = base_font.split("+")[-1].split("#")[0]
    fonts = _installed()
    base, _, style = name.replace(",", "-").partition("-")
    options = [name, name.replace(",", "-"), f"{base}PS-{style}", f"{base}PS-{style}MT"]
    options += [f"{base}-{style}MT"] if style else [f"{base}MT", f"{base}PSMT", f"{base}-Regular"]
    for option in options:
        if option in fonts:
            return fonts[option]
    return None


@cache
def load(file: str) -> pymupdf.Font:
    return pymupdf.Font(fontfile=file)


def embed(doc: pymupdf.Document, file: str, chars: set[str]) -> int:
    """A font object with just these characters. Codes are glyph numbers (Identity-H)."""
    font = load(file)
    chars = {c for c in chars | {" "} if font.has_glyph(ord(c))}
    with pymupdf.open() as temp:
        page = temp.new_page()
        writer = pymupdf.TextWriter(page.rect)
        for i, c in enumerate(sorted(chars)):
            writer.append((20, 20 + i % 800), c, font=font, fontsize=8)
        writer.write_text(page)
        temp.subset_fonts()
        program = temp.extract_font(page.get_fonts()[0][0])[3]
    name = usable_name(Path(file)).replace(" ", "") or "Font"
    tag = "".join(chr(65 + b % 26) for b in os.urandom(6))
    data = doc.get_new_xref()
    doc.update_object(data, f"<</Length1 {len(program)}>>")
    doc.update_stream(data, program)
    b = font.bbox
    box = " ".join(str(round(v * 1000)) for v in (b.x0, b.y0, b.x1, b.y1))
    about = doc.get_new_xref()
    doc.update_object(about, (
        f"<</Type/FontDescriptor/FontName/{tag}+{name}/Flags 4/FontBBox[{box}]/ItalicAngle 0"
        f"/Ascent {round(font.ascender * 1000)}/Descent {round(font.descender * 1000)}"
        f"/CapHeight 700/StemV 80/FontFile2 {data} 0 R>>"
    ))  # fmt: skip
    glyphs = sorted((font.has_glyph(ord(c)), c) for c in chars)
    widths = " ".join(f"{g}[{round(font.glyph_advance(ord(c)) * 1000)}]" for g, c in glyphs)
    child = doc.get_new_xref()
    doc.update_object(child, (
        f"<</Type/Font/Subtype/CIDFontType2/BaseFont/{tag}+{name}/CIDToGIDMap/Identity"
        f"/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>"
        f"/FontDescriptor {about} 0 R/DW 0/W[{widths}]>>"
    ))  # fmt: skip
    table = "\n".join(f"<{g:04x}> <{c.encode('utf-16-be').hex()}>" for g, c in glyphs)
    cmap = doc.get_new_xref()
    doc.update_object(cmap, "<<>>")
    doc.update_stream(cmap, (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "/CIDSystemInfo <</Registry (Adobe) /Ordering (UCS) /Supplement 0>> def\n"
        "/CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
        "1 begincodespacerange <0000> <ffff> endcodespacerange\n"
        f"{len(glyphs)} beginbfchar\n{table}\nendbfchar\n"
        "endcmap CMapName currentdict /CMap defineresource pop end end\n"
    ).encode())  # fmt: skip
    font_xref = doc.get_new_xref()
    doc.update_object(font_xref, (
        f"<</Type/Font/Subtype/Type0/BaseFont/{tag}+{name}/Encoding/Identity-H"
        f"/DescendantFonts[{child} 0 R]/ToUnicode {cmap} 0 R>>"
    ))  # fmt: skip
    return font_xref
