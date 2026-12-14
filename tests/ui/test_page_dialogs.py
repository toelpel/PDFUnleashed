"""Crop, page size, numbers, export, split, merge and print through the real window and worker."""

import pymupdf
import pytest
from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog
from test_editing import data, open_copy, settle, win  # noqa: F401
from test_page_editing import drag, middle, page, ready, run_at  # noqa: F401

from pdfunleashed.ui import dialogs, page_dialogs, printing
from pdfunleashed.ui.dialogs import MM


@pytest.fixture
def answer(monkeypatch):
    """Fill in the next dialog of a kind and accept it."""

    def go(cls, fill):
        def run(dialog):
            fill(dialog)
            dialog.accept()
            return dialog.result()

        monkeypatch.setattr(cls, "exec", run)

    return go


@pytest.fixture
def saving(monkeypatch, tmp_path):
    """Where save and folder dialogs point to."""
    out = tmp_path / "neu"
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(out / "x"), ""))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a, **_k: str(out))
    return out


def shown(qtbot, win, text):  # noqa: F811
    qtbot.waitUntil(lambda: win.message.isVisible() and text in win.message.text(), timeout=30000)


# ------------------------------------------------------------------ layout
def test_crop(qtbot, win, open_copy, answer):  # noqa: F811
    view = open_copy("base14_text")
    size = view.canvas.page_size(0)

    def fill(dialog):
        dialog.show()
        picture = dialog.picture
        qtbot.waitUntil(lambda: picture._pixmap is not None, timeout=15000)
        dialog.fields[0].setValue(20)  # mm
        assert picture.margins[0] == pytest.approx(20 * MM)
        handle = picture._handles()["b"].toPoint()
        QTest.mousePress(picture, Qt.MouseButton.LeftButton, pos=handle)
        QTest.mouseMove(picture, handle - QPointF(0, 60).toPoint())
        QTest.mouseRelease(picture, Qt.MouseButton.LeftButton)
        assert dialog.fields[3].value() > 10
        fill.margins = list(picture.margins)

    answer(page_dialogs.CropDialog, fill)
    win.actions_["crop"].trigger()
    settle(qtbot, win)
    assert view.state["undo"] == "Seiten zuschneiden"
    w, h = view.canvas.page_size(0)
    assert w == pytest.approx(size[0] - fill.margins[0], abs=0.2)
    assert h == pytest.approx(size[1] - fill.margins[3], abs=0.2)
    answer(page_dialogs.CropDialog, lambda d: d._reset())
    monkey = page_dialogs.CropDialog.exec

    def reset(dialog):  # the button ends the dialog by itself
        dialog._reset()
        return dialog.result()

    page_dialogs.CropDialog.exec = reset
    win.actions_["crop"].trigger()
    page_dialogs.CropDialog.exec = monkey
    settle(qtbot, win)
    assert view.canvas.page_size(0) == size


