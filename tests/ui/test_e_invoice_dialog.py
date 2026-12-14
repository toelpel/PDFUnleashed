"""An e-invoice in a PDF: the window says so when it opens, and shows it like a bill."""

import sys
from pathlib import Path

from PySide6.QtWidgets import QToolButton
from test_editing import data, settle, win  # noqa: F401

from pdfunleashed.ui.e_invoice_dialog import EInvoiceDialog

sys.path.insert(0, str(Path(__file__).parents[1] / "integration"))
from test_e_invoice_pdf import PAGE, invoice_pdf


def test_said_when_opened_and_shown(qtbot, win, tmp_path, monkeypatch):  # noqa: F811
    seen = {}

    def show(dialog: EInvoiceDialog):
        seen["values"] = dict(dialog.values)
        seen["notes"] = dialog.notes
        return 0

    monkeypatch.setattr(EInvoiceDialog, "exec", show)
    forged = PAGE.replace("DE89 3704 0044 0532 0130 00", "CH58 0079 1123 0008 8901 2")
    win.open_path(invoice_pdf(tmp_path / "re.pdf", forged))
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    settle(qtbot, win)
    qtbot.waitUntil(lambda: "E-Rechnung" in win.message._text.text(), timeout=15000)
    win.message._act()  # «Anzeigen»
    qtbot.waitUntil(lambda: "values" in seen, timeout=15000)
    values = seen["values"]
    assert values["Rechnungsnummer"] == "RE-2026-117" and values["Zu bezahlen"] == "1469.06"
    assert values["IBAN"] == "DE89370400440532013000" and values["Referenz"] == "RE-2026-117"
    assert "andere IBAN" in seen["notes"][0] and "CH58 0079 1123 0008 8901 2" in seen["notes"][0]


def test_one_button_for_bills(qtbot, win, tmp_path):  # noqa: F811
    win.open_path(invoice_pdf(tmp_path / "plain.pdf", "Brief", xml=None))
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    settle(qtbot, win)
    button = next(
        b for b in win.ribbon.findChildren(QToolButton)
        if b.defaultAction() is win.actions_["bills"]
    )  # fmt: skip
    names = [a.objectName() for a in button.menu().actions() if not a.isSeparator()]
    assert names == ["codes", "qr_create", "e_invoice"]
    win.actions_["e_invoice"].trigger()
    assert "keine E-Rechnung" in win.message._text.text()
