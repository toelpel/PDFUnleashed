"""Export as a Word document through the real window and worker."""

import zipfile

import pymupdf
from test_editing import data, win  # noqa: F401
from test_page_dialogs import answer, saving  # noqa: F401
from test_reading import opened

from pdfunleashed.ui import page_dialogs


def test_export(qtbot, win, tmp_path, answer, saving):  # noqa: F811
    doc = pymupdf.open()
    for n in range(3):
        doc.new_page().insert_text((60, 160), f"Text auf Seite {n + 1}")
    doc.save(tmp_path / "a.pdf")
    opened(qtbot, win, tmp_path / "a.pdf")

    def fill(d):
        assert not d.hint.isVisibleTo(d)
        d.format.setCurrentIndex(d.format.findData("docx"))
        assert d.hint.isVisibleTo(d) and not d.dpi.isVisibleTo(d)

    answer(page_dialogs.ExportDialog, fill)
    win.actions_["export"].trigger()
    qtbot.waitUntil(lambda: any(saving.glob("[!.]*.docx")), timeout=15000)
    with zipfile.ZipFile(next(saving.glob("[!.]*.docx"))) as z:
        assert b"Text auf Seite 3" in z.read("word/document.xml")
    qtbot.waitUntil(lambda: "Exportiert" in win.message.text(), timeout=5000)
