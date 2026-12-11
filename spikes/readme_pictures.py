"""The pictures of the README: the real application with an invented document.

Run: ``uv run --all-extras python spikes/readme_pictures.py [outdir]``
"""

from __future__ import annotations

import io
import math
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import pymupdf

from pdfunleashed.app import create
from pdfunleashed.ui.home import Recent
from pdfunleashed.ui.theme import ThemeMode

ROOT = Path(__file__).resolve().parent.parent
FONTS = Path(os.environ["SYSTEMROOT"]) / "Fonts"
INK, GREY, BLUE = (0.08, 0.14, 0.24), (0.35, 0.4, 0.48), (0.03, 0.4, 0.85)

INTRO = (
    "Drei Tage auf ruhigen Nebenstrassen durch das Emmental: sanfte Hügel, alte Bauernhöfe und "
    "jeden Abend ein gutes Essen. Die Etappen sind kurz genug für eine Badepause und lang genug, "
    "um am Abend müde zu sein."
)
TEXT = (
    "Wir starten am Morgen beim Bahnhof und folgen zuerst dem Fluss. Nach der Kaffeepause steigt "
    "der Weg gemächlich an, bis sich der Blick auf die Alpen öffnet. Am Nachmittag geht es durch "
    "schattige Wälder hinunter ins nächste Dorf, wo das Gepäck schon wartet."
)
PAGES = (
    ("Etappe 1", "Burgdorf – Sumiswald", "28 km"), ("Etappe 2", "Sumiswald – Langnau", "34 km"),
    ("Etappe 3", "Langnau – Thun", "41 km"), ("Packliste", "Was mitkommt", "8 kg"),
    ("Anmeldung", "Wer dabei ist", "12 Plätze"),
)  # fmt: skip


def landscape(page, box, seed: int) -> None:
    """Hills, drawn."""
    x0, y0, x1, y1 = box
    sh = page.new_shape()
    for i in range(24):
        t = i / 24
        y = y0 + (y1 - y0) * t
        sh.draw_rect((x0, y, x1, y + (y1 - y0) / 24 + 0.5))
        sky = (0.55 + 0.42 * t, 0.78 + 0.14 * t, 0.97 - 0.12 * t)
        sh.finish(fill=sky, color=sky)
    sh.draw_circle((x0 + (x1 - x0) * (0.22 + 0.13 * (seed % 5)), y0 + (y1 - y0) * 0.36), 24)
    sh.finish(fill=(1, 0.95, 0.75), color=None)
    colours = ((0.62, 0.74, 0.82), (0.45, 0.66, 0.62), (0.3, 0.57, 0.42), (0.18, 0.44, 0.3))
    for n, colour in enumerate(colours):
        base, height = y0 + (y1 - y0) * (0.5 + 0.14 * n), (y1 - y0) * (0.2 - 0.03 * n)
        ridge = [
            (
                x0 + (x1 - x0) * i / 60,
                base
                - height * 0.5 * math.sin(i / (9 + 2 * n) + seed * 1.7 + n * 2.1)
                - height * 0.3 * math.sin(i / (3.7 + n) + seed + n),
            )
            for i in range(61)
        ]
        sh.draw_polyline([(x0, y1), *ridge, (x1, y1)])
        sh.finish(fill=colour, color=None, closePath=True)
    sh.commit()


def brochure(path: Path) -> None:
    doc = pymupdf.open()

    def new():
        page = doc.new_page(width=595, height=842)
        for name, file in (("ui", "segoeui"), ("bold", "segoeuib"), ("light", "segoeuil")):
            page.insert_font(fontname=name, fontfile=str(FONTS / f"{file}.ttf"))
        return page

    page = new()
    landscape(page, (0, 0, 595, 330), 1)
    page.insert_text((60, 396), "Velotour 2026", fontname="bold", fontsize=15, color=BLUE)
    page.insert_text((58, 448), "Durch das Emmental", fontname="bold", fontsize=44, color=INK)
    page.insert_textbox((60, 478, 535, 570), INTRO, fontname="ui", fontsize=14, lineheight=1.4,
                        color=INK)  # fmt: skip
    for n, (title, text) in enumerate(
        (("3 Tage", "12. bis 14. Juni"), ("103 km", "mittlere Steigung"), ("CHF 480.–", "mit Halbpension"))
    ):  # fmt: skip
        x = 60 + 162 * n
        page.draw_rect((x, 600, x + 150, 680), fill=(0.93, 0.96, 1), color=None, radius=0.08)
        page.insert_text((x + 16, 636), title, fontname="bold", fontsize=21, color=BLUE)
        page.insert_text((x + 16, 660), text, fontname="ui", fontsize=11.5, color=GREY)
    page.insert_text((60, 740), "Auskunft: Nina Muster, Telefon 031 555 01 23, nina@example.ch",
                     fontname="ui", fontsize=12, color=GREY)  # fmt: skip
    page.insert_text((60, 762), "Konto: CH93 0076 2011 6238 5295 7", fontname="ui", fontsize=12,
                     color=GREY)  # fmt: skip
    for n, (title, way, size) in enumerate(PAGES):
        page = new()
        landscape(page, (60, 60, 535, 260), n + 2)
        page.insert_text((60, 312), title, fontname="bold", fontsize=14, color=BLUE)
        page.insert_text((59, 350), way, fontname="bold", fontsize=30, color=INK)
        page.insert_text((60, 378), size, fontname="ui", fontsize=14, color=GREY)
        for k in range(3):
            page.insert_textbox((60, 400 + 100 * k, 535, 496 + 100 * k), TEXT, fontname="ui",
                                fontsize=12.5, lineheight=1.4, color=INK)  # fmt: skip
        doc.set_toc([[1, t, i + 2] for i, (t, _, _) in enumerate(PAGES[: n + 1])])
    doc.save(path, deflate=True)