def test_crop_finds_white_borders(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("base14_text")
    dialog = page_dialogs.CropDialog(view)
    dialog.show()
    dialog._find()
    qtbot.waitUntil(lambda: dialog.fields[0].value() > 1, timeout=15000)
    assert all(f.value() >= 0 for f in dialog.fields)
    dialog.reject()


def test_page_size(qtbot, win, open_copy, answer):  # noqa: F811
    view = open_copy("base14_text")
    answer(page_dialogs.PageSizeDialog, lambda d: d.paper.setCurrentText("A5"))
    win.actions_["page_size"].trigger()
    settle(qtbot, win)
    assert view.canvas.page_size(0) == pytest.approx((148 * MM, 210 * MM), abs=0.1)


def test_page_numbers_header_and_watermark(qtbot, win, open_copy, answer):  # noqa: F811
    view = open_copy("outline_50_pages")

    def number(dialog):
        dialog.show()
        dialog.scope.choice.setCurrentIndex(dialog.scope.choice.findData("range"))
        dialog.scope.range.setText("2-4")
        dialog.start.setValue(10)
        dialog.picture.set_page(2)
        dialog._refresh()
        assert dialog.picture._change[1]["values"]["seite"] == "11"
        qtbot.waitUntil(lambda: dialog.picture._pixmap is not None, timeout=15000)
        assert not dialog.picture._error

    answer(page_dialogs.RepeatDialog, number)
    win.actions_["page_numbers"].trigger()
    settle(qtbot, win)
    assert view.state["undo"] == "Seitenzahlen einfügen"

    def mark(dialog):
        dialog.text.setCurrentText("GEHEIM")

    answer(page_dialogs.RepeatDialog, mark)
    win.actions_["watermark"].trigger()
    settle(qtbot, win)
    answer(page_dialogs.RepeatDialog, lambda d: d.texts["tr"].setText("{datei}"))
    win.actions_["header_footer"].trigger()
    settle(qtbot, win)
    win.actions_["save"].trigger()
    settle(qtbot, win)
    with pymupdf.open(view.path) as doc:
        assert "Seite 11 von 12" in doc[2].get_text()
        assert "Seite 10" not in doc[0].get_text()
        assert "GEHEIM" in doc[49].get_text()
        assert "outline_50_pages" in doc[0].get_text()


def test_bates_numbers(qtbot, win, open_copy, answer):  # noqa: F811
    view = open_copy("outline_50_pages")

    def bates(dialog):
        dialog.show()
        dialog.prefix.setText("FALL {7}-")  # braces of one's own are no placeholders
        dialog.digits.setValue(5)
        dialog.start.setValue(120)
        dialog.picture.set_page(1)
        dialog._refresh()
        assert dialog.picture._change[1]["values"]["bates"] == "00121"
        assert dialog.place.currentData() == "br"

    answer(page_dialogs.RepeatDialog, bates)
    win.actions_["bates"].trigger()
    settle(qtbot, win)
    assert view.state["undo"] == "Bates-Nummern einfügen"
    win.actions_["save"].trigger()
    settle(qtbot, win)
    with pymupdf.open(view.path) as doc:
        assert "FALL (7)-00120" in doc[0].get_text()
        assert "FALL (7)-00169" in doc[49].get_text()


def test_wrong_range_is_explained(win, open_copy):  # noqa: F811
    view = open_copy("base14_text")
    dialog = page_dialogs.ExportDialog(view)
    dialog.scope.choice.setCurrentIndex(dialog.scope.choice.findData("range"))
    dialog.scope.range.setText("7")
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert "ausserhalb" in dialog.error.text()


# ------------------------------------------------------------------ new files
def test_export_pdf_and_images_and_text(qtbot, win, open_copy, answer, saving):  # noqa: F811
    view = open_copy("outline_50_pages")
    view.thumbs.select_pages([1, 3])
    answer(page_dialogs.ExportDialog, lambda d: None)
    win.actions_["export"].trigger()
    shown(qtbot, win, "Exportiert: x.pdf")
    assert pymupdf.open(saving / "x.pdf").page_count == 2

    def images(dialog):
        dialog.format.setCurrentIndex(dialog.format.findData("png"))
        dialog.dpi.setCurrentIndex(0)

    answer(page_dialogs.ExportDialog, images)
    win.actions_["export"].trigger()
    shown(qtbot, win, "2 Bilder")
    assert sorted(p.name for p in saving.glob("*.png")) == [
        "outline_50_pages 02.png", "outline_50_pages 04.png",
    ]  # fmt: skip
    answer(page_dialogs.ExportDialog, lambda d: d.format.setCurrentIndex(3))
    win.actions_["export"].trigger()
    shown(qtbot, win, "x.txt")
    assert (saving / "x.txt").read_text(encoding="utf-8").strip()


def test_existing_files_are_only_replaced_after_asking(
    qtbot, win, open_copy, answer, saving, monkeypatch  # noqa: F811
):  # fmt: skip
    open_copy("base14_text")
    mine = saving / "base14_text 1.png"
    mine.write_bytes(b"meins")
    answer(page_dialogs.ExportDialog, lambda d: d.format.setCurrentIndex(1))
    monkeypatch.setattr(dialogs, "confirm_replace", lambda *_: False)
    win.actions_["export"].trigger()
    qtbot.wait(200)
    assert mine.read_bytes() == b"meins"
    monkeypatch.setattr(dialogs, "confirm_replace", lambda *_: True)
    win.actions_["export"].trigger()
    shown(qtbot, win, "1 Bilder")
    assert mine.read_bytes()[:4] == b"\x89PNG"


def test_open_documents_are_never_written_over(qtbot, win, open_copy, answer, monkeypatch):  # noqa: F811
    view = open_copy("outline_50_pages")
    before = view.path.read_bytes()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a: (str(view.path), ""))
    answer(page_dialogs.ExportDialog, lambda d: None)
    win.actions_["export"].trigger()
    shown(qtbot, win, "nicht überschrieben")
    assert view.path.read_bytes() == before


