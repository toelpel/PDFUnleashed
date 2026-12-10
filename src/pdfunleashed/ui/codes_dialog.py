"""QR codes of a document: Swiss payments as fields to copy, everything else as its text."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.domain import qr_bill

from . import theme
from .components import IconButton, label
from .icons import icon

if TYPE_CHECKING:
    from .document_view import DocumentView
    from .main_window import MainWindow

MOST_PAGES = 100


def tr(text: str) -> str:
    return QCoreApplication.translate("Codes", text)


class CodeSearch:
    """Goes through the pages, the visible one first. Two processes take turns."""

    def __init__(self, window: MainWindow, view: DocumentView, done: Callable[[list], None]):
        self._window, self._view, self._done = window, view, done
        area = view.layer.area
        count = view.canvas.page_count
        here = view.canvas.current_page
        pages = [here, *(n for n in range(count) if n != here)][:MOST_PAGES]
        self._pages = [area[0]] if area else pages
        self._clip = list(area[1]) if area else None
        self._at = 0
        self.found: list[tuple[int, str, str]] = []  # page, text of the code, text of the page
        self._stopped = False
        self._next()

    def stop(self) -> None:
        self._stopped = True

    def _failed(self, code: str, message: str) -> None:
        if not self._stopped:
            self._window._job_failed(code, message)

    def _next(self) -> None:
        if self._stopped:
            return
        if self._at == len(self._pages):
            self._window.message.hide()
            self._done(sorted(self.found))
            return
        n = self._pages[self._at]
        self._at += 1
        pages = self._view.model.pages
        if n >= len(pages):
            self._next()
            return
        if len(self._pages) > 2:
            self._window.message.show_message(
                "info",
                tr("QR-Codes werden gesucht … Seite {0} von {1}").format(
                    self._at, len(self._pages)
                ),
                (tr("Abbrechen"), self.stop),
            )
        clip = self._clip or [0, 0, pages[n]["w"], pages[n]["h"]]

        def seen(info: dict, data) -> None:
            if self._stopped:
                return
            size = {k: info[k] for k in ("w", "h", "stride")}
            self._window._recogniser().request(
                "codes", size, read, self._failed, timeout_ms=120_000, payload=data
            )

        def read(found: list, _payload) -> None:
            if found and not self._stopped:
                self._view._worker.request(
                    "text", {"session": self._view.session, "page": n},
                    lambda page, _p: keep(found, page), self._failed,
                )  # fmt: skip
            else:
                QTimer.singleShot(0, self._next)

        def keep(found: list, page: dict) -> None:
            text = "\n".join(line["t"] for line in page["lines"])
            self.found += [(n, code, text) for code in found]
            self._next()

        self._view._worker.request(
            "ocr_image", {"session": self._view.session, "page": n, "clip": clip},
            seen, self._failed,
        )  # fmt: skip


class CodesDialog(QDialog):
    def __init__(self, window: MainWindow, found: list[tuple[int, str, str]]):
        super().__init__(window)
        self.setWindowTitle(tr("QR-Codes"))
        self.resize(560, 640)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*[theme.SPACE_L] * 4)
        outer.setSpacing(theme.SPACE_M)
        inner = QWidget()
        cards = QVBoxLayout(inner)
        cards.setContentsMargins(0, 0, 0, 0)
        cards.setSpacing(theme.SPACE_L)
        self.values: list[tuple[str, str]] = []  # what can be copied
        for page, code, text in found:
            cards.addWidget(self._card(page, code, text))
        cards.addStretch()
        area = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(inner)
        outer.addWidget(area, 1)
        row = QHBoxLayout()
        self.told = label("", "secondary")
        row.addWidget(self.told, 1)
        buttons = QDialogButtonBox()
        buttons.addButton(tr("Schliessen"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        outer.addLayout(row)

    def _card(self, page: int, code: str, text: str) -> QFrame:
        card = QFrame(objectName="card")
        box = QVBoxLayout(card)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_S)
        bill = qr_bill.parse(code)
        where = tr("Seite {0}").format(page + 1)
        if bill:
            title = tr("Rechnung") if bill.amount else tr("Einzahlung")
            box.addWidget(label(f"{title} · {where}", "secondary"))
            if bill.amount:
                box.addWidget(label(f"{bill.currency} {bill.amount_shown}", "title"))
            self._warn(box, bill, text)
            grid = QGridLayout()
            grid.setColumnStretch(1, 1)
            grid.setVerticalSpacing(theme.SPACE_XS)
            grid.setHorizontalSpacing(theme.SPACE_M)
            for name, shown, copied in self._fields(bill):
                self._line(grid, name, shown, copied)
            box.addLayout(grid)
            return card
        box.addWidget(label(f"{tr('QR-Code')} · {where}", "secondary"))
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self._line(grid, tr("Inhalt"), code, code)
        box.addLayout(grid)
        url = QUrl(code.strip(), QUrl.ParsingMode.StrictMode)
        if url.isValid() and url.scheme() in ("http", "https") and url.host():
            button = QPushButton(tr("{0} im Browser öffnen").format(url.host()))
            button.clicked.connect(lambda: QDesktopServices.openUrl(url))
            box.addWidget(button, alignment=Qt.AlignmentFlag.AlignLeft)
        return card

    def _warn(self, box: QVBoxLayout, bill: qr_bill.Bill, text: str) -> None:
        notes = {
            "iban": tr("Die Prüfziffer der IBAN stimmt nicht."),
            "reference": tr("Die Prüfziffer der Referenz stimmt nicht."),
            "amount": tr("Der Betrag im Code ist nicht lesbar."),
        }
        shown = [notes[p] for p in bill.problems]
        printed = qr_bill.ibans(text)
        if printed and bill.iban not in printed:
            shown.append(
                tr("Auf der Seite steht eine andere IBAN als im Code ({0}). "
                   "Vor dem Bezahlen beim Empfänger nachfragen.")
                .format(", ".join(qr_bill.groups(i) for i in printed))
            )  # fmt: skip
        for note in shown:
            row = QHBoxLayout()
            sign = label("")
            sign.setPixmap(icon("triangle-alert", "warning").pixmap(18, 18))
            words = label(note)
            words.setWordWrap(True)
            row.addWidget(sign, alignment=Qt.AlignmentFlag.AlignTop)
            row.addWidget(words, 1)
            box.addLayout(row)

    @staticmethod
    def _fields(bill: qr_bill.Bill) -> list[tuple[str, str, str]]:
        day = "{:%d.%m.%Y}".format
        rows = [
            (tr("Empfänger"), "\n".join(bill.payee), "\n".join(bill.payee)),
            (tr("IBAN"), bill.iban_shown, bill.iban),
            (tr("Betrag"), f"{bill.currency} {bill.amount_shown}", bill.amount),
            (tr("Referenz"), bill.reference_shown, bill.reference),
            (tr("Mitteilung"), bill.message, bill.message),
            (tr("Rechnungsnummer"), bill.invoice, bill.invoice),
            (tr("Rechnungsdatum"), *[day(bill.issued) if bill.issued else ""] * 2),
            (tr("Zahlbar bis"), *[day(bill.due) if bill.due else ""] * 2),
            (tr("Zahlbar durch"), "\n".join(bill.payer), "\n".join(bill.payer)),
        ]
        return [r for r in rows if r[2]]

    def _line(self, grid: QGridLayout, name: str, shown: str, copied: str) -> None:
        self.values.append((name, copied))
        n = grid.rowCount()
        top = Qt.AlignmentFlag.AlignTop
        head = label(name, "secondary")
        head.setContentsMargins(0, 6, 0, 0)
        value = label(shown)
        value.setTextFormat(Qt.TextFormat.PlainText)
        value.setWordWrap(True)
        value.setContentsMargins(0, 6, 0, 6)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        button = IconButton(icon_=icon("copy"), label=tr("{0} kopieren").format(name))
        button.clicked.connect(lambda: self._copy(name, copied))
        grid.addWidget(head, n, 0, top)
        grid.addWidget(value, n, 1)
        grid.addWidget(button, n, 2, top)

    def _copy(self, name: str, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.told.setText(tr("{0} kopiert").format(name))
