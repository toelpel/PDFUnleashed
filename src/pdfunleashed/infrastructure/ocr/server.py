"""Text recognition in its own process: it takes seconds and up to 1.3 GB, and the PDF worker
must stay free for showing pages."""

from __future__ import annotations

import ctypes
from multiprocessing.connection import Connection

from pdfunleashed.infrastructure.worker.protocol import ProtocolError, decode, encode

BELOW_NORMAL = 0x4000


def _picture(np, a: dict, payload):
    rgb = np.frombuffer(payload, np.uint8).reshape(a["h"], a["stride"])
    rgb = rgb[:, : a["w"] * 3].reshape(a["h"], a["w"], 3)
    return np.ascontiguousarray(rgb[:, :, ::-1])


def read_codes(picture) -> list[str]:
    """The text of every QR code in a picture."""
    import cv2

    found: list[str] = []
    for detector in (cv2.QRCodeDetectorAruco(), cv2.QRCodeDetector()):
        ok, codes, _points, _straight = detector.detectAndDecodeBytesMulti(picture)
        for code in codes if ok else ():
            try:
                text = bytes(code).decode("utf-8")
            except UnicodeDecodeError:
                text = bytes(code).decode("latin-1")
            if text and text not in found:
                found.append(text)
        if found:
            break
    return found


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

            if header.get("op") == "codes":
                reply["result"] = read_codes(_picture(np, header["args"], payload))
                conn.send_bytes(encode(reply))
                continue
            provider = provider or RapidOcrProvider()
            found = provider.recognize(_picture(np, header["args"], payload))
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
