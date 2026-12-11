"""Fetching a file from the web with what Windows brings along (WinHTTP).

Used for updates only (ADR-0009). WinHTTP rather than Python's own client because it knows the
certificates and the proxy Windows is set up with. Sends no cookies and nothing about the user.
"""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from ctypes import wintypes
from urllib.parse import urljoin, urlsplit

AGENT = "PDFUnleashed"
MAX_REDIRECTS = 5
_AUTOMATIC_PROXY, _SECURE = 4, 0x00800000
_DISABLE_FEATURE, _NO_COOKIES_OR_REDIRECTS = 63, 0x1 | 0x2
_STATUS, _LOCATION, _AS_NUMBER = 19, 33, 0x20000000

_http = ctypes.WinDLL("winhttp", use_last_error=True)
_P, _S, _D, _B = wintypes.LPVOID, wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL
for _name, _result, _types in (
    ("Open", _P, (_S, _D, _S, _S, _D)),
    ("Connect", _P, (_P, _S, wintypes.WORD, _D)),
    ("OpenRequest", _P, (_P, _S, _S, _S, _S, _P, _D)),
    ("SetOption", _B, (_P, _D, _P, _D)),
    ("SetTimeouts", _B, (_P, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)),
    ("SendRequest", _B, (_P, _S, _D, _P, _D, _D, ctypes.c_size_t)),
    ("ReceiveResponse", _B, (_P, _P)),
    ("QueryHeaders", _B, (_P, _D, _S, _P, _P, _P)),
    ("ReadData", _B, (_P, _P, _D, _P)),
    ("CloseHandle", _B, (_P,)),
):
    _f = getattr(_http, f"WinHttp{_name}")
    _f.restype, _f.argtypes = _result, _types


def _check(result):
    if not result:
        raise OSError(f"WinHTTP error {ctypes.get_last_error()}")
    return result


def fetch(
    url: str, take: Callable[[bytes], None], *, limit: int,
    allowed: Callable[[str, str], bool],
) -> None:  # fmt: skip
    """Pass the file to ``take`` in pieces. ``allowed(scheme, host)`` is asked about every hop.

    Raises OSError if it cannot be had, or is larger than ``limit`` bytes.
    """
    for _ in range(MAX_REDIRECTS + 1):
        parts = urlsplit(url)
        if not allowed(parts.scheme, (parts.hostname or "").lower()):
            raise PermissionError(f"not allowed: {parts.hostname}")
        target = _get(url, take, limit)
        if target is None:
            return
        url = urljoin(url, target)
    raise OSError("too many redirects")


def _get(url: str, take: Callable[[bytes], None], limit: int) -> str | None:
    """One request. Where it redirects to, or None once the content has been taken."""
    parts = urlsplit(url)
    secure = parts.scheme == "https"
    port = parts.port or (443 if secure else 80)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    handles: list[int] = []

    def keep(handle: int) -> int:
        handles.append(_check(handle))
        return handle

    try:
        web = keep(_http.WinHttpOpen(AGENT, _AUTOMATIC_PROXY, None, None, 0))
        _check(_http.WinHttpSetTimeouts(web, 15000, 15000, 15000, 30000))
        host = keep(_http.WinHttpConnect(web, parts.hostname, port, 0))
        flags = _SECURE if secure else 0
        request = keep(_http.WinHttpOpenRequest(host, "GET", path, None, None, None, flags))
        feature = wintypes.DWORD(_NO_COOKIES_OR_REDIRECTS)
        _check(_http.WinHttpSetOption(request, _DISABLE_FEATURE, ctypes.byref(feature), 4))
        _check(_http.WinHttpSendRequest(request, None, 0, None, 0, 0, 0))
        _check(_http.WinHttpReceiveResponse(request, None))
        status, size = wintypes.DWORD(), wintypes.DWORD(4)
        _check(_http.WinHttpQueryHeaders(
            request, _STATUS | _AS_NUMBER, None, ctypes.byref(status), ctypes.byref(size), None
        ))  # fmt: skip
        if status.value in (301, 302, 303, 307, 308):
            text = ctypes.create_unicode_buffer(8192)
            size = wintypes.DWORD(ctypes.sizeof(text))
            _check(_http.WinHttpQueryHeaders(
                request, _LOCATION, None, text, ctypes.byref(size), None
            ))  # fmt: skip
            return text.value
        if status.value != 200:
            raise OSError(f"HTTP status {status.value}")
        buffer, read, total = ctypes.create_string_buffer(1 << 16), wintypes.DWORD(), 0
        while True:
            _check(_http.WinHttpReadData(request, buffer, len(buffer), ctypes.byref(read)))
            if not read.value:
                return None
            total += read.value
            if total > limit:
                raise OSError("larger than expected")
            take(ctypes.string_at(buffer, read.value))
    finally:
        for handle in reversed(handles):
            _http.WinHttpCloseHandle(handle)
