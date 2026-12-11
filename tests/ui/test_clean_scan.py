"""«Scan aufräumen» through the real window and worker."""

import sys
from pathlib import Path

import pymupdf
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from test_editing import data, win  # noqa: F401
from test_reading import opened

from pdfunleashed.domain.page_range import describe
from pdfunleashed.ui.clean_dialog import CleanDialog

sys.path.insert(0, str(Path(__file__).parents[1] / "integration"))
from test_scan_clean import scan


def test_clean(qtbot, win, tmp_path):  # noqa: F811
    doc = pymupdf.open()
    for picture in (scan(2), scan(empty=True), scan(paper=220), scan()):
        p = doc.new_page()
        p.insert_image(p.rect, stream=picture, keep_proportion=False)
    doc.save(tmp_path / "Scan.pdf")
    view = opened(qtbot, win, tmp_path / "Scan.pdf")
    seen = []

    def look():
        d = QApplication.activeModalWidget()
        if not isinstance(d, CleanDialog) or not d.picture._pixmap:
            QTimer.singleShot(50, look)
            return
        seen.append((d.straight.isChecked(), d.blank.isChecked(), d.white.isChecked()))
        seen.append(d.picture.page)
        seen.append(d.picture._change[0])
        d.before.setChecked(True)
        seen.append(d.picture._change)
        d.white.setChecked(True)
        seen.append(d.values())
        d.grab().save(str(tmp_path / "d.png"))
        d.ok.click()

    QTimer.singleShot(50, look)
    win.actions_["clean_scan"].trigger()
    qtbot.waitUntil(lambda: view.canvas.page_count == 3 and not view.busy, timeout=20000)
    assert seen[:4] == [(True, True, False), 0, "clean", None]
    assert [p[0] for p in seen[4][0]] == [0, 2] and seen[4][1] == [1]
    win.message._action.click()
    qtbot.waitUntil(lambda: view.canvas.page_count == 4, timeout=20000)


def test_nothing_to_do(qtbot, win, tmp_path):  # noqa: F811
    doc = pymupdf.open()
    doc.new_page().insert_text((60, 60), "Kein Scan")
    doc.save(tmp_path / "a.pdf")
    opened(qtbot, win, tmp_path / "a.pdf")
    win.actions_["clean_scan"].trigger()
    qtbot.waitUntil(lambda: "keine Scans" in win.message.text(), timeout=10000)


def test_describe():
    assert describe([4, 0, 1, 2]) == "1-3, 5"


def test_turning_freely(qtbot, win, tmp_path):  # noqa: F811
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from pdfunleashed.ui.turn_dialog import TurnDialog

    doc = pymupdf.open()
    for _ in range(2):
        p = doc.new_page()
        p.insert_image(p.rect, stream=scan(2), keep_proportion=False)
    doc.save(tmp_path / "Scan.pdf")
    view = opened(qtbot, win, tmp_path / "Scan.pdf")
    d = TurnDialog(view)
    d.show()
    qtbot.waitUntil(lambda: d.picture._pixmap is not None, timeout=10000)
    assert not d.ok.isEnabled()
    d.slider.setValue(35)
    assert d.angle == 3.5 and d.picture.angle == 3.5 and d.ok.isEnabled()
    centre = d.picture.page_rect().center().toPoint()
    QTest.mousePress(d.picture, Qt.MouseButton.LeftButton, pos=centre + QPoint(100, 0))
    QTest.mouseMove(d.picture, centre + QPoint(100, 10))
    QTest.mouseRelease(d.picture, Qt.MouseButton.LeftButton, pos=centre + QPoint(100, 10))
    assert 8 < d.angle < 10.5  # about 5.7 degrees further
    d.auto.click()
    qtbot.waitUntil(lambda: abs(d.angle + 2) < 0.3, timeout=10000)
    d.grab().save(str(tmp_path / "turn.png"))
    d.ok.click()
    assert d.chosen == [0]
    view.change("turn", pages=d.chosen, angle=d.angle)
    qtbot.waitUntil(lambda: view.state["undo"] == "Seiten drehen", timeout=15000)
    QTimer.singleShot(200, lambda: QApplication.activeModalWidget().reject())
    win.actions_["turn"].trigger()  # the button opens the dialog
    qtbot.wait(300)


def test_a_straight_page_is_set_back_to_zero(qtbot, win, tmp_path):  # noqa: F811
    from pdfunleashed.ui.turn_dialog import TurnDialog

    doc = pymupdf.open()
    doc.new_page().insert_textbox((72, 72, 500, 700), "Gerade Zeilen mit Text. " * 30)
    doc.save(tmp_path / "Text.pdf")
    d = TurnDialog(opened(qtbot, win, tmp_path / "Text.pdf"))
    d.show()
    d.field.setValue(-6.9)
    d.auto.click()
    qtbot.waitUntil(lambda: d.angle == 0, timeout=10000)
    assert "gerade" in d.hint.text() and not d.ok.isEnabled() and not d.error.isVisible()
    d.reject()
