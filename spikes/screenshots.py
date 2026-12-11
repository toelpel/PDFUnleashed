"""Capture the real application for comparison with docs/design/mockups.

Run: ``uv run python spikes/screenshots.py [outdir]``; set QT_SCALE_FACTOR to test DPI scaling.
"""

from __future__ import annotations

import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import pymupdf
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from pdfunleashed.app import create
from pdfunleashed.ui import dialogs
from pdfunleashed.ui.edit_layer import Ref
from pdfunleashed.ui.home import Recent
from pdfunleashed.ui.theme import ThemeMode

ROOT = Path(__file__).resolve().parent.parent
LOREM = (
    "Gesamtdarstellung des Projektverlaufs, der erreichten Meilensteine, Ergebnisse und "
    "Handlungsempfehlungen für die nächste Projektphase."
)


def demo(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    sh = page.new_shape()
    for y, colour in ((560, (0.75, 0.87, 1)), (620, (0.4, 0.65, 0.96)), (690, (0.03, 0.4, 0.85))):
        sh.draw_polyline(
            [(0, y), (200, y + 50), (420, y - 30), (595, y - 110), (595, 842), (0, 842)]
        )
        sh.finish(fill=colour, color=None)
    sh.draw_rect(pymupdf.Rect(60, 300, 130, 304))
    sh.finish(fill=(0.03, 0.4, 0.85), color=None)
    sh.commit()
    page.insert_text((60, 90), "Muster AG", fontname="hebo", fontsize=16)
    page.insert_text(
        (60, 200), "Projektbericht", fontname="hebo", fontsize=52, color=(0.08, 0.14, 0.24)
    )
    page.insert_text((60, 260), "2025", fontname="hebo", fontsize=52, color=(0.03, 0.4, 0.85))
    page.insert_textbox(pymupdf.Rect(60, 330, 430, 430), LOREM, fontsize=14, fontname="helv")
    for i in range(1, 12):
        p = doc.new_page(width=595, height=842)
        p.insert_text((60, 90), f"{i}. Kapitel", fontname="hebo", fontsize=24)
        p.insert_textbox(pymupdf.Rect(60, 120, 535, 780), (LOREM + "\n\n") * 6, fontsize=12)
    doc.save(path)


def scan(path: Path) -> None:
    import io

    import ocr_benchmark as bench

    doc = pymupdf.open()
    qualities = ("scan_200dpi", "schlecht_150dpi", "sehr_blass_150dpi")
    for i, (lang, quality) in enumerate(zip(("de", "it", "fr"), qualities, strict=True)):
        data = io.BytesIO()
        bench.make_page(bench.TEXTS[lang][0], "tiro", quality, i).save(data, "JPEG", quality=75)
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=data.getvalue())
    doc.save(path)


def smart_edit(win, view, wait, shot, out: Path) -> None:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    win.ribbon.set_tab("edit")
    wait(lambda: view.layer.contents(0) is not None, 5)
    run = next(r for r in view.layer.contents(0)["runs"] if "Meilensteine" in r["text"])
    x0, y0, x1, y1 = view.canvas.page_matrix(0).apply_rect(tuple(run["rect"]))
    QTest.mouseMove(view.canvas.viewport(), QPoint(round((x0 + x1) / 2), round((y0 + y1) / 2)))
    shot("hover-paragraph-light")
    run2 = next(r for r in view.layer.contents(0)["runs"] if "Muster" in r["text"])
    view.layer.edit_section(0, [v + d for v, d in zip(run2["rect"], (-1, -1, 1, 1), strict=True)])
    wait(lambda: view.layer.editor is not None, 5)
    shot("section-short-light")
    view.layer.close_editor(apply=False, force=True)
    from pdfunleashed.ui.page_dialogs import SplitDialog

    dialog = SplitDialog(view, [])
    dialog.mode.setCurrentIndex(dialog.mode.findData("ranges"))
    dialog.ranges.setText("1-5; 8-9")
    dialog.show()
    wait(seconds=2)
    dialog.grab().save(str(out / "dialog-split-light.png"))
    dialog.reject()
    view.layer.edit_paragraph(0, run)
    wait(lambda: view.layer.editor is not None, 5)
    editor = view.layer.editor
    editor.replace_first("Meilensteine", "Meilensteine, der Kosten und Risiken")
    wait(lambda: editor.state == "ok", 10)
    shot("paragraph-light")
    editor.free.click()
    wait(lambda: view.layer.editor is not editor, 10)
    editor = view.layer.editor
    editor.set_text("Ganz neu geschrieben, ohne Rücksicht auf die alten Zeilen. " * 3)
    wait(lambda: editor.state == "ok", 10)
    shot("section-light")
    view.layer.close_editor(apply=False, force=True)
    win.actions_["replace"].trigger()
    view.search.field.setText("Meilensteine")
    view.search.replacement.setText("Etappenziele")
    wait(seconds=1.5)
    shot("replace-light")

    def look() -> None:
        dialog = QApplication.activeModalWidget()
        wait(lambda: dialog.ok.isEnabled() and dialog.preview._picture is not None, 15)
        wait(seconds=0.5)
        dialog.grab().save(str(out / "dialog-replace-light.png"))
        dialog.reject()

    QTimer.singleShot(100, look)
    view.search.every.click()
    view.search.close_search()