def test_split(qtbot, win, open_copy, answer, saving):  # noqa: F811
    open_copy("outline_50_pages")
    answer(page_dialogs.SplitDialog, lambda d: d.every.setValue(20))
    win.actions_["split"].trigger()
    shown(qtbot, win, "3 Dateien")
    counts = {p.name: pymupdf.open(p).page_count for p in saving.glob("*.pdf")}
    assert counts == {"outline_50_pages 1-20.pdf": 20, "outline_50_pages 21-40.pdf": 20,
                      "outline_50_pages 41-50.pdf": 10}  # fmt: skip


def test_split_parts():
    parts = page_dialogs.split_parts
    assert parts("A", 3, "every", 1) == [("A 1", [0]), ("A 2", [1]), ("A 3", [2])]
    assert parts("A", 9, "ranges", ranges="1-2; 5, 7-") == [
        ("A Teil 1", [0, 1]), ("A Teil 2", [4, 6, 7, 8]),
    ]  # fmt: skip
    outline = [{"level": 1, "page": 1, "title": 'Ein: "Titel"?'}, {"level": 2, "page": 1,
               "title": "x"}, {"level": 1, "page": 3, "title": "CON"}]  # fmt: skip
    assert parts("A", 5, "outline", outline=outline) == [
        ("01 A", [0]), ("02 Ein Titel", [1, 2]), ("03 CON", [3, 4]),
    ]  # fmt: skip
    assert page_dialogs.safe_name("con") == "_con"
    assert page_dialogs.safe_name(" .. ") == "Teil"
    with pytest.raises(ValueError, match="ausserhalb"):
        parts("A", 2, "ranges", ranges="1-5")


def test_merge(qtbot, win, open_copy, answer, saving, fixtures):  # noqa: F811
    open_copy("base14_text")

    def fill(dialog):
        assert [p.name for p in dialog.paths()] == ["base14_text.pdf"]
        assert not dialog.ok.isEnabled()
        dialog.add(fixtures / "outline_50_pages.pdf")
        assert dialog.ok.isEnabled()
        dialog.list.setCurrentRow(1)
        dialog._move(-1)

    answer(page_dialogs.MergeDialog, fill)
    win.actions_["merge"].trigger()
    qtbot.waitUntil(lambda: len(win.views()) == 2, timeout=30000)
    view = win.current_view()
    assert view.path.name == "x.pdf"
    assert view.canvas.page_count == 51


def test_new_document(qtbot, win, answer, saving):  # noqa: F811
    answer(dialogs.BlankPageDialog, lambda d: d.format.setCurrentText("A5"))
    win.empty.command.emit("new")
    qtbot.waitUntil(lambda: win.current_view() is not None, timeout=15000)
    assert win.current_view().canvas.page_size(0) == pytest.approx((148 * MM, 210 * MM), abs=0.1)


def test_images_become_a_document(qtbot, win, answer, saving, tmp_path):  # noqa: F811
    from PySide6.QtGui import QImage

    images = [tmp_path / f"{n}.png" for n in range(3)]
    for path in images:
        QImage(40, 30, QImage.Format.Format_RGB32).save(str(path))
    answer(dialogs.ImagePagesDialog, lambda d: None)
    win.images_to_pdf(images)
    qtbot.waitUntil(lambda: win.current_view() is not None, timeout=15000)
    assert win.current_view().canvas.page_count == 3


