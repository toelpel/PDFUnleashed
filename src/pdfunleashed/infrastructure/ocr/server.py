"""Text recognition in its own process: it takes seconds and up to 1.3 GB, and the PDF worker
must stay free for showing pages."""

from __future__ import annotations

import ctypes
from multiprocessing.connection import Connection

from pdfunleashed.infrastructure.worker.protocol import ProtocolError, decode, encode

BELOW_NORMAL = 0x4000


def run(conn: Connection) -> None:
    kernel = ctypes.windll.kernel32
    kernel.SetPriorityClass(ctypes.c_void_p(-1), BELOW_NORMAL)  # -1: this process
    provider = None
    while True:
        try:
            header, payload = decode(conn.recv_bytes())
        except EOFError, OSError:
            return  # the UI is gone
        except ProtocolError:
            continue
        reply: dict = {"id": header.get("id"), "ok": True}
        from .provider import OcrUnavailable, RapidOcrProvider

        try:
            import numpy as np

            provider = provider or RapidOcrProvider()
            a = header["args"]
            rgb = np.frombuffer(payload, np.uint8).reshape(a["h"], a["stride"])
            rgb = rgb[:, : a["w"] * 3].reshape(a["h"], a["w"], 3)
            found = provider.recognize(np.ascontiguousarray(rgb[:, :, ::-1]))
            reply["result"] = {"words": found.words, "turn": found.turn, "model": found.model}
        except OcrUnavailable as exc:
            reply |= {"ok": False, "code": "ocr_missing", "message": str(exc)}
        except ImportError:
            reply |= {"ok": False, "code": "ocr_missing",
                      "message": "Die Texterkennung ist nicht installiert."}  # fmt: skip
        except Exception as exc:
            reply |= {"ok": False, "code": "ocr", "detail": type(exc).__name__,
                      "message": "Der Text dieser Seite konnte nicht erkannt werden."}  # fmt: skip
        try:
            conn.send_bytes(encode(reply))
        except OSError:
            return
