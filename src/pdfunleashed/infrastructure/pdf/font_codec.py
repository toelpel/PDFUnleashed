"""Map Unicode to the codes of a font that is already in the PDF, and back.

Re-using the original font resource is what keeps an edit faithful. If a code cannot be
determined with certainty the codec raises :class:`FontUnsupported`; callers then refuse the edit.
"""

from __future__ import annotations

import re
import struct
import unicodedata

import pymupdf

from . import system_fonts


class FontUnsupported(ValueError):
    pass


def lacking(base_font: str, chars: list[str]) -> str:
    """What to tell the user about characters that are not in the file."""
    name = base_font.split("+")[-1].replace("#20", " ")
    text = f"Die Schrift in dieser Datei enthält nicht: {' '.join(chars)}"
    if system_fonts.find(base_font):
        return f"{text}. {name} ist auf diesem PC installiert und kann es ergänzen."
    return f"{text}. Eine ähnliche Schrift kann es ergänzen."


_BF_BLOCK = re.compile(rb"beginbf(char|range)(.*?)endbf(?:char|range)", re.S)
_BF_ITEM = re.compile(rb"<([0-9A-Fa-f\s]*)>|(\[)|(\])")
NBSP = " "
_BASE = {"WinAnsiEncoding": "cp1252", "MacRomanEncoding": "mac_roman"}


def _utf16(hexa: bytes) -> str:
    if len(hexa) % 2:  # a plain number, as some programs write characters beyond 0xFFFF
        number = int(hexa or b"0", 16)
        return chr(number) if number <= 0x10FFFF else "�"
    raw = bytes.fromhex(hexa.decode())
    return raw.decode("utf-16-be", "replace") if len(raw) > 1 else raw.decode("latin-1")


