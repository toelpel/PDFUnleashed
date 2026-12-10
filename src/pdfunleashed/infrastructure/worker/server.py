"""Worker process entry point: owns every native document handle, strictly sequential."""

from __future__ import annotations

from multiprocessing.connection import Connection

from .protocol import ProtocolError, decode, encode


def run(conn: Connection) -> None:
    from pdfunleashed.infrastructure.pdf.engine import PdfEngine
    from pdfunleashed.infrastructure.pdf.errors import PdfError

    engine = PdfEngine()
    while True:
        try:
            header, _ = decode(conn.recv_bytes())
        except EOFError, OSError:
            return  # the UI is gone
        except ProtocolError:
            continue
        rid, op, args = header.get("id"), header.get("op"), header.get("args", {})
        reply, payload = {"id": rid, "ok": True}, b""
        try:
            match op:
                case "open":
                    reply["result"] = engine.open(**args)
                case "close":
                    engine.close(**args)
                case "render":
                    reply["result"], payload = engine.render(**args)
                case "ocr_image":
                    reply["result"], payload = engine.ocr_image(**args)
                case "preview":
                    reply["result"], payload = engine.preview(**args)
                case "text":
                    reply["result"] = engine.reading(**args)
                case (
                    "contents" | "inspect" | "save" | "change" | "outline" | "search"
                    | "extract" | "create" | "merge" | "export_image" | "export_text" | "margins"
                    | "looks_scanned"
                ):  # fmt: skip
                    reply["result"] = getattr(engine, op)(**args)
                case _:
                    raise PdfError("unknown_op", "Unbekannte Anfrage.")
        except PdfError as exc:
            reply = {"id": rid, "ok": False, "code": exc.code, "message": str(exc)}
        except Exception as exc:  # never let one page take the worker down
            reply = {"id": rid, "ok": False, "code": "internal",
                     "message": "Interner Fehler bei der PDF-Verarbeitung.",
                     "detail": type(exc).__name__}  # fmt: skip
        try:
            conn.send_bytes(encode(reply, payload))
        except OSError:
            return
