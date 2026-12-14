"""The e-invoice inside a PDF, shown like a bill: who, what, how much, where to pay.

What does not match between the XML and the printed pages comes first.
"""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.domain import e_invoice as ei

from . import theme
from .components import IconButton, label
from .icons import icon

LABEL_WIDTH = 170


def tr(text: str) -> str:
    return QCoreApplication.translate("EInvoice", text)


def _day(value: str) -> str:
    try:
        return f"{date.fromisoformat(value):%d.%m.%Y}" if value else ""
    except ValueError:
        return ""


def _money(value: str) -> str:
    """1234.5 as 1'234.50, as people in Switzerland write it."""
    shown = ei.amounts_shown(value)
    return next((s for s in shown if "'" in s and "." in s), value) if shown else value


def _groups(text: str) -> str:
    return " ".join(text[i : i + 4] for i in range(0, len(text), 4))


class EInvoiceDialog(QDialog):
    """``found`` as the worker describes it: the invoice, the file and what does not match."""

    def __init__(self, parent: QWidget, found: dict):
        super().__init__(parent)
        inv = found["invoice"]
        self.setWindowTitle(tr("E-Rechnung"))
        self.resize(640, 720)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*[theme.SPACE_L] * 4)
        outer.setSpacing(theme.SPACE_M)
        inner = QWidget()
        box = QVBoxLayout(inner)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(theme.SPACE_L)
        self.values: list[tuple[str, str]] = []

        cur = inv["currency"]
        due = inv["payable"] or inv["total"]
        head = label(tr("Rechnung {0}").format(inv["number"]) if inv["number"] else tr("Rechnung"),
                     "secondary")  # fmt: skip
        box.addWidget(head)
        if due:
            box.addWidget(label(f"{cur} {_money(due)}", "title"))
        self._warnings(box, inv, found)

        grid = self._grid(box)
        self._line(grid, tr("Rechnungsnummer"), inv["number"], inv["number"])
        self._line(grid, tr("Von"), "\n".join(inv["seller"]))
        self._line(grid, tr("MWST-Nummer"), inv["seller_vat"])
        self._line(grid, tr("An"), "\n".join(inv["buyer"]))
        self._line(grid, tr("Rechnungsdatum"), _day(inv["issued"]))
        self._line(grid, tr("Zahlbar bis"), _day(inv["due"]))
        self._line(grid, tr("Bedingungen"), inv["terms"])

        if inv["lines"]:
            box.addWidget(self._table(inv["lines"]))
        grid = self._grid(box)
        self._line(grid, tr("Netto"), _money(inv["net"]) and f"{cur} {_money(inv['net'])}")
        for tax in inv["taxes"]:
            name = tr("MWST {0} % auf {1}").format(
                tax["rate"].rstrip("0").rstrip("."), _money(tax["basis"])
            )
            self._line(grid, name, f"{cur} {_money(tax['amount'])}")
        if inv["total"] and inv["total"] != due:
            self._line(grid, tr("Total"), f"{cur} {_money(inv['total'])}")
        self._line(grid, tr("Zu bezahlen"), due and f"{cur} {_money(due)}", due)
        grid = self._grid(box)
        for iban in inv["ibans"]:
            self._line(grid, tr("IBAN"), _groups(iban), iban)
        self._line(grid, tr("Referenz"), inv["reference"], inv["reference"])
        box.addWidget(label(tr("Aus der Datei {0}. Massgebend ist die E-Rechnung, nicht das Bild auf "
                               "den Seiten.").format(found["name"]), "secondary"))  # fmt: skip
        box.addStretch()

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

    def _warnings(self, box: QVBoxLayout, inv: dict, found: dict) -> None:
        notes = []
        if found["other_ibans"]:
            notes.append(("error", tr(
                "Auf den Seiten steht eine andere IBAN als in der E-Rechnung ({0}). Vor dem "
                "Bezahlen beim Absender nachfragen."
            ).format(", ".join(_groups(i) for i in found["other_ibans"]))))  # fmt: skip
        if found["amount_missing"]:
            notes.append(
                ("warning", tr("Der Betrag der E-Rechnung steht so nicht auf den Seiten."))
            )
        if "lines" in inv["problems"]:
            notes.append(("warning", tr("Die Positionen ergeben nicht die angegebene Summe.")))
        if "total" in inv["problems"]:
            notes.append(("warning", tr("Netto und MWST ergeben nicht das Total.")))
        self.notes = [text for _kind, text in notes]
        for kind, text in notes:
            row = QHBoxLayout()
            sign = label("")
            sign.setPixmap(icon("triangle-alert", kind).pixmap(18, 18))
            words = label(text)
            words.setWordWrap(True)
            row.addWidget(sign, alignment=Qt.AlignmentFlag.AlignTop)
            row.addWidget(words, 1)
            box.addLayout(row)

    def _table(self, lines: list[dict]) -> QTableWidget:
        table = QTableWidget(len(lines), 4)
        table.setHorizontalHeaderLabels([tr("Position"), tr("Menge"), tr("Preis"), tr("Betrag")])
        table.verticalHeader().hide()
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setAccessibleName(tr("Positionen"))
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        for r, line in enumerate(lines):
            quantity = (
                line["quantity"].rstrip("0").rstrip(".")
                if "." in line["quantity"]
                else line["quantity"]
            )
            for c, (text, align) in enumerate((
                (line["name"], None), (quantity, right), (_money(line["price"]), right),
                (_money(line["total"]), right),
            )):  # fmt: skip
                item = QTableWidgetItem(text)
                if align:
                    item.setTextAlignment(align)
                table.setItem(r, c, item)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3):
            header.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        table.setFixedHeight(min(10, len(lines)) * 30 + header.sizeHint().height() + 4)
        return table

    def _grid(self, box: QVBoxLayout) -> QGridLayout:
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setVerticalSpacing(theme.SPACE_XS)
        grid.setHorizontalSpacing(theme.SPACE_M)
        box.addLayout(grid)
        return grid

    def _line(self, grid: QGridLayout, name: str, shown: str, copied: str | None = None) -> None:
        """A name and its value; with ``copied``, a button puts that on the clipboard."""
        if not shown:
            return
        n = grid.rowCount()
        top = Qt.AlignmentFlag.AlignTop
        head = label(name, "secondary")
        head.setContentsMargins(0, 6, 0, 0)
        head.setFixedWidth(LABEL_WIDTH)
        head.setWordWrap(True)
        value = label(shown)
        value.setWordWrap(True)
        value.setContentsMargins(0, 6, 0, 6)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(head, n, 0, top)
        grid.addWidget(value, n, 1)
        if copied:
            self.values.append((name, copied))
            button = IconButton(icon_=icon("copy"), label=tr("{0} kopieren").format(name))
            button.clicked.connect(lambda: self._copy(name, copied))
            grid.addWidget(button, n, 2, top)

    def _copy(self, name: str, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.told.setText(tr("{0} kopiert").format(name))