def parse_tounicode(cmap: bytes) -> tuple[dict[int, str], int]:
    """Return ``{code: text}`` and the code length in bytes."""
    table: dict[int, str] = {}
    width = 0
    for kind, body in _BF_BLOCK.findall(cmap):
        items: list = []
        stack: list | None = None
        for hexa, opened, closed in _BF_ITEM.findall(body):
            if opened:
                stack = []
            elif closed:
                items.append(stack)
                stack = None
            else:
                (items if stack is None else stack).append(b"".join(hexa.split()))
        step = 2 if kind == b"char" else 3
        for i in range(0, len(items) - step + 1, step):
            first = items[i]
            width = max(width, len(first) // 2)
            if kind == b"char":
                table[int(first, 16)] = _utf16(items[i + 1])
                continue
            lo, hi, dst = int(first, 16), int(items[i + 1], 16), items[i + 2]
            if hi - lo > 0xFFFF:
                raise FontUnsupported("ToUnicode-Bereich ungültig")
            if isinstance(dst, list):
                table.update({lo + k: _utf16(d) for k, d in enumerate(dst)})
            else:
                base = _utf16(dst)
                if base:
                    for k in range(hi - lo + 1):
                        last = ord(base[-1]) + k
                        if last <= 0x10FFFF:
                            table[lo + k] = base[:-1] + chr(last)
    return table, width


# The fonts every PDF viewer brings along; their widths need not be in the file.
_STANDARD = {
    "Helvetica": "helv", "Helvetica-Bold": "hebo", "Helvetica-Oblique": "heit",
    "Helvetica-BoldOblique": "hebi", "Times-Roman": "tiro", "Times-Bold": "tibo",
    "Times-Italic": "tiit", "Times-BoldItalic": "tibi", "Courier": "cour",
    "Courier-Bold": "cobo", "Courier-Oblique": "coit", "Courier-BoldOblique": "cobi",
}  # fmt: skip


def _cid_widths(doc: pymupdf.Document, text: str) -> dict[int, float]:
    out: dict[int, float] = {}
    text = re.sub(r"(\d+) 0 R", lambda m: doc.xref_object(int(m[1])), text.strip()[1:-1])
    items: list[float] = []
    for token in re.findall(r"\[[^\]]*\]|-?[\d.]+", text):
        if token[0] == "[":
            first = int(items.pop())
            out |= {first + i: float(w) for i, w in enumerate(token[1:-1].split())}
        else:
            items.append(float(token))
            if len(items) == 3:
                if 0 <= items[1] - items[0] <= 0xFFFF:
                    out |= dict.fromkeys(range(int(items[0]), int(items[1]) + 1), items[2])
                items = []
    return out


def _entry(doc: pymupdf.Document, text: str, key: str) -> str | None:
    """The value of a key in a dictionary: a number, an array, or what a reference leads to."""
    found = re.search(rf"/{key}(?=[\s\[])\s*", text)
    if not found:
        return None
    rest = text[found.end() :]
    if ref := re.match(r"(\d+) 0 R", rest):
        return doc.xref_object(int(ref[1])).strip()
    if rest.startswith("["):
        depth = 0
        for i, c in enumerate(rest):
            depth += (c == "[") - (c == "]")
            if not depth:
                return rest[: i + 1]
    number = re.match(r"-?[\d.]+", rest)
    return number[0] if number else None


class FontCodec:
    def __init__(self, doc: pymupdf.Document, xref: int):
        def key(path: str, owner: int = xref) -> tuple[str, str]:
            return doc.xref_get_key(owner, path)

        subtype = key("Subtype")[1]
        self.xref, self._doc = xref, doc
        self.base_font = key("BaseFont")[1].lstrip("/") if subtype != "/Type3" else ""
        self.is_subset = bool(re.match(r"[A-Z]{6}\+", self.base_font))
        self.code_len = 1
        self.to_text: dict[int, str] = {}

        kind, ref = key("ToUnicode")
        if kind == "xref":
            cmap = doc.xref_stream(int(ref.split()[0])) or b""
            self.to_text, width = parse_tounicode(cmap)
        if subtype == "/Type0":
            if key("Encoding")[1] != "/Identity-H":
                raise FontUnsupported("CID-Kodierung nicht unterstützt")
            if not self.to_text or width != 2:
                raise FontUnsupported("Schrift ohne eindeutige Zeichenzuordnung (ToUnicode)")
            self.code_len = 2
        elif subtype == "/Type3":
            # Drawings as characters: how browsers write emoji, and how we do.
            matrix = re.findall(r"-?[\d.]+(?:e-?\d+)?", key("FontMatrix")[1])
            a, b, c, d = (float(v) for v in matrix[:4]) if len(matrix) == 6 else (0, 0, 0, 0)
            if not self.to_text or width != 1 or b or c or a <= 0 or not d:
                raise FontUnsupported("Schrift ohne eindeutige Zeichenzuordnung (ToUnicode)")
            self._unit = a
        elif subtype in ("/Type1", "/TrueType", "/MMType1"):
            if not self.to_text:
                self.to_text = self._simple_encoding(doc, xref)
        else:
            raise FontUnsupported(f"Schrifttyp {subtype.lstrip('/')} nicht unterstützt")

        # Prefer the lowest code when several map to the same text.
        self.to_code: dict[str, int] = {}
        for code in sorted(self.to_text, reverse=True):
            self.to_code[self.to_text[code]] = code
        hard = self.to_code.get(NBSP)
        if hard is not None and " " not in self.to_code:
            # Both look the same, and many programs name the only space of a font like this.
            self.to_text[hard] = " "
            self.to_code[" "] = hard

    @staticmethod
    def _simple_encoding(doc: pymupdf.Document, xref: int) -> dict[int, str]:
        owner, path = xref, "Encoding"
        kind, value = doc.xref_get_key(owner, path)
        if kind == "xref":
            owner, path = int(value.split()[0]), ""
            kind = "dict"
        if kind == "name":
            base, differences = value.lstrip("/"), None
        elif kind == "dict":
            prefix = f"{path}/" if path else ""
            base = doc.xref_get_key(owner, f"{prefix}BaseEncoding")[1].lstrip("/")
            differences = doc.xref_get_key(owner, f"{prefix}Differences")[1]
        else:
            raise FontUnsupported("Schrift ohne bekannte Kodierung")
        if base not in _BASE:
            raise FontUnsupported(f"Kodierung {base} nicht unterstützt")
        table = {}
        for code in range(32, 256):
            try:
                table[code] = bytes([code]).decode(_BASE[base])
            except UnicodeDecodeError:
                continue
        if differences and differences != "null":
            code = 0
            for item in re.findall(r"/[^\s/\[\]]+|\d+", differences):
                if item[0] == "/":
                    uni = pymupdf.glyph_name_to_unicode(item[1:])
                    table.pop(code, None)
                    if uni and uni != 0xFFFD:
                        table[code] = chr(uni)
                    code += 1
                else:
                    code = int(item)
        return table

    def decode(self, raw: bytes) -> list[tuple[int, int, str]]:
        """``[(start, end, text)]`` for each code; unknown codes decode to U+FFFD."""
        n = self.code_len
        if len(raw) % n:
            raise FontUnsupported("unvollständiger Zeichencode")
        return [
            (i, i + n, self.to_text.get(int.from_bytes(raw[i : i + n]), "�"))
            for i in range(0, len(raw), n)
        ]

    def width(self, code: bytes) -> float | None:
        """How far a character moves on, as a share of the font size. None if unknown."""
        if self._widths is None:
            self._widths = self._read_widths()
        table, default = self._widths
        value = table.get(int.from_bytes(code), default)
        return None if value is None else value * self._unit

    _unit = 0.001  # widths -> shares of the font size
    _widths: tuple[dict[int, float], float | None] | None = None

    def _read_widths(self) -> tuple[dict[int, float], float | None]:
        doc, xref = self._doc, self.xref

        def value(owner: int, key: str) -> str:
            kind, text = doc.xref_get_key(owner, key)
            return doc.xref_object(int(text.split()[0])) if kind == "xref" else text

        def number(owner: int, key: str) -> float | None:
            try:
                return float(value(owner, key))
            except ValueError:
                return None

        if self.code_len == 2:
            found = _entry(doc, self._descendant(), "DW")
            default = 1000.0 if found is None else float(found)
            return _cid_widths(doc, _entry(doc, self._descendant(), "W") or "[]"), default
        first, text = number(xref, "FirstChar"), value(xref, "Widths")
        if first is not None and text.startswith("["):
            numbers = re.findall(r"-?[\d.]+(?: 0 R)?", text)
            if any(n.endswith("R") for n in numbers):
                return {}, None
            return {int(first) + i: float(n) for i, n in enumerate(numbers)}, None
        try:
            font = pymupdf.Font(_STANDARD[self.base_font])
        except KeyError:
            return {}, None
        return {
            code: font.glyph_advance(ord(text)) * 1000
            for code, text in self.to_text.items() if len(text) == 1 and font.has_glyph(ord(text))
        }, None  # fmt: skip

    def _descendant(self) -> str:
        """The font that a composite font is made of, as it stands in the file."""
        text = self._doc.xref_get_key(self.xref, "DescendantFonts")[1].strip()
        # It may be an array or a reference to one, with the font itself or a reference to that.
        for _ in range(3):
            text = text.removeprefix("[").strip()
            if not (ref := re.match(r"(\d+) 0 R", text)):
                break
            text = self._doc.xref_object(int(ref[1])).strip()
        return text

    def has(self, char: str) -> bool:
        """Whether the font can draw a character; subsets list what they lack as zero wide."""
        if char not in self.to_code:
            return False
        if char.isspace() or unicodedata.combining(char[0]):
            return True
        width = self.width(self.to_code[char].to_bytes(self.code_len))
        if width == 0 or (width is None and self.is_subset):
            return False
        return not (self.is_subset and self._blank(self.to_code[char]))

    def _blank(self, code: int) -> bool:
        """Whether a subset still lists a character but has lost its outline."""
        if self.code_len != 2:
            return False
        if self._outlines is None:
            self._outlines = self._read_outlines()
        return bool(self._outlines) and not (
            code + 1 < len(self._outlines) and self._outlines[code] < self._outlines[code + 1]
        )

    _outlines: tuple[int, ...] | None = None

    def _read_outlines(self) -> tuple[int, ...]:
        """Where each glyph of the embedded font starts; nothing if the codes are not glyphs."""
        try:
            kinds = self._descendant()
            if "/CIDFontType2" not in kinds or re.search(r"/CIDToGIDMap\s+\d", kinds):
                return ()
            data = self._doc.extract_font(self.xref)[3]
            count = struct.unpack_from(">H", data, 4)[0]
            tables = {
                tag: (at, size)
                for tag, _, at, size in struct.iter_unpack(">4sIII", data[12 : 12 + 16 * count])
            }
            wide = struct.unpack_from(">h", data, tables[b"head"][0] + 50)[0]
            at, size = tables[b"loca"]
            return tuple(
                n for (n,) in struct.iter_unpack(">I" if wide else ">H", data[at : at + size])
            )
        except RuntimeError, ValueError, TypeError, KeyError, struct.error:
            return ()

    def encode(self, text: str) -> bytes:
        if len(text) > 1 and self.has(text):  # several codes for one character: an emoji
            return self.to_code[text].to_bytes(self.code_len)
        missing = sorted({c for c in text if not self.has(c)})
        if missing:
            raise FontUnsupported(lacking(self.base_font, missing))
        return b"".join(self.to_code[c].to_bytes(self.code_len) for c in text)
