"""Files inside the document, through the real window and worker."""

import pymupdf
from PySide6.QtWidgets import QFileDialog
from test_editing import data, win  # noqa: F401
from test_reading import opened

from pdfunleashed.ui.side_panel import ATTACHMENTS


def names(view):
    items = view.side.attachments.list
    return [items.item(n).text().splitlines()[0] for n in range(items.count())]


def test_attachments(qtbot, win, tmp_path, monkeypatch):  # noqa: F811
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 60), "Text")
    doc.embfile_add("rechnung.xml", b"<a/>", filename="../../rechnung.xml")
    page.add_file_annot((100, 100), b"am Rand", "notiz.txt")
    doc.save(tmp_path / "a.pdf")
    view = opened(qtbot, win, tmp_path / "a.pdf")
    win.actions_["attachments"].trigger()
    assert view.side.current == ATTACHMENTS
    qtbot.waitUntil(lambda: len(names(view)) == 2, timeout=9000)
    panel = view.side.attachments
    asked = []

    def target(_parent, _title, start, _kinds):
        asked.append(start)
        return str(tmp_path / f"neu{len(asked)}{start[-4:]}"), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", target)
    for row in range(2):
        panel.list.setCurrentRow(row)
        assert panel.remove.isEnabled() == (row == 0)
        panel.save.click()
        qtbot.waitUntil(lambda n=row: len(list(tmp_path.glob("neu*"))) == n + 1, timeout=9000)
    assert asked[0] == str(tmp_path / "rechnung.xml")  # no way out of the folder
    assert (tmp_path / "neu1.xml").read_bytes() == b"<a/>"
    assert (tmp_path / "neu2.txt").read_bytes() == b"am Rand"

    other = tmp_path / "rechnung.xml"
    other.write_bytes(b"anders")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_a: ([str(other)], ""))
    panel.add.click()
    qtbot.waitUntil(lambda: len(names(view)) == 3 and not view.busy, timeout=9000)
    assert "rechnung (2).xml" in names(view)
    panel.list.setCurrentRow(names(view).index("rechnung.xml") if "rechnung.xml" in names(view)
                             else 0)  # fmt: skip
    panel.remove.click()
    qtbot.waitUntil(lambda: len(names(view)) == 2 and not view.busy, timeout=9000)
    win.save(view)
    qtbot.waitUntil(lambda: not view.state["dirty"], timeout=9000)
    with pymupdf.open(tmp_path / "a.pdf") as saved:
        assert saved.embfile_names() == ["rechnung (2).xml"]
        assert saved.embfile_get(0) == b"anders"
    for _ in range(2):
        view.change("undo")
        qtbot.waitUntil(lambda: not view.busy, timeout=9000)
    qtbot.waitUntil(lambda: len(names(view)) == 2, timeout=9000)