def scan(path: Path) -> None:
    import ocr_benchmark as bench

    doc = pymupdf.open()
    for n, quality in enumerate(("scan_200dpi", "schlecht_150dpi", "scan_200dpi")):
        data = io.BytesIO()
        bench.make_page(bench.TEXTS["de"][0], "tiro", quality, n).save(data, "JPEG", quality=75)
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=data.getvalue())
    doc.save(path)


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "images"
    out.mkdir(parents=True, exist_ok=True)

    def wait(cond=lambda: False, seconds=0.4):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end and not cond():
            app.processEvents()
            time.sleep(0.005)

    def shot(name: str, what=None) -> None:
        wait(seconds=0.7)
        (what or win).grab().save(str(out / f"{name}.png"))

    def opened(path: Path):
        n = len(win.views())
        win.open_path(path)
        wait(lambda: len(win.views()) == n + 1, 15)
        view = win.current_view()
        wait(lambda: view.canvas._rendered_once, 10)
        wait(seconds=1)
        win.message.hide()
        return view

    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        app, win = create(sys.argv[:1], tmp / "data", ThemeMode.LIGHT)
        pdf, letter = tmp / "Velotour 2026.pdf", tmp / "Gescannter Brief.pdf"
        brochure(pdf)
        scan(letter)
        win.resize(1180, 760)
        win.show()
        win.empty.set_recent(
            [
                Recent(Path("C:/Dokumente") / name, datetime(2026, 12, day, 14, 28))
                for day, name in ((10, "Velotour 2026.pdf"), (8, "Mietvertrag.pdf"),
                                  (4, "Rechnung Dezember.pdf"), (1, "Protokoll.pdf"))
            ]
        )  # fmt: skip
        win.centralWidget().setFocus()
        shot("start")

        view = opened(pdf)
        win.ribbon.set_tab("edit")
        wait(lambda: view.layer.contents(0) is not None, 5)
        view.canvas.set_fit("width")
        wait(seconds=1)
        bar = view.canvas.verticalScrollBar()
        bar.setValue(round(bar.maximum() * 0.062))
        wait(seconds=0.7)
        run = next(r for r in view.layer.contents(0)["runs"] if "Nebenstrassen" in r["text"])
        view.layer.edit_paragraph(0, run)
        wait(lambda: view.layer.editor is not None, 5)
        editor = view.layer.editor
        editor.replace_first("Drei Tage", "Vier Tage")
        wait(lambda: editor.state == "ok", 10)
        shot("text-bearbeiten")
        view.layer.close_editor(apply=False, force=True)

        win.ribbon.set_tab("pages")
        wait(seconds=1)
        view.grid.select_pages([1, 2])
        view.grid._drop_at = 4
        wait(seconds=1)
        shot("seiten-ordnen")
        view.grid._drop_at = None
        win._themes.set_mode(ThemeMode.DARK)
        shot("dunkel")
        win._themes.set_mode(ThemeMode.LIGHT)

        win.ribbon.set_tab("protect")
        with pymupdf.open(pdf) as doc:
            spots = [
                [r.x0 - 2, r.y0 + 2, r.x1 + 2, r.y1 - 1]
                for word in ("Nina Muster", "031 555 01 23", "nina@example.ch",
                             "CH93 0076 2011 6238 5295 7")
                for r in doc[0].search_for(word)
            ]  # fmt: skip
        view.change("mark", pages=[[0, spots]])
        wait(lambda: not view.busy, 5)
        view.canvas.set_fit("width")
        wait(seconds=0.8)
        bar.setValue(round(bar.maximum() * 0.125))
        shot("schwaerzen")
        view.state["dirty"] = False
        win.close_tab(win.tabs.currentIndex())
        wait()

        view = opened(letter)
        win.actions_["ocr_all"].trigger()
        wait(lambda: not view.recognition.running, 120)
        wait(seconds=1)
        shot("texterkennung")
        view.review.accepted.emit()
        wait(lambda: not view.busy and not view.reviewing, 20)
        view.state["dirty"] = False
        win.close_tab(win.tabs.currentIndex())
        wait()

        # The notice of an update, to look at while developing.
        if "--notice" in sys.argv:
            win.updates.ready = ("9.9.9", tmp)
            win.updates._show()
            shot("notice")
            win.resize(700, 500)
            shot("notice-narrow")
        win.close()
        app.processEvents()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
