"""«Datei verkleinern» through the real window and worker."""

import io

import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QFileDialog
from test_editing import data, win  # noqa: F401

from pdfunleashed.ui.shrink_dialog import ShrinkDialog


@pytest.fixture
def scan(qtbot, win, tmp_path):  # noqa: F811
    buf = io.BytesIO()
    Image.effect_noise((200, 150), 60).resize((1600, 1200)).convert("RGB").save(buf, "PNG")
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Ohne Bild")
    doc.new_page().insert_image((50, 50, 450, 350), stream=buf.getvalue())
    doc.save(tmp_path / "Fotos.pdf")
    win.open_path(tmp_path / "Fotos.pdf")
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    view = win.current_view()
    qtbot.waitUntil(lambda: view.canvas._rendered_once, timeout=15000)
    return view


def test_shrink(qtbot, win, scan, monkeypatch):  # noqa: F811
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda _p, _t, name, kinds: (name, kinds))
    seen = []

    def look():
        d = QApplication.activeModalWidget()
        if not isinstance(d, ShrinkDialog) or len(d._results) < 3 or not d.picture._pixmap:
            QTimer.singleShot(50, look)
            return
        seen.append((d.level, d.picture.page, d.ok.isEnabled(), d._notes["small"][0].text()))
        d.choices["small"].click()
        seen.append(d.result_text())
        d.ok.click()

    QTimer.singleShot(50, look)
    win.actions_["shrink"].trigger()
    out = scan.path.with_name("Fotos klein.pdf")
    qtbot.waitUntil(out.exists, timeout=20000)
    assert seen[0][:3] == ("good", 1, True) and "kleiner" in seen[0][3]
    assert out.stat().st_size < scan.path.stat().st_size / 4
    assert "Ohne Bild" in pymupdf.open(out)[0].get_text()
    assert not scan.state["dirty"]


def test_cancel_leaves_nothing(qtbot, win, scan):  # noqa: F811
    def look():
        d = QApplication.activeModalWidget()
        if isinstance(d, ShrinkDialog):
            d.reject()
        else:
            QTimer.singleShot(50, look)

    QTimer.singleShot(50, look)
    win.actions_["shrink"].trigger()
    qtbot.waitUntil(lambda: not list(scan.folder.glob("small-*")), timeout=15000)