def test_pinned_files_stay_on_top(qtbot, win, open_copy):  # noqa: F811
    first = open_copy("base14_text").path
    open_copy("outline_50_pages")
    win.empty.pin.emit(first, True)
    names = lambda: [  # noqa: E731
        win.empty._recent.topLevelItem(i).text(0)
        for i in range(win.empty._recent.topLevelItemCount())
    ]
    assert names() == ["base14_text.pdf", "outline_50_pages.pdf"]
    win.empty.forget.emit(first)
    assert names() == ["outline_50_pages.pdf"]


# ------------------------------------------------------------------ print
PLAIN = {"per": 1, "booklet": False, "scaling": "fit", "orientation": "auto"}


def test_where_a_page_lands_on_paper():
    paper, area = QSizeF(595, 842), QRectF(12, 12, 571, 818)
    fit = printing.place((1190, 1684), paper, area, "fit")
    assert area.adjusted(-0.1, -0.1, 0.1, 0.1).contains(fit)
    assert fit.width() / fit.height() == pytest.approx(1190 / 1684)
    small = printing.place((200, 200), paper, area, "shrink")
    assert small.size() == QSizeF(200, 200)
    actual = printing.place((595, 842), paper, area, "actual")
    assert actual == QRectF(0, 0, 595, 842)  # its margins stay on the paper's margins


def test_printing_gives_the_right_pages(qtbot, win, open_copy, tmp_path):  # noqa: F811
    view = open_copy("outline_50_pages")
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(tmp_path / "druck.pdf"))
    finished = []
    printing.start_printing(win, win._worker, view, printer, [0, 4], PLAIN,
                            lambda: finished.append(True),
                            lambda *e: finished.append(e))  # fmt: skip
    qtbot.waitUntil(lambda: bool(finished), timeout=30000)
    assert finished == [True]
    with pymupdf.open(tmp_path / "druck.pdf") as doc:
        assert doc.page_count == 2
        dark = [min(doc[i].get_pixmap(dpi=40).samples) for i in range(2)]
        assert max(dark) < 120  # both pages show something


def test_windows_printer(qtbot, win, open_copy, tmp_path):  # noqa: F811
    """Through the Windows print system, into a file."""
    name = "Microsoft Print to PDF"
    if name not in QPrinterInfo.availablePrinterNames():
        pytest.skip(f"{name} is not installed")
    view = open_copy("mixed_sizes")
    view.canvas.go_to_page(0)
    target = tmp_path / "windows.pdf"
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setPrinterName(name)
    printer.setOutputFileName(str(target))
    printer.setOutputFormat(QPrinter.OutputFormat.NativeFormat)
    finished = []
    count = min(2, view.canvas.page_count)
    printing.start_printing(win, win._worker, view, printer, list(range(count)), PLAIN,
                            lambda: finished.append(True),
                            lambda *e: finished.append(e))  # fmt: skip
    qtbot.waitUntil(lambda: bool(finished), timeout=60000)
    assert finished == [True]

    def written():
        try:
            with pymupdf.open(target) as doc:
                return doc.page_count == count
        except Exception:
            return False

    qtbot.waitUntil(written, timeout=30000)


def test_print_dialog_previews_the_sheet(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("base14_text")
    dialog = printing.PrintDialog(view)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.picture._pixmap is not None, timeout=15000)
    before = dialog.picture.placement()[0]
    dialog.orientation.setCurrentIndex(2)
    after = dialog.picture.placement()[0]
    assert (after.width(), after.height()) == pytest.approx((before.height(), before.width()))
    dialog.reject()


