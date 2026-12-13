"""Printing: a dialog that shows the sheet, and the run that sends pages to the printer."""

from __future__ import annotations

import contextlib
from collections.abc import Callable

from PySide6.QtCore import QLineF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPageLayout, QPainter, QPen, QPixmap
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import QCheckBox, QComboBox, QPushButton, QSpinBox, QWidget

from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import theme
from .components import label
from .dialogs import tr
from .document_view import DocumentView
from .jobs import JobRun
from .page_dialogs import _PagesForm
from .previews import PageView

MAX_DPI = 300
MAX_PIXELS = 38_000_000
Landscape, Portrait = QPageLayout.Orientation.Landscape, QPageLayout.Orientation.Portrait


def place(page: tuple[float, float], paper: QSizeF, printable: QRectF, scaling: str) -> QRectF:
    """Where a page goes on the paper. All in points; the result may exceed the paper."""
    w, h = page
    s = min(printable.width() / w, printable.height() / h)
    if scaling == "actual" or (scaling == "shrink" and s > 1):
        s = 1.0
    w, h = w * s, h * s
    centre = QRectF(0, 0, paper.width(), paper.height()).center()
    if scaling == "fit" or (w <= printable.width() and h <= printable.height()):
        centre = printable.center()
    return QRectF(centre.x() - w / 2, centre.y() - h / 2, w, h)


def set_orientation(printer: QPrinter, choice: str, page: tuple[float, float]) -> None:
    wide = page[0] > page[1] if choice == "auto" else choice == "landscape"
    printer.setPageOrientation(Landscape if wide else Portrait)


def sheet(printer: QPrinter) -> tuple[QSizeF, QRectF]:
    """Paper and printable area in points, in the current orientation."""
    unit = QPageLayout.Unit.Point
    layout = printer.pageLayout()
    return layout.fullRect(unit).size(), layout.paintRect(unit)


GRID = {1: (1, 1), 2: (2, 1), 4: (2, 2), 6: (3, 2), 9: (3, 3)}  # on a wide sheet
GAP = 10.0  # points between pages on a sheet
Cells = list[int | None]


def arrange(pages: list[int], per: int, booklet: bool) -> list[Cells]:
    """Which pages go on which side of paper."""
    if not booklet:
        return [list(pages[i : i + per]) for i in range(0, len(pages), per)]
    rest: Cells = [*pages, *[None] * (-len(pages) % 4)]
    out: list[Cells] = []
    while rest:  # outermost pages first; folded, they follow each other
        first, last = rest[0], rest[-1]
        out.append([first, last] if len(out) % 2 else [last, first])
        rest = rest[1:-1]
    return out


def areas(
    printer: QPrinter, sizes: list[tuple[float, float] | None], how: dict
) -> list[QRectF | None]:
    """Turns the paper and says where each page goes on it, in points."""
    known = [s for s in sizes if s]
    if how["booklet"] or how["per"] > 1:
        tall = known[0][0] <= known[0][1]
        wide = how["orientation"] == "landscape"
        if how["orientation"] == "auto":
            wide = tall if how["per"] in (2, 6) else not tall
        if how["booklet"]:
            wide = True
        printer.setPageOrientation(Landscape if wide else Portrait)
        paper, free = sheet(printer)
        cols, rows = (2, 1) if how["booklet"] else GRID[how["per"]]
        if not wide:
            cols, rows = rows, cols
        if how["booklet"]:  # the fold is in the middle of the paper
            half = QRectF(0, 0, paper.width() / 2, paper.height())
            cells = [half.intersected(free), half.translated(half.width(), 0).intersected(free)]
        else:
            w = (free.width() - GAP * (cols - 1)) / cols
            h = (free.height() - GAP * (rows - 1)) / rows
            cells = [QRectF(free.x() + c * (w + GAP), free.y() + r * (h + GAP), w, h)
                     for r in range(rows) for c in range(cols)]  # fmt: skip
        return [s and place(s, paper, c, "fit") for s, c in zip(sizes, cells, strict=False)]
    set_orientation(printer, how["orientation"], known[0])
    return [place(known[0], *sheet(printer), how["scaling"])]


