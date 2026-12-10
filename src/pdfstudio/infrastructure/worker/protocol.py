"""Versioned worker messages: a JSON header plus an optional binary payload. No pickle."""

from __future__ import annotations

import json
import struct

VERSION = 1
MAX_PAYLOAD = 256 * 2**20
_LEN = struct.Struct("<I")


class ProtocolError(ValueError):
    pass


def encode(header: dict, payload: bytes | memoryview = b"") -> bytes:
    body = json.dumps({"v": VERSION, **header}, ensure_ascii=False).encode()
    return b"".join((_LEN.pack(len(body)), body, payload))


def decode(data: bytes) -> tuple[dict, memoryview]:
    if len(data) < _LEN.size or len(data) > MAX_PAYLOAD:
        raise ProtocolError("bad message size")
    (n,) = _LEN.unpack_from(data)
    view = memoryview(data)
    if n > len(data) - _LEN.size:
        raise ProtocolError("truncated header")
    try:
        header = json.loads(bytes(view[_LEN.size : _LEN.size + n]))
    except ValueError as exc:
        raise ProtocolError("header is not JSON") from exc
    if not isinstance(header, dict) or header.get("v") != VERSION:
        raise ProtocolError("unsupported protocol version")
    return header, view[_LEN.size + n :]
