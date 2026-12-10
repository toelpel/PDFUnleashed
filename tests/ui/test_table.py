"""«Tabelle übernehmen» through the real window and worker."""

import pymupdf
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog
from test_editing import data, win  # noqa: F401
from test_page_editing import drag

from pdfunleashed.ui.table_dialog import TableDialog

LEFT = Qt.MouseButton.LeftButton


@pytest.fixture
def view(qtbot, win, tmp_path):  # noqa: F811
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    for r, row in enumerate((("Artikel", "Preis"), ("Brot", "3.20"), ("Milch", "1.90"))):
        for c, text in enumerate(row):
            p.insert_text((80 + 120 * c, 115 + 25 * r), text)
    doc.save(tmp_path / "Liste.pdf")
    win.open_path(tmp_path / "Liste.pdf")
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    v = win.current_view()
    qtbot.waitUntil(lambda: v.canvas._rendered_once, timeout=15000)
    return v


@pytest.fixture
def dialog(qtbot, win, view):  # noqa: F811
    win.ribbon.set_tab("extras")
    win.actions_["table"].trigger()  # no area yet: asks for one
    assert win._tool == "area" and "Rahmen" in win.message._text.text()
    drag(view, (70, 95), (270, 180))
    qtbot.waitUntil(lambda: view.layer.area is not None, timeout=5000)
    n, box = view.layer.area
    d = TableDialog(win, view, n, list(box))
    d.show()
    qtbot.waitUntil(lambda: d.table.rowCount() == 3, timeout=15000)
    yield d
    d.reject()


def test_copy(dialog):
    dialog.table.item(1, 1).setText("3.50")  # corrected by hand
    dialog.copy_button.click()
    assert QGuiApplication.clipboard().text() == "Artikel\tPreis\nBrot\t3.50\nMilch\t1.90"


def test_csv(dialog, tmp_path, monkeypatch):
    out = tmp_path / "out.csv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a: (str(out), ""))
    dialog.save_button.click()
    assert out.read_text("utf-8-sig") == "Artikel;Preis\nBrot;3.20\nMilch;1.90\n"


def test_correct_the_grid(dialog):
    grid = dialog.grid
    line = next(i for i, x in enumerate(grid.xs) if 0 < i < len(grid.xs) - 1)
    at = grid.to_view(grid.xs[line], grid.ys[0]).toPoint() + QPoint(0, 20)
    QTest.mouseClick(grid, LEFT, pos=at)
    assert grid.chosen[0] in "xy"
    grid.chosen = ("x", line)
    before = grid.xs[line]
    QTest.keyClick(grid, Qt.Key.Key_Right)
    assert grid.xs[line] == before + 1
    QTest.keyClick(grid, Qt.Key.Key_Delete)
    assert dialog._read()[1] == ["Brot 3.20"]
    grid.add("x", before)
    assert dialog._read()[1] == ["Brot", "3.20"]
    grid.add_in_gap("y")
    assert dialog.table.rowCount() == 4


def test_lines_are_pulled(dialog):
    grid = dialog.grid
    a = grid.to_view(grid.xs[1], (grid.ys[0] + grid.ys[1]) / 2).toPoint()
    QTest.mousePress(grid, LEFT, pos=a)
    QTest.mouseMove(grid, a + QPoint(15, 0))
    QTest.mouseRelease(grid, LEFT, pos=a + QPoint(15, 0))
    assert grid.to_view(grid.xs[1], 0).x() == pytest.approx(QPointF(a).x() + 15, abs=1.5)
