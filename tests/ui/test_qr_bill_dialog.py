"""A QR bill made through the real window and worker; the saved file is read back."""

import pymupdf
import pytest
from test_editing import data, open_copy, settle, win  # noqa: F401

from pdfunleashed.ui.qr_bill_dialog import QrBillDialog


def fill(dialog: QrBillDialog) -> None:
    dialog.iban.setText("CH44 3199 9123 0008 8901 2")
    dialog.payee.name.setText("Muster AG")
    dialog.payee.street.setText("Bahnhofstrasse")
    dialog.payee.number.setText("1")
    dialog.payee.code.setText("8001")
    dialog.payee.town.setText("Zürich")
    dialog.amount.setText("1'250.50")
    dialog.reference.setText("4711")
    dialog.message.setText("Rechnung 4711")
    # Offered is the language of the program, which follows Windows; the test computer's may differ.
    dialog.language.setCurrentIndex(dialog.language.findData("de"))


def test_made_kept_and_undone(qtbot, win, open_copy, fixtures, monkeypatch):  # noqa: F811
    view = open_copy("base14_text")
    settle(qtbot, win)
    seen = {}

    def answer(dialog: QrBillDialog):
        seen["foot"] = dialog.at_foot.isEnabled()
        dialog.accept()  # empty: refused, with the first missing value named
        seen["error"] = dialog.error.text()
        fill(dialog)
        seen["note"] = dialog.reference_note.text()
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(QrBillDialog, "exec", answer)
    win.actions_["qr_create"].trigger()
    qtbot.waitUntil(lambda: "foot" in seen, timeout=15000)
    settle(qtbot, win)
    assert seen["error"] == "Bitte ausfüllen: Konto (IBAN)."
    assert seen["note"] == "QR-Referenz: 00 00000 00000 00000 00000 47119"  # check digit added
    assert view.state["undo"] == "QR-Rechnung einfügen"
    before = pymupdf.open(fixtures / "base14_text.pdf")
    assert len(view.model.pages) == before.page_count + (0 if seen["foot"] else 1)
    win.actions_["save"].trigger()
    qtbot.waitUntil(lambda: not view.state["dirty"] and not view.busy, timeout=15000)
    text = "".join(p.get_text() for p in pymupdf.open(view.path))
    assert "Zahlteil" in text and "1 250.50" in text and "Muster AG" in text
    # The own account is offered again next time, the bill's details are not.
    kept = win._settings["qr_bill"]
    assert kept["iban"] == "CH4431999123000889012" and kept["payee"]["town"] == "Zürich"
    again = QrBillDialog(win, win._settings, 0, True)
    assert again.iban.text() == "CH4431999123000889012" and again.payee.name.text() == "Muster AG"
    assert again.amount.text() == "" and again.reference.text() == ""
    win.actions_["undo"].trigger()
    settle(qtbot, win)
    assert view.state["undo"] != "QR-Rechnung einfügen"


def test_the_payer_opens_when_it_is_wrong(qtbot, win):  # noqa: F811
    dialog = QrBillDialog(win, win._settings, 2, False)
    assert not dialog.at_foot.isEnabled() and dialog.on_new_page
    assert "Seite 3" in dialog.on_page.text()
    fill(dialog)
    dialog.with_payer.setChecked(True)
    dialog.payer.name.setText("Anna Beispiel")
    dialog.with_payer.setChecked(False)
    assert dialog.order().payer.empty  # hidden means not wanted
    dialog.with_payer.setChecked(True)
    dialog.accept()
    assert dialog.result() == 0 and "Zahler, PLZ" in dialog.error.text()
    assert dialog.payer.isVisibleTo(dialog)


@pytest.mark.parametrize(("iban", "text", "note"), [
    ("CH5800791123000889012", "539007547034", "Referenz: RF18 5390 0754 7034"),
    ("CH5800791123000889012", "", ""),
    ("CH4431999123000889012", "abc", ""),
])  # fmt: skip
def test_the_reference_is_explained_while_typing(qtbot, win, iban, text, note):  # noqa: F811
    dialog = QrBillDialog(win, win._settings, 0, True)
    dialog.iban.setText(iban)
    dialog.reference.setText(text)
    assert dialog.reference_note.text() == note