def extras(win, view, wait, shot, out: Path, tmp: Path) -> None:
    from pdfunleashed.ui.batch import Batch
    from pdfunleashed.ui.batch_dialog import BatchDialog
    from pdfunleashed.ui.compare_dialog import CompareDialog
    from pdfunleashed.ui.rebuild_dialog import RebuildDialog
    from pdfunleashed.ui.shrink_dialog import ShrinkDialog
    from pdfunleashed.ui.table_dialog import TableDialog

    win.ribbon.set_tab("protect")
    view.change("mark", pages=[[1, [[60, 70, 190, 96]]]])
    wait(seconds=1)
    view.show_page(1)
    shot("protect-light")
    win.ribbon.set_tab("extras")
    changed = tmp / "Projektbericht 2025 neu.pdf"
    with pymupdf.open(tmp / "Projektbericht 2025.pdf") as doc:
        page = doc[1]
        page.add_redact_annot(page.search_for("Meilensteine")[0], "Etappenziele", fontsize=10)
        page.apply_redactions()
        page.draw_rect((60, 600, 535, 780), fill=(1, 1, 1), color=None)
        for r, row in enumerate(
            (("Position", "Betrag"), ("Konzept", "1200.00"), ("Test", "340.00"))
        ):
            for c, text in enumerate(row):
                page.draw_rect((60 + 160 * c, 620 + 24 * r, 220 + 160 * c, 644 + 24 * r))
                page.insert_text((66 + 160 * c, 636 + 24 * r), text, fontsize=11)
        doc.save(changed)
    win.open_path(changed)
    wait(lambda: len(win.views()) == 2, 10)
    new = win.current_view()
    wait(seconds=1)
    dialogs_ = {
        "compare": lambda: CompareDialog(win, view, new),
        "table": lambda: TableDialog(win, new, 1, [55, 612, 390, 700]),
        "shrink": lambda: ShrinkDialog(new),
        "rebuild": lambda: RebuildDialog(new),
        "batch": lambda: BatchDialog(
            win, Batch(win._worker, win._recogniser, win.store), [view.path, changed]
        ),
    }
    for name, make in dialogs_.items():
        dialog = make()
        dialog.show()
        wait(seconds=3)
        dialog.grab().save(str(out / f"dialog-{name}-light.png"))
        dialog.reject()
        wait()
    win.close_tab(win.tabs.currentIndex())
    view.state["dirty"] = False


