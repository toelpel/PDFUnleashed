"""Checking accessibility through the real window and worker; the saved file is read back."""

import sys
from pathlib import Path

import pymupdf
from PySide6.QtWidgets import QLabel, QPushButton
from test_editing import data, settle, win  # noqa: F401

from pdfunleashed.infrastructure.pdf import accessibility
from pdfunleashed.ui.accessibility_dialog import AccessibilityDialog, FiguresDialog

sys.path.insert(0, str(Path(__file__).parents[1] / "integration"))
from test_accessibility import plain, tagged

FINE = {"tagged": True, "structure": True, "title": "Bericht", "shows_title": True,
        "language": "de-CH", "suggested_title": "", "suggested_language": "", "pages": 1,
        "scanned": [], "unreadable": [], "figures": [], "fields": 0, "unnamed_fields": 0,
        "tabs": [], "blocked": False}  # fmt: skip


def texts(dialog) -> str:
    return " ".join(w.text() for w in dialog.findChildren(QLabel))


def test_described_put_right_and_saved(qtbot, win, tmp_path, monkeypatch):  # noqa: F811
    path = tagged(tmp_path / "bericht.pdf")
    win.open_path(path)
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    settle(qtbot, win)
    seen = {}

    def describe(dialog: FiguresDialog):
        (field,) = dialog.fields.values()
        qtbot.waitUntil(lambda: any(not w.pixmap().isNull()
                                    for w in dialog.findChildren(QLabel)), timeout=10000)  # fmt: skip
        field.setText("Blaues Rechteck")
        dialog.accept()
        return 1

    def answer(dialog: AccessibilityDialog):
        seen["texts"] = texts(dialog)
        seen["title"] = dialog.title.text()
        seen["language"] = dialog.language.currentText()
        (button,) = [b for b in dialog.findChildren(QPushButton) if b.text() == "Beschreiben …"]
        button.click()
        seen["after"] = texts(dialog)
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(FiguresDialog, "exec", describe)
    monkeypatch.setattr(AccessibilityDialog, "exec", answer)
    win.actions_["accessibility"].trigger()
    view = win.current_view()
    qtbot.waitUntil(lambda: view.state.get("undo") == "Barrierefreiheit verbessern", timeout=15000)
    assert seen["title"] == "Jahresbericht der Genossenschaft"
    assert seen["language"] == "Deutsch (Schweiz) – de-CH"
    assert "1 Abbildung ohne Alternativtext" in seen["texts"] and "Tags vorhanden" in seen["texts"]
    assert "1 Beschreibung wird übernommen." in seen["after"]
    assert "Barrierefreiheit verbessert" in win.message._text.text()
    win.actions_["save"].trigger()
    qtbot.waitUntil(lambda: not view.state["dirty"] and not view.busy, timeout=15000)
    found = accessibility.look(pymupdf.open(path))
    assert (found["title"], found["language"]) == ("Jahresbericht der Genossenschaft", "de-CH")
    assert found["figures"][0]["alt"] == "Blaues Rechteck" and found["tabs"] == []


def test_nothing_in_the_way_says_so(qtbot, win):  # noqa: F811
    dialog = AccessibilityDialog(win, FINE, {})
    assert not dialog.fix.isVisibleTo(dialog) and dialog.wanted() == {}
    assert "Keine Hindernisse gefunden" in texts(dialog)
    assert "Tags vorhanden · Titel · Sprache: de-CH" in texts(dialog)


def test_what_cannot_be_put_right_here_leads_elsewhere(qtbot, win, tmp_path):  # noqa: F811
    doc = pymupdf.open(plain(tmp_path / "p.pdf"))
    found = accessibility.look(doc)
    ran = []
    dialog = AccessibilityDialog(win, found, {"ocr_all": lambda: ran.append("ocr")})
    shown = texts(dialog)
    assert "Keine Tags" in shown and "1 Seite ist nur ein Bild" in shown
    assert "1 Formularfeld ohne Beschreibung" in shown
    dialog.language.setCurrentText("Klingonisch")  # not a language tag: not taken
    assert "language" not in dialog.wanted()
    dialog.language.setCurrentText("rm-CH")
    assert dialog.wanted()["language"] == "rm-CH"
    (button,) = [b for b in dialog.findChildren(QPushButton) if b.text() == "Text erkennen"]
    button.click()
    qtbot.waitUntil(lambda: ran == ["ocr"], timeout=2000)
    assert dialog.wanted_action == "ocr_all" and dialog.result() == 0


def test_a_protected_document_is_only_checked(qtbot, win):  # noqa: F811
    dialog = AccessibilityDialog(win, {**FINE, "title": ""}, {}, editable=False)
    assert not dialog.fix.isVisibleTo(dialog) and not dialog.title.isEnabled()
    assert "nur prüfen" in texts(dialog)
