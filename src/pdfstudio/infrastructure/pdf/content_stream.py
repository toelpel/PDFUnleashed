"""Tokenise PDF content streams while keeping exact byte offsets.

Only what targeted text edits need: operands, operators and their positions, so a single
string operand can be spliced without touching any other byte of the stream.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

_WS = b"\x00\t\n\x0c\r "
_DELIM = b"()<>[]{}/%"
_REGULAR = re.compile(rb"[^\x00\t\n\x0c\r ()<>\[\]{}/%]+")
_ESC = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
_INLINE_END = re.compile(rb"[\x00\t\n\x0c\r ]EI(?=[\x00\t\n\x0c\r ]|$)")


class ContentStreamError(ValueError):
    """The stream cannot be tokenised with certainty; callers must refuse to edit."""


@dataclass(slots=True)
class Token:
    kind: str  # "str" | "num" | "name" | "op" | "open" | "close" | "dict"
    value: bytes
    start: int
    end: int


@dataclass(slots=True)
class Operation:
    operator: str
    operands: list[Token] = field(default_factory=list)
    start: int = 0
    end: int = 0


def _literal_string(data: bytes, i: int) -> tuple[bytes, int]:
    out, depth, n = bytearray(), 1, len(data)
    i += 1
    while i < n:
        c = data[i]
        if c == 0x5C:  # backslash
            i += 1
            if i >= n:
                break
            e = data[i]
            if e in _ESC:
                out.append(_ESC[e])
            elif 0x30 <= e <= 0x37:
                j = i
                while j < min(i + 3, n) and 0x30 <= data[j] <= 0x37:
                    j += 1
                out.append(int(data[i:j], 8) & 0xFF)
                i = j
                continue
            elif e == 13:
                if data[i + 1 : i + 2] == b"\n":
                    i += 1
            elif e != 10:
                out.append(e)
        elif c == 0x28:
            depth += 1
            out.append(c)
        elif c == 0x29:
            depth -= 1
            if depth == 0:
                return bytes(out), i + 1
            out.append(c)
        else:
            out.append(c)
        i += 1
    raise ContentStreamError("unterminated string")


def _hex_string(data: bytes, i: int) -> tuple[bytes, int]:
    end = data.find(b">", i)
    if end < 0:
        raise ContentStreamError("unterminated hex string")
    digits = bytes(b for b in data[i + 1 : end] if b not in _WS)
    if len(digits) % 2:
        digits += b"0"
    try:
        return bytes.fromhex(digits.decode("ascii")), end + 1
    except ValueError as exc:
        raise ContentStreamError("bad hex string") from exc


def tokens(data: bytes) -> Iterator[Token]:
    i, n = 0, len(data)
    while i < n:
        c = data[i]
        if c in _WS:
            i += 1
        elif c == 0x25:  # comment
            while i < n and data[i] not in b"\r\n":
                i += 1
        elif c == 0x28:
            value, end = _literal_string(data, i)
            yield Token("str", value, i, end)
            i = end
        elif data[i : i + 2] in (b"<<", b">>"):
            yield Token("dict", data[i : i + 2], i, i + 2)
            i += 2
        elif c == 0x3C:
            value, end = _hex_string(data, i)
            yield Token("str", value, i, end)
            i = end
        elif c in b"[]":
            yield Token("open" if c == 0x5B else "close", data[i : i + 1], i, i + 1)
            i += 1
        elif c == 0x2F:
            m = _REGULAR.match(data, i + 1)
            end = m.end() if m else i + 1
            yield Token("name", data[i + 1 : end], i, end)
            i = end
        elif c in _DELIM:
            raise ContentStreamError(f"unexpected delimiter at {i}")
        else:
            m = _REGULAR.match(data, i)
            word = m.group()
            try:
                float(word)
                kind = "num"
            except ValueError:
                kind = "op"
            yield Token(kind, word, i, m.end())
            i = m.end()
            if kind == "op" and word == b"ID":  # inline image data is opaque
                end = _INLINE_END.search(data, i)
                if not end:
                    raise ContentStreamError("unterminated inline image")
                i = end.end()


_KEYWORD_OPERANDS = (b"true", b"false", b"null")


def operations(data: bytes) -> Iterator[Operation]:
    operands: list[Token] = []
    for tok in tokens(data):
        if tok.kind == "op" and tok.value not in _KEYWORD_OPERANDS:
            start = operands[0].start if operands else tok.start
            yield Operation(tok.value.decode("latin-1"), operands, start, tok.end)
            operands = []
        else:
            operands.append(tok)


def splice(data: bytes, edits: list[tuple[int, int, bytes]]) -> bytes:
    """Replace non-overlapping byte ranges; every other byte stays identical."""
    out, pos = [], 0
    for start, end, new in sorted(edits):
        if start < pos:
            raise ContentStreamError("overlapping edits")
        out += (data[pos:start], new)
        pos = end
    out.append(data[pos:])
    return b"".join(out)
