"""Searching the open documents or a whole folder."""

import shutil

import pytest
from test_editing import data, open_copy, settle, win  # noqa: F401

from pdfunleashed.ui.file_search import FileSearchDialog, pdfs_in


@pytest.fixture
def folder(tmp_path, fixtures):
    root = tmp_path / "Ablage"
    (root / "2026").mkdir(parents=True)
    shutil.copyfile(fixtures / "outline_50_pages.pdf", root / "Bericht.pdf")
    shutil.copyfile(fixtures / "base14_text.pdf", root / "2026" / "Rechnung.PDF")
    shutil.copyfile(fixtures / "scan_page.pdf", root / "2026" / "Scan.pdf")
    shutil.copyfile(fixtures / "encrypted.pdf", root / "Geheim.pdf")
    (root / "Notiz.txt").write_text("Kapitel 7")
    return root


def test_the_pdfs_of_a_folder(folder):
    assert [p.name for p in pdfs_in(folder, True)] == [
        "Bericht.pdf", "Geheim.pdf", "Rechnung.PDF", "Scan.pdf"]  # fmt: skip
    assert [p.name for p in pdfs_in(folder, False)] == ["Bericht.pdf", "Geheim.pdf"]
    assert len(pdfs_in(folder, True, limit=2)) == 2


def search(qtbot, dialog, query):
    dialog.field.setText(query)
    dialog.start()
    qtbot.waitUntil(lambda: dialog.go.isVisible(), timeout=30000)


def test_a_folder_is_searched_and_a_hit_opens_on_its_page(qtbot, win, folder):  # noqa: F811
    win.actions_["search_files"].trigger()
    dialog = win._file_search
    assert isinstance(dialog, FileSearchDialog) and dialog.isVisible()
    dialog.set_folder(folder)
    search(qtbot, dialog, "Rechnung")
    assert dialog.results.topLevelItemCount() == 1
    item = dialog.results.topLevelItem(0)
    assert item.text(0).startswith("Rechnung.PDF")
    status = dialog.status.text()
    assert "1 Treffer in 1 von 4 Dateien" in status
    assert "1 ohne Text (Scan)" in status and "1 mit Passwort" in status
    search(qtbot, dialog, "Kapitel 7")
    hit = dialog.results.topLevelItem(0).child(0)
    assert hit.text(0).startswith("S. 7: … ") and "«Kapitel 7»" in hit.text(0)
    dialog.results.itemActivated.emit(hit, 0)
    qtbot.waitUntil(lambda: win.current_view() is not None
                    and win.current_view().search.isVisible(), timeout=15000)  # fmt: skip
    view = win.current_view()
    assert view.path.name == "Bericht.pdf"
    qtbot.waitUntil(lambda: view.search.count.text().startswith("1 von 1"), timeout=15000)
    assert view.canvas.current_page == 6


def test_open_documents_are_searched_with_their_changes(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("base14_text")
    view.change("blank", at=0, width=595, height=842, count=1)
    settle(qtbot, win)
    win.actions_["search_files"].trigger()
    dialog = win._file_search
    assert dialog.place.currentData() == "open"
    search(qtbot, dialog, "Rechnung")
    hit = dialog.results.topLevelItem(0).child(0)
    assert hit.text(0).startswith("S. 2: ")  # the unsaved new first page counts
    dialog.halt()
    dialog.close()


def test_a_thick_file_comes_in_parts(qtbot, win, tmp_path):  # noqa: F811
    import pymupdf

    root = tmp_path / "Dick"
    root.mkdir()
    doc = pymupdf.open()
    for n in range(230):
        doc.new_page().insert_text((72, 72), "Grundbuch" if n in (5, 150, 220) else "Text")
    doc.save(root / "Akten.pdf")
    win.actions_["search_files"].trigger()
    dialog = win._file_search
    dialog.set_folder(root)
    search(qtbot, dialog, "Grundbuch")
    item = dialog.results.topLevelItem(0)
    assert item.text(0) == "Akten.pdf  (3)"
    assert [item.child(i).text(0)[:6] for i in range(3)] == ["S. 6: ", "S. 151", "S. 221"]
    assert dialog.status.text().startswith("3 Treffer in 1 von 1 Dateien")
    assert "ohne Text" not in dialog.status.text()
    dialog.close()