class _SheetView(PageView):
    """A side of paper, with the part the printer cannot reach. ``page`` counts the sides."""

    settings: Callable[[], tuple[QPrinter, dict]] | None = None
    sides: list[Cells]

    def __init__(self, worker, session, pages, page):
        super().__init__(worker, session, pages, page)
        self.sides = [[n] for n in range(len(pages))]
        self._pictures: dict[int, QPixmap] = {}

    def set_sides(self, sides: list[Cells]) -> None:
        self.sides = sides
        self._pictures.clear()
        self.refresh()

    def _cells(self) -> Cells:
        return self.sides[min(self.page, len(self.sides) - 1)]

    def _sizes(self) -> list[tuple[float, float] | None]:
        return [None if n is None else (self._pages[n]["w"], self._pages[n]["h"])
                for n in self._cells()]  # fmt: skip

    def caption(self) -> str:
        cells = self._cells()
        if self.settings and (self.settings()[1]["booklet"] or self.settings()[1]["per"] > 1):
            return tr("Blattseite {0} von {1}").format(self.page + 1, len(self.sides))
        return tr("Seite {0}").format(cells[0] + 1)

    def _where(self) -> list[QRectF | None]:
        printer, how = self.settings()
        if any(s for s in self._sizes()):
            return areas(printer, self._sizes(), how)
        return []

    def placement(self) -> tuple[QSizeF, QRectF]:
        if not self.settings:
            return QSizeF(595, 842), QRectF(0, 0, 595, 842)
        where = [r for r in self._where() if r]
        paper, printable = sheet(self.settings()[0])
        return paper, where[0] if where else printable

    def _request(self) -> None:
        self._worker.cancel(self._group)
        if not self.settings:
            return
        _, s = self._sheet()
        for n, size, area in zip(self._cells(), self._sizes(), self._where(), strict=False):
            if size is None:
                continue

            def ready(info: dict, data, n=n) -> None:
                img = QImage(data, info["w"], info["h"], info["stride"],
                             QImage.Format.Format_RGB888)  # fmt: skip
                self._pictures[n] = self._pixmap = QPixmap.fromImage(img)
                self.update()

            scale = max(0.05, area.width() * s * self.devicePixelRatioF() / size[0])
            args = {"session": self._session, "page": n, "scale": scale, "once": True}
            self._worker.request("render", args, ready, lambda *_: None, priority=2,
                                 group=self._group)  # fmt: skip

    def paint_pages(self, painter: QPainter) -> None:
        if not self.settings:
            return
        r, s = self._sheet()
        for n, area in zip(self._cells(), self._where(), strict=False):
            if n in self._pictures and area:
                picture = self._pictures[n]
                painter.drawPixmap(
                    QRectF(r.x() + area.x() * s, r.y() + area.y() * s,
                           area.width() * s, area.height() * s),
                    picture, QRectF(picture.rect()),
                )  # fmt: skip

    def paint_over(self, painter: QPainter) -> None:
        if not self.settings:
            return
        r, s = self._sheet()
        _, area = sheet(self.settings()[0])
        painter.setPen(QPen(QColor(theme.LIGHT.border_control), 1, Qt.PenStyle.DotLine))
        painter.drawRect(
            QRectF(r.x() + area.x() * s, r.y() + area.y() * s, area.width() * s, area.height() * s)
        )
        if self.settings()[1]["booklet"]:  # where it is folded
            painter.drawLine(QLineF(r.center().x(), r.top(), r.center().x(), r.bottom()))