# ------------------------------------------------------------------ areas and images
def test_mark_an_area(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("base14_text")
    win.actions_["area"].trigger()
    qtbot.waitUntil(lambda: view.canvas._pages[0].text is not None, timeout=15000)
    r = view.canvas._pages[0].text.rects(0, 3)[0]
    drag(view, (r[0] - 5, r[1] - 5), (r[2] + 200, r[3] + 5))
    assert view.area_bubble.isVisible()
    view.area_bubble.text_wanted.emit()
    first = view.canvas._pages[0].text.text(0, 3)
    assert QGuiApplication.clipboard().text().startswith(first)
    view.area_bubble.image_wanted.emit()
    qtbot.waitUntil(lambda: not QGuiApplication.clipboard().image().isNull(), timeout=15000)
    assert QGuiApplication.clipboard().image().width() > 300
    QTest.keyClick(view.canvas, Qt.Key.Key_Escape)
    assert not view.area_bubble.isVisible()
    QTest.keyClick(view.canvas, Qt.Key.Key_Escape)
    assert win._tool == "select"


def test_crop_an_image(qtbot, win, page, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtGui import QImage

    picture = QImage(200, 100, QImage.Format.Format_RGB32)
    picture.fill(Qt.GlobalColor.red)
    picture.save(str(tmp_path / "b.png"))
    page.edit(0, "add", {"objects": [{"type": "image", "path": str(tmp_path / "b.png"),
                                      "box": [100, 500, 300, 600]}]})  # fmt: skip
    ready(qtbot, win)
    obj = page.layer.contents(0)["objects"][0]
    from pdfunleashed.ui.edit_layer import Ref

    page.layer.select([Ref(0, "object", obj["id"])])
    assert page.style_bar.buttons["crop_image"].isVisible()
    win.actions_["crop_image"].trigger()
    assert page.layer.cropping
    drag(page, (300, 550), (250, 550), Qt.KeyboardModifier.AltModifier)
    ready(qtbot, win)
    obj = page.layer.contents(0)["objects"][0]
    assert obj["box"] == pytest.approx([100, 500, 250, 600], abs=2)
    assert obj["crop"] == pytest.approx([0, 0, 0.75, 1], abs=0.02)
    assert page.layer.cropping
    drag(page, (250, 550), (500, 550), Qt.KeyboardModifier.AltModifier)  # back, not beyond
    ready(qtbot, win)
    obj = page.layer.contents(0)["objects"][0]
    assert obj["box"] == pytest.approx([100, 500, 300, 600], abs=2)
    QTest.keyClick(page.canvas, Qt.Key.Key_Escape)
    assert not page.layer.cropping


def test_which_pages_share_a_sheet():
    assert printing.arrange([0, 1, 2], 2, False) == [[0, 1], [2]]
    assert printing.arrange(list(range(8)), 2, True) == [[7, 0], [1, 6], [5, 2], [3, 4]]
    assert printing.arrange([0, 1, 2], 2, True) == [[None, 0], [1, 2]]
    assert printing.arrange([4], 2, True) == [[None, 4], [None, None]]


def test_printing_several_pages_on_a_sheet(qtbot, win, open_copy, tmp_path):  # noqa: F811
    view = open_copy("outline_50_pages")
    for per, booklet, pages, sides in ((4, False, 6, 2), (2, True, 5, 4), (2, True, 1, 1)):
        target = tmp_path / f"{per}{booklet}{pages}.pdf"
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(target))
        finished = []
        how = {**PLAIN, "per": per, "booklet": booklet}
        printing.start_printing(win, win._worker, view, printer, list(range(pages)), how,
                                lambda f=finished: f.append(True),
                                lambda *e, f=finished: f.append(e))  # fmt: skip
        qtbot.waitUntil(lambda f=finished: bool(f), timeout=30000)
        assert finished == [True]
        with pymupdf.open(target) as doc:
            assert doc.page_count == sides
            first = doc[0]
            assert (first.rect.width > first.rect.height) == booklet
            spots = sorted((round(i["bbox"][1]), round(i["bbox"][0])) for i in
                           first.get_image_info())  # fmt: skip
            if per == 4:
                assert len(spots) == 4 and len({y for y, _ in spots}) == 2
            else:  # the cover is on the right
                assert len(spots) == 1 and spots[0][1] >= first.rect.width / 2


def test_print_dialog_several_pages(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("outline_50_pages")
    dialog = printing.PrintDialog(view)
    dialog.show()
    dialog.layout_.setCurrentIndex(2)
    qtbot.waitUntil(lambda: len(dialog.picture._pictures) == 4, timeout=15000)
    assert "1 von 13" in dialog.pane._text.text()
    dialog.pane._next.click()
    qtbot.waitUntil(lambda: 7 in dialog.picture._pictures, timeout=15000)
    dialog.layout_.setCurrentIndex(5)
    assert dialog.picture._cells() and dialog.note.isVisible() == (not dialog.duplex.currentIndex())
    dialog.layout_.setCurrentIndex(0)
    qtbot.waitUntil(lambda: dialog.pane._text.text().startswith("Seite"), timeout=5000)
    dialog.reject()


def test_split_at_blank_pages(qtbot, win, tmp_path, answer, saving):  # noqa: F811
    doc = pymupdf.open()
    for n in range(6):
        p = doc.new_page()
        if n not in (0, 2, 3):
            p.insert_text((60, 60), f"Brief {n}")
    doc.save(tmp_path / "Stapel.pdf")
    win.open_path(tmp_path / "Stapel.pdf")
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)

    def fill(d):
        d.mode.setCurrentIndex(d.mode.findData("blank"))
        qtbot.waitUntil(lambda: bool(d.parts), timeout=15000)
        assert [pages for _, pages in d.parts] == [[1], [4, 5]]

    answer(page_dialogs.SplitDialog, fill)
    win.actions_["split"].trigger()
    qtbot.waitUntil(lambda: (saving / "Stapel Teil 2.pdf").exists(), timeout=15000)
    with pymupdf.open(saving / "Stapel Teil 2.pdf") as part:
        assert [x.get_text().strip() for x in part] == ["Brief 4", "Brief 5"]


def test_split_shows_the_files(qtbot, win, open_copy, tmp_path):  # noqa: F811
    view = open_copy("outline_50_pages")
    d = page_dialogs.SplitDialog(view, [])
    d.mode.setCurrentIndex(d.mode.findData("ranges"))
    assert [len(pages) for _, pages in d.parts] == [25, 25]  # something sensible to begin with
    d.ranges.setText("1-5; 8")
    d.show()
    cards = d.preview.body._cards
    assert [c[2] for c in cards[:2]] == [[0, 1, 2, 3, 4], [7]]
    assert cards[2][3] and len(cards[2][2]) == 44
    assert "2 neue Dateien" in d.summary.text()
    qtbot.waitUntil(lambda: len(d.preview.body._pictures) > 5, timeout=15000)
    d.grab().save(str(tmp_path / "split.png"))
    d.reject()


# ------------------------------------------------------------------ order
def test_fronts_and_backs_are_mixed(qtbot, win, open_copy, answer):  # noqa: F811
    view = open_copy("outline_50_pages")
    first = [p["id"] for p in view.model.pages]
    seen = []

    def fill(dialog):
        seen.append(dialog.preview.text())
        dialog.backs.setCurrentIndex(0)

    answer(dialogs.InterleaveDialog, fill)
    win.actions_["interleave"].trigger()
    settle(qtbot, win)
    assert seen == ["Seiten 1, 50, 2, 49, 3, 48, 4, 47, …"]
    now = [p["id"] for p in view.model.pages]
    assert now[:4] == [first[0], first[49], first[1], first[48]]
    path = view.path.with_name("gemischt.pdf")
    view.save(path, overwrite=False, then=None)
    settle(qtbot, win)
    with pymupdf.open(path) as doc:
        assert [doc[n].get_text().split()[1] for n in range(4)] == ["1", "50", "2", "49"]
    win.actions_["undo"].trigger()
    settle(qtbot, win)
    assert [p["id"] for p in view.model.pages] == first


def test_an_odd_document_is_not_mixed(qtbot, win, open_copy, monkeypatch):  # noqa: F811
    view = open_copy("base14_text")
    opened = []
    monkeypatch.setattr(dialogs.InterleaveDialog, "exec", lambda d: opened.append(d) or 0)
    assert len(view.model.pages) == 1
    win.actions_["interleave"].trigger()
    shown(qtbot, win, "gerade Anzahl")
    assert not opened and not view.state["dirty"]
