"""Self-test of an installed or packaged build: ``PDFUnleashed.exe --smoke-test OUTDIR``.

Runs the real window, worker and OCR with Python-level network access blocked and writes
``smoke.json`` plus a screenshot. Exit code 0 only if every check passes.
"""

from __future__ import annotations

import json
import os
import platform
import sys
import time
import traceback
from pathlib import Path

network: list[str] = []


def _block_network(event: str, _args) -> None:
    if event in ("socket.connect", "socket.getaddrinfo"):
        network.append(event)
        raise PermissionError("network blocked by smoke test")


def _sample(path: Path) -> None:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 120), "Smoke Test 2025", fontname="hebo", fontsize=32)
    page.insert_text((72, 170), "Zürich, Grösse, Übersicht: CHF 1'250.00", fontsize=16)
    doc.save(path)


def run(out: Path) -> int:
    sys.addaudithook(_block_network)
    out.mkdir(parents=True, exist_ok=True)
    checks: dict[str, bool] = {}
    info: dict = {
        "os": platform.platform(),
        "python": platform.python_version(),
        "frozen": bool(getattr(sys, "frozen", False)),
    }
    try:
        _run_checks(out, checks, info)
    except Exception:  # the report must be written whatever happens
        checks["no_exception"] = False
        info["error"] = traceback.format_exc()
    checks["no_network"] = not network
    ok = all(checks.values())
    report = {"ok": ok, "checks": checks, **info}
    (out / "smoke.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), "utf-8")
    return 0 if ok else 1


def _run_checks(out: Path, checks: dict, info: dict) -> None:
    from pdfunleashed.app import create

    pdf = out / "Übung mit Leerzeichen.pdf"
    _sample(pdf)
    start = time.perf_counter()
    app, window = create(sys.argv[:1], out / "data")

    def wait(condition, seconds: float = 20) -> bool:
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            app.processEvents()
            if condition():
                return True
            time.sleep(0.005)
        return False

    window.show()
    window.open_path(pdf)
    checks["opens_pdf"] = wait(lambda: window.current_view() is not None)
    canvas = window.current_view().canvas
    checks["renders"] = wait(lambda: canvas._rendered_once)
    info["first_page_s"] = round(time.perf_counter() - start, 2)
    checks["reads_text"] = wait(lambda: canvas._pages[0].text is not None)
    canvas._select((0, 0), (0, 15))
    checks["selects_text"] = canvas.selected_text() == "Smoke Test 2025"
    checks["pages_icons_loaded"] = not window.actions_["open"].icon().pixmap(24, 24).isNull()
    wait(lambda: False, 0.3)
    checks["screenshot"] = window.grab().save(str(out / "smoke.png"))

    worker, pid = window._worker, window._worker.pid
    checks["worker_is_separate"] = pid not in (None, os.getpid())
    worker._process.kill()
    checks["worker_restarts"] = wait(lambda: worker.pid != pid)
    canvas._rendered_once = False
    checks["recovers_after_crash"] = wait(lambda: canvas._rendered_once)

    view = window.current_view()
    original = pdf.read_bytes()
    view.change("rotate", pages=[0], degrees=90)
    checks["changes"] = wait(lambda: view.state["dirty"] and not view.busy)
    view.change("undo")
    checks["undoes"] = wait(lambda: not view.state["dirty"] and not view.busy)
    view.change("duplicate", pages=[0])
    wait(lambda: not view.busy)
    checks["original_untouched_until_saved"] = pdf.read_bytes() == original
    window.save(view)
    checks["saves"] = wait(lambda: not view.busy and not view.state["dirty"])

    import pymupdf

    checks["saved_file_is_right"] = pymupdf.open(pdf).page_count == 2

    from pdfunleashed.infrastructure.ocr.provider import RapidOcrProvider

    t = time.perf_counter()
    import numpy as np

    pix = pymupdf.open(pdf)[0].get_pixmap(dpi=200)
    image = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3)[:, :, ::-1]
    text = " ".join(RapidOcrProvider().recognize(image.copy()).text.split())
    info["ocr_s"], info["ocr_text"] = round(time.perf_counter() - t, 2), text
    checks["ocr_offline"] = "Smoke Test 2025" in text and "Zürich" in text
    window.close()
