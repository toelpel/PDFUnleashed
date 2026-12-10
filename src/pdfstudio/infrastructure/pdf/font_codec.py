"""Map Unicode to the codes of a font that is already in the PDF, and back.

Re-using the original font resource is what keeps an edit faithful. If a code cannot be
determined with certainty the codec raises :class:`FontUnsupported`; callers then refuse the edit.
"""

from __future__ import annotations

import re

import pymupdf


class FontUnsupported(ValueError):
    pass


_BF_BLOCK = re.compile(rb"beginbf(char|range)(.*?)endbf(?:char|range)", re.S)
_BF_ITEM = re.compile(rb"<([0-9A-Fa-f\s]*)>|(\[)|(\])")
_BASE = {"WinAnsiEncoding": "cp1252", "MacRomanEncoding": "mac_roman"}


def _utf16(hexa: bytes) -> str:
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


class FontCodec:
    def __init__(self, doc: pymupdf.Document, xref: int):
        def key(path: str, owner: int = xref) -> tuple[str, str]:
            return doc.xref_get_key(owner, path)

        subtype = key("Subtype")[1]
        self.xref = xref
        self.base_font = key("BaseFont")[1].lstrip("/")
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
        elif subtype in ("/Type1", "/TrueType", "/MMType1"):
            if not self.to_text:
                self.to_text = self._simple_encoding(doc, xref)
        else:
            raise FontUnsupported(f"Schrifttyp {subtype.lstrip('/')} nicht unterstützt")

        # Prefer the lowest code when several map to the same text.
        self.to_code: dict[str, int] = {}
        for code in sorted(self.to_text, reverse=True):
            self.to_code[self.to_text[code]] = code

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

    def encode(self, text: str) -> bytes:
        missing = sorted({c for c in text if c not in self.to_code})
        if missing:
            raise FontUnsupported(
                "Zeichen in der Originalschrift nicht vorhanden: " + " ".join(map(repr, missing))
            )
        return b"".join(self.to_code[c].to_bytes(self.code_len) for c in text)