class PrintDialog(_PagesForm):
    def __init__(self, view: DocumentView):
        super().__init__(view, tr("Drucken"), tr("Drucken"), _SheetView)
        self.printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        self.printer_box = self.row(tr("Drucker:"), QComboBox())
        names = QPrinterInfo.availablePrinterNames()
        self.printer_box.addItems(names)
        default = QPrinterInfo.defaultPrinterName()
        if default in names:
            self.printer_box.setCurrentText(default)
        self.printer_box.setMaximumWidth(300)
        self.printer_box.currentTextChanged.connect(self._use_printer)
        more = QPushButton(tr("Eigenschaften …"))
        more.clicked.connect(self._native)
        self.form.addRow("", more)
        self.copies = self.row(tr("Exemplare:"), QSpinBox(minimum=1, maximum=999))
        self.add_scope()
        self.layout_ = self._combo(tr("Seiten je Blatt:"), (
            ("1", 1), ("2", 2), ("4", 4), ("6", 6), ("9", 9),
            (tr("Broschüre zum Falten"), "booklet"),
        ))  # fmt: skip
        self.scaling = self._combo(tr("Grösse:"), (
            (tr("An Papier anpassen"), "fit"), (tr("Nur verkleinern"), "shrink"),
            (tr("Originalgrösse"), "actual"),
        ))  # fmt: skip
        self.orientation = self._combo(tr("Ausrichtung:"), (
            (tr("Automatisch"), "auto"), (tr("Hochformat"), "portrait"),
            (tr("Querformat"), "landscape"),
        ))  # fmt: skip
        modes = QPrinter.DuplexMode
        self.duplex = self._combo(tr("Beidseitig:"), (
            (tr("Nein"), modes.DuplexNone),
            (tr("Ja, an der langen Seite binden"), modes.DuplexLongSide),
            (tr("Ja, an der kurzen Seite binden"), modes.DuplexShortSide),
        ))  # fmt: skip
        self.grey = QCheckBox(tr("Schwarzweiss"))
        self.form.addRow("", self.grey)
        self.note = label(
            tr("Zum Falten müssen die Blätter beidseitig bedruckt sein."), "secondary"
        )
        self.note.setWordWrap(True)
        self.note.hide()
        self.form.addRow(self.note)
        self.picture.settings = lambda: (self.printer, self.how())
        for box in (self.scaling, self.orientation):
            box.currentIndexChanged.connect(lambda _i: self.picture.refresh())
        self.layout_.currentIndexChanged.connect(self._new_layout)
        self.duplex.currentIndexChanged.connect(self._hint)
        self.scope.changed.connect(self._pages)
        self._use_printer(self.printer_box.currentText())
        if not names:
            self.show_error(tr("Auf diesem Computer ist kein Drucker eingerichtet."))
            self.ok.setEnabled(False)
            more.setEnabled(False)

    def _combo(self, text: str, choices) -> QComboBox:
        box = self.row(text, QComboBox())
        for name, key in choices:
            box.addItem(name, key)
        return box

    def _pages(self) -> None:
        with contextlib.suppress(ValueError):
            self._arrange(sorted(self.scope.pages()))

    def how(self) -> dict:
        per = self.layout_.currentData()
        return {"per": 2 if per == "booklet" else per, "booklet": per == "booklet",
                "scaling": self.scaling.currentData(),
                "orientation": self.orientation.currentData()}  # fmt: skip

    def _new_layout(self) -> None:
        how = self.how()
        self.form.setRowVisible(self.scaling, how["per"] == 1)
        self.form.setRowVisible(self.orientation, not how["booklet"])
        if how["booklet"] and self.duplex.model().item(2).isEnabled():
            self.duplex.setCurrentIndex(2)
        self._hint()
        self._pages()

    def _hint(self) -> None:
        self.note.setVisible(self.how()["booklet"] and not self.duplex.currentIndex())

    def _arrange(self, pages: list[int]) -> None:
        if not pages:
            return
        how, at = self.how(), self.picture
        shown = next((n for n in at._cells() if n is not None), 0)
        sides = arrange(pages, how["per"], how["booklet"])
        at.set_sides(sides)
        at.page = next((i for i, side in enumerate(sides) if shown in side), 0)
        self.pane.set_pages(list(range(len(sides))))
        self.pane._sync()

    def _use_printer(self, name: str) -> None:
        self.printer.setPrinterName(name)
        supported = QPrinterInfo.printerInfo(name).supportedDuplexModes()
        for i in range(self.duplex.count()):
            mode = self.duplex.itemData(i)
            usable = i == 0 or mode in supported
            self.duplex.model().item(i).setEnabled(usable)
            if not usable and self.duplex.currentIndex() == i:
                self.duplex.setCurrentIndex(0)
        self.picture.refresh()

    def _native(self) -> None:
        """Paper, tray and everything else the printer driver offers."""
        self._apply()
        dialog = QPrintDialog(self.printer, self)
        dialog.setOption(QPrintDialog.PrintDialogOption.PrintPageRange, False)
        if dialog.exec():
            self.printer_box.setCurrentText(self.printer.printerName())
            self.copies.setValue(self.printer.copyCount())
            at = self.duplex.findData(self.printer.duplex())
            if at >= 0:
                self.duplex.setCurrentIndex(at)
            self.grey.setChecked(self.printer.colorMode() == QPrinter.ColorMode.GrayScale)
            self.picture.refresh()

    def _apply(self) -> None:
        p = self.printer
        p.setCopyCount(self.copies.value())
        p.setDuplex(self.duplex.currentData())
        modes = QPrinter.ColorMode
        p.setColorMode(modes.GrayScale if self.grey.isChecked() else modes.Color)

    def accept(self) -> None:
        self._apply()
        super().accept()

    def run(self, done: Callable[[], None], failed: Callable[[str, str], None]) -> None:
        start_printing(self.view.window(), self.view._worker, self.view, self.printer, self.chosen,
                       self.how(), done, failed)  # fmt: skip


