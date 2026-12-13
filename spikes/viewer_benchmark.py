"""First page, UI responsiveness and IPC throughput (PRD 9). Writes artifacts/viewer.json."""

import json
import statistics
import sys
import time
from pathlib import Path

import pymupdf

from pdfunleashed.app import create
from pdfunleashed.ui.theme import ThemeMode

ROOT = Path(__file__).resolve().parent.parent


def big_document(path: Path, pages: int) -> None:
    if path.exists():
        return
    import os

    doc = pymupdf.open()
    para = "Der Ausbau erneuerbarer Energien ist ein zentraler Baustein. " * 45
    for i in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_textbox(pymupdf.Rect(50, 50, 545, 500), f"Seite {i + 1}\n{para}", fontsize=10)
        # incompressible image: ~200 kB a page
        pix = pymupdf.Pixmap(pymupdf.csRGB, 260, 260, os.urandom(260 * 260 * 3), False)
        page.insert_image(pymupdf.Rect(50, 520, 350, 820), pixmap=pix)
    doc.save(path)


def _sharp(canvas) -> bool:
    """Every tile of the pages in view is rendered at the current zoom."""
    return all(
        canvas._cache.get(key) is not None
        for n in canvas._visible()
        for key, _, _ in canvas._tiles(n)
    )


def main() -> int:
    out = ROOT / "artifacts"
    out.mkdir(exist_ok=True)
    report = {}
    app, win = create(sys.argv[:1], out / "bench_data", ThemeMode.LIGHT)
    win.resize(1400, 1000)
    win.show()

    def spin(cond=lambda: False, seconds=20.0, gaps=None):
        end = last = time.perf_counter()
        end += seconds
        while time.perf_counter() < end and not cond():
            app.processEvents()
            now = time.perf_counter()
            if gaps is not None:
                gaps.append((now - last) * 1000)
            time.sleep(0.001)
            last = time.perf_counter()

    spin(seconds=1.5)  # let the worker start, as it would while the user picks a file
    for pages in (50, 1000):
        pdf = out / f"bench_{pages}.pdf"
        big_document(pdf, pages)
        t = time.perf_counter()
        n = len(win.views())
        win.open_path(pdf)
        spin(lambda n=n: len(win.views()) > n)
        canvas = win.current_view().canvas
        spin(lambda c=canvas: c._rendered_once)
        first = time.perf_counter() - t
        gaps, v = [], canvas.verticalScrollBar()
        for i in range(120):  # fling through the document
            v.setValue(round(v.maximum() * i / 120))
            spin(seconds=0.016, gaps=gaps)
        t = time.perf_counter()  # how long until the page where the fling stopped is sharp
        spin(lambda c=canvas: _sharp(c), 60, gaps)
        settle = time.perf_counter() - t
        for z in (0.5, 1.0, 2.0, 4.0, 1.5):
            canvas.set_zoom(z)
            spin(seconds=0.4, gaps=gaps)
        gaps.sort()
        report[f"{pages}_pages"] = {
            "mb": round(pdf.stat().st_size / 2**20),
            "first_page_s": round(first, 2),
            "sharp_after_fling_s": round(settle, 2),
            "ui_block_ms_p95": round(gaps[int(len(gaps) * 0.95)], 1),
            "ui_block_ms_max": round(gaps[-1], 1),
            "tile_cache_mb": round(canvas._cache.bytes / 2**20),
        }
    view = win.current_view()  # the 1000-page document
    for name in ("thumbs", "grid"):  # what each scroll step of a page list costs
        pages = getattr(view, name)
        t = time.perf_counter()
        for _ in range(20):
            pages._visible_rows()
        report[f"{name}_visible_rows_ms"] = round((time.perf_counter() - t) / 20 * 1000, 2)
    report["search_1000_pages_s"] = {}
    words = {"rare": "Seite 500", "rare_again": "Seite 500", "rare_other": "Seite 77",
             "everywhere": "Ausbau", "everywhere_again": "Ausbau"}  # fmt: skip
    for run, word in words.items():  # the first run reads every page
        bar = view.search
        bar.open_search()
        bar.field.setText(word)
        gaps, t = [], time.perf_counter()
        bar.restart()
        spin(lambda b=bar: b._next_page >= view.canvas.page_count and not win._worker._queue
             and win._worker._current is None, 300, gaps)  # fmt: skip
        report["search_1000_pages_s"][run] = round(time.perf_counter() - t, 2)
        report["search_1000_pages_s"][run + "_ui_block_ms_max"] = round(max(gaps))
        bar.close_search()
    ops = {
        "move": {"pages": [0], "before": 500},
        "rotate": {"pages": list(range(1000)), "degrees": 90},
        "duplicate": {"pages": [3]},
        "delete": {"pages": [10, 20]},
        "undo": {},
        "redo": {},
    }
    report["ops_1000_pages_s"] = {}
    for kind, args in ops.items():
        gaps, t = [], time.perf_counter()
        view.change(kind, **args)
        spin(lambda: not view.busy, 120, gaps)
        spin(seconds=0.3, gaps=gaps)
        report["ops_1000_pages_s"][kind] = round(time.perf_counter() - t - 0.3, 2)
        report["ops_1000_pages_s"][kind + "_ui_block_ms_max"] = round(max(gaps))
    t = time.perf_counter()
    view.save(out / "bench_saved.pdf", overwrite=True, then=None)
    spin(lambda: not view.busy, 300)
    report["save_1000_pages_s"] = round(time.perf_counter() - t, 1)
    report["saved"] = not view.state["dirty"]
    (out / "bench_saved.pdf").unlink(missing_ok=True)
    times = []
    for _ in range(20):
        done = []
        t = time.perf_counter()
        win._worker.request(
            "render",
            {"session": win.current_view().session, "page": 0, "scale": 3.0},
            lambda info, data, done=done: done.append(len(data)),
        )
        spin(lambda done=done: bool(done))
        times.append((time.perf_counter() - t) * 1000)
    report["ipc"] = {
        "payload_mb": round(done[0] / 2**20, 1),
        "render_plus_transfer_ms_median": round(statistics.median(times), 1),
    }
    local = pymupdf.open(out / "bench_1000.pdf")[0].get_displaylist()
    times = []
    for _ in range(20):
        t = time.perf_counter()
        local.get_pixmap(matrix=pymupdf.Matrix(3, 3), alpha=False)
        times.append((time.perf_counter() - t) * 1000)
    report["ipc"]["render_only_ms_median"] = round(statistics.median(times), 1)
    win.close()
    print(json.dumps(report, indent=1))
    (out / "viewer.json").write_text(json.dumps(report, indent=1), "utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
