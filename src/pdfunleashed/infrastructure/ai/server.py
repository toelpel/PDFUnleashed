"""The local models in their own process (ADR-0012): they take a second and up to 2 GB, and the PDF
worker must stay free for showing pages. Started when first needed, at lower priority."""

from __future__ import annotations

import ctypes
from multiprocessing.connection import Connection
from pathlib import Path

from pdfunleashed.infrastructure.pdf.errors import PdfError
from pdfunleashed.infrastructure.worker.protocol import ProtocolError, decode, encode

BELOW_NORMAL = 0x4000


def _write(conn: Connection, rid, writer, args: dict) -> dict:
    """Write an answer, sending each piece as it comes; a «stop» message ends it early."""
    from .running import Stop

    def said(text: str) -> None:
        conn.send_bytes(encode({"id": rid, "progress": text}))

    def stopped() -> bool:
        while conn.poll():
            try:
                header, _ = decode(conn.recv_bytes())
            except ProtocolError:
                continue
            if header.get("op") == "stop":
                return True
        return False

    try:
        text = writer.write(args["system"], args["user"], int(args.get("most", 400)), said, stopped)
    except Stop:
        return {"text": "", "stopped": True}
    return {"text": text, "stopped": False}


def run(conn: Connection) -> None:
    ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), BELOW_NORMAL)
    loaded: dict[str, object] = {}

    def get(kind: str, folder: str):
        from .running import Meanings, Names, Writer

        key = f"{kind}:{folder}"
        if key not in loaded:
            made = {"meaning": Meanings, "personal": Names, "assistant": Writer}[kind]
            loaded[key] = made(Path(folder))
        return loaded[key]

    while True:
        try:
            header, _payload = decode(conn.recv_bytes())
        except EOFError, OSError:
            return  # the UI is gone
        except ProtocolError:
            continue
        reply: dict = {"id": header.get("id"), "ok": True}
        body = b""
        args = header.get("args", {})
        try:
            match header.get("op"):
                case "meanings":
                    vectors = get("meaning", args["folder"]).vectors(args["texts"])
                    reply["result"] = {"count": len(vectors), "width": int(vectors.shape[1])}
                    body = vectors.astype("<f4").tobytes()
                case "names":
                    found = get("personal", args["folder"]).find(args["words"], args["kinds"])
                    reply["result"] = found
                case "write":
                    reply["result"] = _write(
                        conn, header.get("id"), get("assistant", args["folder"]), args
                    )
                case "stop":
                    continue  # came after the answer it was meant for: nothing to stop
                case _:
                    reply |= {"ok": False, "code": "unknown_op", "message": "Unbekannte Anfrage."}
        except (OSError, ValueError, KeyError, ImportError) as exc:
            why = PdfError("ai_missing", "Das KI-Modell ist nicht vollständig. Bitte neu laden.")
            reply |= {"ok": False, "code": why.code, "detail": type(exc).__name__,
                      "message": str(why)}  # fmt: skip
        except Exception as exc:
            why = PdfError("ai", "Das KI-Modell konnte diesen Text nicht lesen.")
            reply |= {"ok": False, "code": why.code, "detail": type(exc).__name__,
                      "message": str(why)}  # fmt: skip
        try:
            conn.send_bytes(encode(reply, body))
        except OSError:
            return