def night(win, view, wait, shot, out: Path, tmp: Path) -> None:
    """What came with the night of 11 December."""
    sys.path[:0] = [str(ROOT / "tests" / d) for d in ("ui", "unit", "integration")]
    from test_qr_bill import payload
    from test_scan_clean import scan

    from pdfunleashed.ui.clean_dialog import CleanDialog
    from pdfunleashed.ui.codes_dialog import CodesDialog
    from pdfunleashed.ui.help_dialog import HelpDialog
    from pdfunleashed.ui.printing import PrintDialog
    from pdfunleashed.ui.rename_dialog import RenameDialog

    class Silent:
        def status(self):
            return False, 34, 15

        def __getattr__(self, _name):
            return lambda *_a: None

    def show(name, dialog, seconds=2.0, before=lambda d: None):
        dialog.show()
        before(dialog)
        wait(seconds=seconds)
        dialog.grab().save(str(out / f"dialog-{name}-light.png"))
        dialog.reject()
        wait()

    path = view.path  # afresh: without what the other pictures left on it
    view.state["dirty"] = False
    win.close_tab(win.tabs.currentIndex())
    win.open_path(path)
    wait(lambda: win.current_view() and win.current_view().path == path, 10)
    view = win.current_view()
    win.ribbon.set_tab("view")
    win.message.hide()
    view.show_page(1)
    wait(seconds=1)
    win.speech._make = Silent
    win.actions_["read_aloud"].trigger()
    wait(seconds=1)
    shot("read-aloud-light")
    win.speech.stop()
    bar = view.canvas.set_colours
    bar("sepia")
    shot("sepia-light")
    bar("night")
    win._set_theme(ThemeMode.DARK)
    shot("night-dark")
    win._set_theme(ThemeMode.LIGHT)
    bar("normal")
    view.canvas.set_spread("pair")
    view.canvas.set_fit("page")
    shot("spread-light")
    view.canvas.set_spread("")
    show("help", HelpDialog(win, win.actions_), 0.5)
    show("print", PrintDialog(view), 3, lambda d: d.layout_.setCurrentIndex(2))
    show("booklet", PrintDialog(view), 3, lambda d: d.layout_.setCurrentIndex(5))
    names = ["2025-03-14 Projektbericht Muster AG", "Projektbericht Muster AG 2025-03-14"]
    show("rename", RenameDialog(view, names), 0.5)
    show("qr", CodesDialog(win, [(1, payload(), "")]), 0.5)
    doc = pymupdf.open()
    for picture in (scan(2), scan(empty=True), scan(paper=220), scan()):
        p = doc.new_page()
        p.insert_image(p.rect, stream=picture, keep_proportion=False)
    doc.save(tmp / "Scan.pdf")
    doc.close()
    win.open_path(tmp / "Scan.pdf")
    wait(lambda: win.current_view().path.name == "Scan.pdf", 10)
    wait(seconds=1)
    found = [
        {"scan": True, "blank": n == 1, "angle": [2.0, 0, 0, 0][n], "grey": n == 2}
        for n in range(4)
    ]
    show("clean", CleanDialog(win.current_view(), found), 2)
    win.close_tab(win.tabs.currentIndex())

    form = pymupdf.open()
    p = form.new_page()
    p.insert_text((70, 90), "Anmeldung", fontsize=24, fontname="hebo")
    for n, text in enumerate(
        ("Ich nehme am Kurs teil", "Ich brauche einen Parkplatz", "Ich komme mit dem Zug",
         "Vegetarisches Essen")
    ):  # fmt: skip
        p.draw_rect((70, 130 + 34 * n, 84, 144 + 34 * n))
        p.insert_text((96, 142 + 34 * n), text, fontsize=13)
    p.insert_text((70, 320), "Ort, Datum:", fontsize=13)
    p.draw_line((150, 324), (330, 324))
    form.embfile_add("Wegbeschreibung.pdf", b"x" * 48_000)
    form.embfile_add("Kursplan.xlsx", b"x" * 12_000)
    form.save(tmp / "Anmeldung.pdf")
    win.open_path(tmp / "Anmeldung.pdf")
    wait(lambda: win.current_view().path.name == "Anmeldung.pdf", 10)
    view = win.current_view()
    win.ribbon.set_tab("edit")
    view.canvas.set_fit("width")
    view.side.select(3)
    wait(seconds=1)
    for kind, x, y in (("check", 77, 137), ("check", 77, 171), ("cross", 77, 205),
                       ("date", 156, 314)):  # fmt: skip
        win._use_tick(kind)
        spot = view.canvas.page_matrix(0).apply(x, y)
        QTest.mouseClick(
            view.canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(*map(round, spot))
        )
        wait(seconds=0.8)
    shot("tick-light")
    win._base_tool()
    view.state["dirty"] = False
    win.close_tab(win.tabs.currentIndex())


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "design" / "screenshots"
    out.mkdir(parents=True, exist_ok=True)

    def wait(cond=lambda: False, seconds=0.4):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end and not cond():
            app.processEvents()
            time.sleep(0.005)

    def shot(name: str) -> None:
        wait(seconds=0.5)
        win.grab().save(str(out / f"{name}.png"))

    with tempfile.TemporaryDirectory() as tmp:
        app, win = create(sys.argv[:1], Path(tmp) / "data", ThemeMode.LIGHT)
        pdf, second = Path(tmp) / "Projektbericht 2025.pdf", Path(tmp) / "Vertrag.pdf"
        demo(pdf)
        demo(second)
        bad = Path(tmp) / "Defekt.pdf"
        bad.write_bytes(b"kein PDF")
        win.show()
        shot("empty-light")
        for n, path in enumerate((pdf, second), 1):
            win.open_path(path)
            wait(lambda n=n: len(win.views()) == n, 10)
        win.tabs.setCurrentIndex(0)
        view = win.current_view()
        canvas = view.canvas
        wait(lambda: canvas._rendered_once, 10)
        wait(seconds=1)
        shot("viewer-light")
        win.ribbon.set_tab("edit")
        view.edit(0, "add", {"objects": [
            {"type": "rect", "box": [60, 450, 330, 520], "stroke": "#0757BA", "fill": "#DCEBFF"},
            {"type": "text", "box": [75, 470, 320, 500], "text": "Entwurf zur Freigabe",
             "size": 18, "bold": True},
        ]})  # fmt: skip
        wait(lambda: not view.busy and not view._edits, 10)
        wait(lambda: canvas.layer.contents(0) is not None, 5)
        canvas.set_zoom(0.9)
        canvas.layer.select([Ref(0, "object", canvas.layer.contents(0)["objects"][1]["id"])])
        shot("edit-light")
        win.ribbon.set_tab("comment")
        shot("comment-light")
        win.actions_["undo"].trigger()
        wait(lambda: not view.busy, 5)
        smart_edit(win, view, wait, shot, out)
        win.ribbon.set_tab("start")
        win.actions_["find"].trigger()
        view.search.field.setText("meilensteine")
        wait(seconds=1.5)
        shot("search-light")
        view.search.close_search()
        view.side._outline_tab.click()
        shot("outline-light")
        view.side._pages_tab.click()
        win.actions_["organize"].trigger()
        view.grid.select_pages([2, 3])
        win.actions_["rotate_right"].trigger()
        wait(lambda: not view.busy, 5)
        view.grid._drop_at = 6
        wait(seconds=1)
        shot("organizer-light")
        win._themes.set_mode(ThemeMode.DARK)
        shot("organizer-dark")
        win.actions_["organize"].trigger()
        win.open_path(bad)
        wait(win.message.isVisible, 10)
        shot("viewer-error-dark")
        win.message.hide()
        shot("viewer-dark")
        for _ in range(2):
            win.current_view().state["dirty"] = False
            win.close_tab(0)
        # No real user paths in published pictures.
        win.empty.set_recent(
            [
                Recent(Path("C:/Dokumente") / p.name, datetime(2026, 1, 5, 14, 28))
                for p in (second, pdf)
            ]
        )
        shot("home-dark")
        win._themes.set_mode(ThemeMode.LIGHT)
        shot("home-light")
        scanned = Path(tmp) / "Gescannter Brief.pdf"
        scan(scanned)
        win.open_path(scanned)
        wait(lambda: win.current_view() is not None and win.message.isVisible(), 15)
        shot("scan-offer-light")
        view = win.current_view()
        win.actions_["ocr_all"].trigger()
        wait(lambda: not view.recognition.running, 120)
        shot("ocr-review-light")
        win._themes.set_mode(ThemeMode.DARK)
        shot("ocr-review-dark")
        win._themes.set_mode(ThemeMode.LIGHT)
        view.review.accepted.emit()
        wait(lambda: not view.busy and not view.reviewing, 20)
        win.ribbon.set_tab("edit")
        wait(lambda: view.layer.contents(0) is not None, 5)
        view.canvas.set_zoom(1.3)
        win.message.hide()
        view.show_page(0)
        wait(seconds=0.5)
        run = view.layer.contents(0)["runs"][2]
        x0, y0, x1, y1 = run["rect"]
        spot = view.canvas.page_matrix(0).apply((x0 + x1) / 2, (y0 + y1) / 2)
        QTest.mouseClick(
            view.canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(*map(round, spot))
        )
        editor = view.layer.editor
        editor.field.setText(run["text"].replace(run["text"].split()[0], "Guten Tag", 1))
        editor._typed()
        wait(lambda: editor.state == "ok", 10)
        editor.field.home(False)
        shot("scan-edit-light")
        view.layer.close_editor(apply=False, force=True)
        view.state["dirty"] = False
        win.close_tab(0)
        wait()
        win.open_path(pdf)
        wait(lambda: win.current_view() is not None, 10)
        extras(win, win.current_view(), wait, shot, out, Path(tmp))
        night(win, win.current_view(), wait, shot, out, Path(tmp))
        win.resize(640, 480)
        wait(seconds=1)
        shot("viewer-minimum-light")
        win.actions_["organize"].trigger()
        wait(seconds=1)
        shot("organizer-minimum-light")
        dialog = dialogs.BlankPageDialog(win, (595, 842))
        dialog.show()
        wait()
        dialog.grab().save(str(out / "dialog-blank-light.png"))
        dialog.close()
        win.current_view().state["dirty"] = False
        win.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
