"""Worker process entry point: owns every native document handle, strictly sequential."""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from multiprocessing.connection import Connection

from .protocol import ProtocolError, decode, encode


def _reporter(conn: Connection, rid) -> Callable[[int], None]:
    """Tells the UI now and then how far a long request is, which also shows that it is alive."""
    last = time.monotonic()

    def report(done: int) -> None:
        nonlocal last
        if time.monotonic() - last > 0.2:
            last = time.monotonic()
            with contextlib.suppress(OSError):
                conn.send_bytes(encode({"id": rid, "progress": done}))

    return report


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
        engine.progress = _reporter(conn, rid)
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
                case "optimise_look":
                    reply["result"], payload = engine.optimise_look(**args)
                case "rebuild_look":
                    reply["result"], payload = engine.rebuild_look(**args)
                case "text":
                    reply["result"] = engine.reading(**args)
                case (
                    "contents" | "attachments" | "attachment_save" | "inspect" | "rename" | "names" | "save" | "change" | "outline" | "search"
                    | "extract" | "create" | "merge" | "export_image" | "export_text" | "export_word" | "margins"
                    | "qr_room" | "share_check" | "accessibility" | "clean_copy" | "e_invoice" | "sign" | "page_words" | "spans_found"
                    | "passages" | "archive" | "archive_copy"
                    | "looks_scanned" | "corners" | "scales" | "search_file" | "signatures"
                    | "paragraph" | "section" | "tilt"
                    | "hits" | "sensitive" | "redaction" | "redact"
                    | "properties" | "protect" | "optimise" | "optimise_save"
                    | "optimise_drop" | "compare" | "compare_pair" | "table"
                    | "rebuild" | "headings" | "scan_check" | "comments" | "rebuild_save" | "rebuild_drop"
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
