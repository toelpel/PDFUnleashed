"""Printing: a dialog that shows the sheet, and the run that sends pages to the printer."""

from __future__ import annotations

import contextlib
from collections.abc import Callable

from PySide6.QtCore import QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPageLayout, QPainter, QPen
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import QCheckBox, QComboBox, QPushButton, QSpinBox, QWidget

from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import theme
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


class _SheetView(PageView):
    """The page on its paper, with the part the printer cannot reach."""

    settings: Callable[[], tuple[QPrinter, str, str]] | None = None

    def placement(self) -> tuple[QSizeF, QRectF]:
        if not self.settings:
            return super().placement()
        printer, orientation, scaling = self.settings()
        set_orientation(printer, orientation, self.page_size())
        paper, printable = sheet(printer)
        return paper, place(self.page_size(), paper, printable, scaling)

    def paint_over(self, painter: QPainter) -> None:
        if not self.settings:
            return
        printer, _, _ = self.settings()
        _, area = sheet(printer)
        r, s = self._sheet()
        painter.setPen(QPen(QColor(theme.LIGHT.border_control), 1, Qt.PenStyle.DotLine))
        painter.drawRect(
            QRectF(r.x() + area.x() * s, r.y() + area.y() * s, area.width() * s, area.height() * s)
        )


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
        self.picture.settings = lambda: (
            self.printer, self.orientation.currentData(), self.scaling.currentData(),
        )  # fmt: skip
        for box in (self.scaling, self.orientation):
            box.currentIndexChanged.connect(lambda _i: self.picture.refresh())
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
            self.pane.set_pages(sorted(self.scope.pages()))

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
                       self.scaling.currentData(), self.orientation.currentData(),
                       done, failed)  # fmt: skip


def start_printing(
    parent: QWidget, worker: WorkerClient, view: DocumentView, printer: QPrinter,
    pages: list[int], scaling: str, orientation: str,
    done: Callable[[], None], failed: Callable[[str, str], None],
) -> JobRun:  # fmt: skip
    """Render one page at a time in the worker and send it to the printer."""
    printer.setDocName(view.path.name)
    printer.setFullPage(True)
    painter = QPainter()
    sizes = [(view.model.pages[n]["w"], view.model.pages[n]["h"]) for n in pages]
    jobs = []
    for n, size in zip(pages, sizes, strict=True):
        set_orientation(printer, orientation, size)
        area = place(size, *sheet(printer), scaling)
        scale = min(MAX_DPI, printer.resolution()) / 72 * area.width() / size[0]
        scale = min(scale, (MAX_PIXELS / (size[0] * size[1])) ** 0.5)
        jobs.append(("render", {"session": view.session, "page": n, "scale": scale}))

    def step(i: int, info: dict, data) -> None:
        set_orientation(printer, orientation, sizes[i])
        area = place(sizes[i], *sheet(printer), scaling)
        if i == 0:
            if not painter.begin(printer):
                raise OSError
        else:
            printer.newPage()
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
