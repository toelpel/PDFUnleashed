"""«Dokument neu aufbauen» through the real window and worker."""

import pymupdf
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QFileDialog
from test_editing import data, win  # noqa: F401

from pdfunleashed.ui.rebuild_dialog import RebuildDialog


def opened(qtbot, win, doc, path):  # noqa: F811
    doc.save(path)
    win.open_path(path)
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    view = win.current_view()
    qtbot.waitUntil(lambda: view.canvas._rendered_once, timeout=15000)
    return view


@pytest.fixture
def view(qtbot, win, tmp_path):  # noqa: F811
    doc = pymupdf.open()
    for n in range(2):
        doc.new_page().insert_htmlbox((60, 80, 500, 700), f"<p>{f'Satz {n} im Absatz. ' * 60}</p>")
    return opened(qtbot, win, doc, tmp_path / "Text.pdf")


def test_rebuild(qtbot, win, view, monkeypatch):  # noqa: F811
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda _p, _t, name, kinds: (name, kinds))
    seen = []

    def look():
        d = QApplication.activeModalWidget()
        if not isinstance(d, RebuildDialog) or not d.result_ or not d.new._pixmap:
            QTimer.singleShot(50, look)
            return
        seen.append((len(d.result_["pages"]), d.notes.text()))
        if len(seen) == 1:
            d.new._pixmap = None
            d.scale.setCurrentIndex(2)
            assert not d.ok.isEnabled()
            QTimer.singleShot(50, look)
        else:
            d.ok.click()

    QTimer.singleShot(50, look)
    win.actions_["rebuild"].trigger()
    out = view.path.with_name("Text neu.pdf")
    qtbot.waitUntil(lambda: len(win.views()) == 2, timeout=20000)
    assert win.current_view().path == out
    assert seen[0][0] == 1 and seen[1][0] > 1  # larger letters need more pages
    assert "Alle Zeichen" in seen[0][1]
    assert "Satz 1" in pymupdf.open(out)[-1].get_text()
    assert not view.state["dirty"]
    qtbot.waitUntil(lambda: not (view.folder / "rebuilt.pdf").exists(), timeout=15000)


def test_nothing_to_rebuild(qtbot, win, tmp_path):  # noqa: F811
    doc = pymupdf.open()
    doc.new_page().draw_circle((200, 200), 50)
    opened(qtbot, win, doc, tmp_path / "Leer.pdf")
    seen = []

    def look():
        d = QApplication.activeModalWidget()
        if not isinstance(d, RebuildDialog) or d.error.isHidden():
            QTimer.singleShot(50, look)
            return
        seen.append((d.error.text(), d.ok.isEnabled()))
        d.reject()

    QTimer.singleShot(50, look)
    win.actions_["rebuild"].trigger()
    assert "Text erkennen" in seen[0][0] and not seen[0][1]
