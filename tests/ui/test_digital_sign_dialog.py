"""Signing through the real window and worker: the signed copy is read back."""

import pymupdf
from PySide6.QtWidgets import QFileDialog, QMessageBox
from test_editing import data, open_copy, settle, win  # noqa: F401

from pdfunleashed.infrastructure.pdf import signatures
from pdfunleashed.infrastructure.storage import identity
from pdfunleashed.ui.digital_sign_dialog import DigitalSignDialog


def test_a_new_certificate_then_placed_and_signed(qtbot, win, open_copy, monkeypatch, tmp_path):  # noqa: F811
    view = open_copy("base14_text")
    settle(qtbot, win)
    seen = {}

    def answer(dialog: DigitalSignDialog):
        seen["fresh"] = dialog.page == 1
        dialog.accept()  # no name yet: refused
        seen["error"] = dialog.error.text()
        dialog.name.setText("Erika Muster")
        dialog.organisation.setText("Muster AG")
        dialog.reason.setText("Einverstanden")
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(DigitalSignDialog, "exec", answer)
    target = tmp_path / "unterschrieben.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(target), ""))
    win.actions_["sign_digital"].trigger()
    qtbot.waitUntil(lambda: "fresh" in seen, timeout=15000)
    assert seen["fresh"] and seen["error"] == "Bitte den Namen angeben."
    assert win._tool == "seal" and win.ribbon.tab == "protect"
    keys = win._settings.folder / "signing"
    assert identity.describe(identity.chain(keys)[0])["organisation"] == "Muster AG"
    assert win._settings["signing"]["reason"] == "Einverstanden"

    view.layer._place_seal(0, [300.0, 650.0, 500.0, 710.0], dragged=True)
    qtbot.waitUntil(lambda: target.exists() and win.current_view().path == target, timeout=20000)
    settle(qtbot, win)
    assert win._tool == "select"
    with pymupdf.open(target) as doc:
        [s] = signatures.check(doc, target)
    assert s["signer"] == "Erika Muster" and s["intact"] and s["whole"]
    assert s["reason"] == "Einverstanden"


def test_the_stored_certificate_is_shown(qtbot, win, monkeypatch):  # noqa: F811
    keys = win._settings.folder / "signing"
    identity.create(keys, "Erika Muster", "Muster AG")
    dialog = DigitalSignDialog(win, keys, win._settings)
    qtbot.addWidget(dialog)
    assert dialog.page == 0 and dialog.name_shown.text() == "Erika Muster"
    assert dialog.detail.text().startswith("Muster AG · Eigenes Zertifikat\ngültig bis ")
    yes = QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: yes)
    dialog._remove()
    assert dialog.page == 1 and identity.chain(keys) == []


def test_unsaved_changes_are_saved_first_or_nothing_happens(qtbot, win, open_copy, monkeypatch):  # noqa: F811
    view = open_copy("base14_text")
    settle(qtbot, win)
    view.change("rotate", pages=[0], degrees=90)
    qtbot.waitUntil(lambda: view.state["dirty"], timeout=15000)
    asked = []
    monkeypatch.setattr(
        QMessageBox, "question",
        lambda *_a, **_k: asked.append(1) or QMessageBox.StandardButton.Cancel,
    )  # fmt: skip
    monkeypatch.setattr(DigitalSignDialog, "exec", lambda _d: asked.append("dialog") or 0)
    win.actions_["sign_digital"].trigger()
    assert asked == [1] and view.state["dirty"]
