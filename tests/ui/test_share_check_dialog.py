"""Before passing a PDF on, through the real window and worker; the cleaned copy is checked."""

import sys
from pathlib import Path

import pymupdf
from PySide6.QtWidgets import QFileDialog, QLabel, QPushButton
from test_editing import data, settle, win  # noqa: F401

from pdfunleashed.ui.share_check_dialog import ShareCheckDialog

sys.path.insert(0, str(Path(__file__).parents[1] / "integration"))
from test_share_check import leaky

NOTHING = {"info": [], "xmp": False, "comments": 0, "marks": 0, "attachments": [],
           "javascript": False, "layers": 0, "versions": 0, "signed": False, "personal": {}}  # fmt: skip


def texts(dialog) -> str:
    return " ".join(w.text() for w in dialog.findChildren(QLabel))


def test_found_chosen_and_cleaned(qtbot, win, tmp_path, monkeypatch):  # noqa: F811
    win.open_path(leaky(tmp_path / "offerte.pdf"))
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    settle(qtbot, win)
    seen = {}

    def answer(dialog: ShareCheckDialog):
        seen["boxes"] = {k: b.isChecked() for k, b in dialog.boxes.items()}
        seen["texts"] = texts(dialog)
        dialog.boxes["comments"].setChecked(True)
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(ShareCheckDialog, "exec", answer)
    target = tmp_path / "offerte bereinigt.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(target), ""))
    win.actions_["share_check"].trigger()
    qtbot.waitUntil(lambda: len(win.views()) == 2, timeout=15000)
    settle(qtbot, win)
    # Deliberate things stay unless chosen; what nobody needs is chosen already.
    assert seen["boxes"] == {"info": True, "comments": False, "attachments": False,
                             "javascript": True, "versions": True}  # fmt: skip
    assert "Autor: Anna Muster" in seen["texts"] and "kalkulation.csv" in seen["texts"]
    assert "1 E-Mail-Adresse, 1 Telefonnummer" in seen["texts"]
    doc = pymupdf.open(target)
    assert doc.version_count == 1 and not list(doc[0].annots()) and doc.embfile_count() == 1
    assert "Bereinigte Kopie gespeichert und geprüft" in win.message._text.text()
    assert win.current_view().path == target


def test_nothing_found_says_so(qtbot, win):  # noqa: F811
    dialog = ShareCheckDialog(win, NOTHING, {})
    assert not dialog.boxes and not dialog.clean.isVisibleTo(dialog)
    assert "Nichts gefunden" in texts(dialog)


def test_marks_come_first_and_lead_to_blacking_out(qtbot, win):  # noqa: F811
    ran = []
    found = {**NOTHING, "info": [["author", "A"]], "comments": 2, "marks": 2, "layers": 1,
             "signed": True, "personal": {"iban": 1, "email": 3}}  # fmt: skip
    dialog = ShareCheckDialog(win, found, {"redact_apply": lambda: ran.append("apply")})
    assert not dialog.boxes["comments"].isEnabled()  # removing them would drop the marks
    assert dialog.chosen == ["info"]
    shown = texts(dialog)
    assert "2 Stellen sind zum Schwärzen markiert" in shown
    assert "1 Kontonummer (IBAN), 3 E-Mail-Adressen" in shown
    assert "1 ausgeblendete Ebene" in shown and "nicht mehr digital signiert" in shown
    (button,) = [b for b in dialog.findChildren(QPushButton) if b.text() == "Schwärzen …"]
    button.click()
    qtbot.waitUntil(lambda: ran == ["apply"], timeout=2000)
    assert dialog.wanted == "redact_apply" and dialog.result() == 0