def start_printing(
    parent: QWidget, worker: WorkerClient, view: DocumentView, printer: QPrinter,
    pages: list[int], how: dict,
    done: Callable[[], None], failed: Callable[[str, str], None],
) -> JobRun:  # fmt: skip
    """Render one page at a time in the worker and send it to the printer."""
    printer.setDocName(view.path.name)
    printer.setFullPage(True)
    painter = QPainter()
    sides = arrange(pages, how["per"], how["booklet"])

    def size(n: int | None) -> tuple[float, float] | None:
        return None if n is None else (view.model.pages[n]["w"], view.model.pages[n]["h"])

    jobs, spots = [], []  # one render each; side of the paper and cell on it
    for k, side in enumerate(sides):
        if not any(n is not None for n in side):
            continue
        for c, area in enumerate(areas(printer, [size(n) for n in side], how)):
            if area is None:
                continue
            w, h = size(side[c])
            scale = min(MAX_DPI, printer.resolution()) / 72 * area.width() / w
            scale = min(scale, (MAX_PIXELS / (w * h)) ** 0.5)
            args = {"session": view.session, "page": side[c], "scale": scale, "once": True}
            jobs.append(("render", args))
            spots.append((k, c))
    at = -1  # the side being printed

    def step(i: int, info: dict, data) -> None:
        nonlocal at
        k, c = spots[i]
        where = areas(printer, [size(n) for n in sides[k]], how)
        while at < k:
            at += 1
            if at:
                printer.newPage()
            elif not painter.begin(printer):
                raise OSError
        area = where[c]
        s = printer.resolution() / 72
        img = QImage(data, info["w"], info["h"], info["stride"], QImage.Format.Format_RGB888)
        target = QRectF(area.x() * s, area.y() * s, area.width() * s, area.height() * s)
        painter.drawImage(target, img, QRectF(img.rect()))

    def safe_step(i: int, info: dict, data) -> None:
        try:
            step(i, info, data)
        except OSError:
            run._wrong("printer", tr("Der Drucker nimmt den Auftrag nicht an."))

    def finish() -> None:
        painter.end()
        done()

    def stop() -> None:
        if painter.isActive():
            printer.abort()
            painter.end()

    def wrong(code: str, message: str) -> None:
        stop()
        failed(code, message)

    run = JobRun(parent, worker, tr("Wird gedruckt …"), jobs, lambda _r: finish(), wrong,
                 safe_step, stop)  # fmt: skip
    return run
