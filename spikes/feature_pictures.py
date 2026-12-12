"""Pictures of newer functions: the real application with invented documents.

Run: ``uv run --all-extras python spikes/feature_pictures.py OUTDIR``
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

import pymupdf
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtTest import QTest

from pdfunleashed.app import create
from pdfunleashed.ui import dialogs
from pdfunleashed.ui.theme import ThemeMode

INK, GREY = (0.15, 0.17, 0.2), (0.45, 0.47, 0.5)
MM = 72 / 25.4


def plan(path: Path) -> None:
    """A flat at 1:50 on A4 landscape: 1 m is 20 mm on paper."""
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    m = 20 * MM  # one metre
    ox, oy = 90, 90

    def wall(x0, y0, x1, y1, w=3.0):
        page.draw_line((ox + x0 * m, oy + y0 * m), (ox + x1 * m, oy + y1 * m), color=INK, width=w)

    for a, b in (((0, 0), (11, 0)), ((11, 0), (11, 7)), ((11, 7), (0, 7)), ((0, 7), (0, 0))):
        wall(*a, *b, w=5)
    wall(4.5, 0, 4.5, 4.2)
    wall(4.5, 5.2, 4.5, 7)
    wall(0, 4, 3.4, 4)
    wall(4.5, 3.5, 7.2, 3.5)
    wall(8.2, 3.5, 11, 3.5)
    for name, x, y in (("Wohnen / Essen", 6.6, 5.4), ("Zimmer", 1.6, 1.8), ("Bad", 1.5, 5.4),
                       ("Küche", 7.4, 1.6)):  # fmt: skip
        page.insert_text((ox + x * m, oy + y * m), name, fontsize=11, color=GREY)
    page.insert_text((ox, oy - 30), "Wohnung 3.2 – Grundriss", fontsize=18, color=INK)
    page.insert_text((ox, oy + 7 * m + 36), "Massstab 1:50", fontsize=10, color=GREY)
    doc.save(path)


def signature_photo() -> QImage:
    img = QImage(1600, 900, QImage.Format.Format_RGB32)
    p = QPainter(img)
    shade = QLinearGradient(0, 0, 1600, 900)
    shade.setColorAt(0, QColor(250, 248, 240))
    shade.setColorAt(1, QColor(160, 152, 140))
    p.fillRect(img.rect(), shade)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(25, 30, 70), 8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    path = QPainterPath(QPointF(360, 520))
    path.cubicTo(420, 240, 520, 260, 520, 470)
    path.cubicTo(520, 700, 600, 380, 700, 420)
    path.cubicTo(780, 460, 760, 560, 860, 470)
    path.cubicTo(940, 380, 980, 600, 1080, 450)
    path.cubicTo(1150, 360, 1200, 520, 1260, 430)
    p.drawPath(path)
    p.end()
    return img


def main() -> int:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)

    def wait(cond=lambda: False, seconds=0.4):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end and not cond():
            app.processEvents()
            time.sleep(0.005)

    def shot(name: str, what=None) -> None:
        wait(seconds=0.7)
        (what or win).grab().save(str(out / f"{name}.png"))

    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        app, win = create(sys.argv[:1], tmp / "data", ThemeMode.LIGHT)
        pdf = tmp / "Grundriss Wohnung 3.2.pdf"
        plan(pdf)
        win.resize(1180, 760)
        win.show()
        win.open_path(pdf)
        wait(lambda: win.current_view() is not None, 15)
        view = win.current_view()
        wait(lambda: view.canvas._rendered_once, 10)
        win.message.hide()
        view.canvas.set_fit("page")
        wait(seconds=1)

        # Measuring: scale, a length and an area.
        win.actions_["measure"].trigger()
        layer = view.canvas.measure
        from pdfunleashed.domain.measure import Scale

        layer.set_scale(Scale.parse("1:50"))
        vp = view.canvas.viewport()
        m, ox, oy = 20 * MM, 90, 90

        def at(x, y):
            px, py = view.canvas.page_matrix(0).apply(ox + x * m, oy + y * m)
            return QPointF(px, py).toPoint()

        QTest.mouseMove(vp, at(1, 1))  # the corners of the drawing are read
        wait(seconds=1.0)
        QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=at(0, 7.6))
        QTest.mouseMove(vp, at(5, 7.6))
        QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=at(11, 7.6))
        win._use_measure("area")
        for x, y in ((4.5, 3.5), (11, 3.5), (11, 7), (4.5, 7)):
            QTest.mouseClick(vp, Qt.MouseButton.LeftButton, pos=at(x, y))
            QTest.mouseMove(vp, at(x + 0.01, y + 0.01))
        QTest.mouseDClick(vp, Qt.MouseButton.LeftButton, pos=at(4.5, 7))
        win._sync()
        shot("messen")

        # Signature from a photo.
        photo = tmp / "Unterschrift.jpg"
        signature_photo().save(str(photo), "JPG")
        dialog = dialogs.SignatureDialog(win)
        dialog.tabs.setCurrentIndex(2)
        dialog.load_photo(photo)
        dialog.show()
        shot("unterschrift-foto", dialog)
        dialog.tabs.setCurrentIndex(1)
        dialog.name.setText("Anna Muster")
        shot("unterschrift-name", dialog)
        dialog.close()

        # A printed form: the empty places are offered.
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests" / "fixtures"))
        import build_fixtures

        form = tmp / "Anmeldung Velotour.pdf"
        build_fixtures.flat_form().save(form)
        win.actions_["select"].trigger()
        win.open_path(form)
        wait(lambda: win.current_view() is not view, 15)
        fview = win.current_view()
        wait(lambda: fview.canvas._rendered_once, 10)
        fview.canvas.set_zoom(1.25)
        fview.canvas.verticalScrollBar().setValue(0)
        win.actions_["fill"].trigger()
        wait(lambda: fview.layer.editor is not None, 10)
        QTest.keyClicks(fview.layer.editor.field, "Anna Muster")
        QTest.keyClick(fview.layer.editor.field, Qt.Key.Key_Tab)
        wait(seconds=1.5)
        QTest.keyClicks(fview.layer.editor.field, "Bahnhofstrasse 1")
        wait(seconds=0.5)
        shot("ausfuellen")
        fview.layer.close_editor(apply=False, force=True)
        fview.state["dirty"] = False

        # Searching a folder.
        archive = tmp / "Ablage"
        (archive / "2026").mkdir(parents=True)
        plan(archive / "Grundriss Wohnung 3.2.pdf")
        build_fixtures.flat_form().save(archive / "2026" / "Anmeldung Velotour.pdf")
        doc = pymupdf.open()
        for i, (title, text) in enumerate((
            ("Offerte Malerarbeiten", "Wohnung 3.2: Wände und Decken streichen, Fr. 4'800.00"),
            ("Protokoll Eigentümerversammlung", "Die Wohnung 3.2 erhält neue Fenster."),
        )):  # fmt: skip
            page = doc.new_page()
            page.insert_text((72, 90), title, fontsize=18)
            page.insert_textbox(pymupdf.Rect(72, 120, 520, 400), text, fontsize=11)
            single = pymupdf.open()
            single.insert_pdf(doc, from_page=i, to_page=i)
            single.save(archive / "2026" / f"{title}.pdf")
        win.actions_["search_files"].trigger()
        finder = win._file_search
        finder.set_folder(archive)
        finder.field.setText("Wohnung 3.2")
        finder.start()
        wait(lambda: finder.go.isVisible(), 20)
        finder.place.setItemText(1, r"C:\Ablage")  # no real path in the picture
        shot("in-dateien-suchen", finder)
        finder.close()

        # Fronts and backs.
        mixing = dialogs.InterleaveDialog(win, 12)
        mixing.show()
        shot("mischen", mixing)
        mixing.close()

        # Two documents side by side.
        win.tabs.setCurrentIndex(
            next(i for i in range(win.tabs.count()) if win.tabs.tabData(i) is view)
        )
        win.open_path(archive / "2026" / "Offerte Malerarbeiten.pdf")
        wait(lambda: win.current_view() not in (view, fview), 15)
        offer = win.current_view()
        wait(lambda: offer.canvas._rendered_once, 10)
        win._show_beside(offer, left=view)
        win.message.hide()
        view.canvas.set_fit("page")
        offer.canvas.set_fit("page")
        wait(seconds=1)
        shot("nebeneinander")
        win._show_beside(None)

        view.state["dirty"] = False
        win.close()
        app.processEvents()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
