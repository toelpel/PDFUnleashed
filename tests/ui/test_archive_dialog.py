"""Save as PDF/A through the real window and worker; the archive copy opens afterwards."""

import sys
from pathlib import Path

import pymupdf
from PySide6.QtWidgets import QFileDialog, QLabel
from test_editing import data, settle, win  # noqa: F401

from pdfunleashed.infrastructure.pdf import pdfa
from pdfunleashed.ui.archive_dialog import ArchiveDialog, blocker_text

sys.path.insert(0, str(Path(__file__).parents[1] / "integration"))
from test_pdfa import office_file


def texts(dialog) -> str:
    return " ".join(w.text() for w in dialog.findChildren(QLabel))


def test_saved_checked_and_opened(qtbot, win, tmp_path, monkeypatch):  # noqa: F811
    source = office_file(tmp_path / "rechnung.pdf")
    before = source.read_bytes()
    win.open_path(source)
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    settle(qtbot, win)
    seen = {}

    def answer(dialog: ArchiveDialog):
        seen["texts"] = texts(dialog)
        seen["save"] = not dialog.save.isHidden()
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(ArchiveDialog, "exec", answer)
    target = tmp_path / "rechnung PDF-A.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(target), ""))
    win.actions_["pdfa"].trigger()
    qtbot.waitUntil(lambda: len(win.views()) == 2, timeout=15000)
    assert "PDF/A-2b" in seen["texts"] and "Helvetica" in seen["texts"]
    assert "sRGB" in seen["texts"] and seen["save"]
    assert pdfa.claim(pymupdf.open(target)) == "2B"
    assert source.read_bytes() == before
    assert win.views()[1].path == target.resolve()


def test_what_stands_in_the_way(qtbot):
    found = {"claim": "1B", "part": 2, "changes": {},
             "blockers": {"fonts": ["Calibri", "Verdana"], "cmyk": 1}}  # fmt: skip
    dialog = ArchiveDialog(None, found, {})
    qtbot.addWidget(dialog)
    shown = texts(dialog)
    assert "Calibri, Verdana" in shown and "CMYK" in shown and "PDF/A-1b" in shown
    assert dialog.save.isHidden()
    assert blocker_text(found["blockers"]).startswith("Nicht als PDF/A möglich: Schriften fehlen")
