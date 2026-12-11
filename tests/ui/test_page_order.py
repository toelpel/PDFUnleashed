"""Putting pages into another order with the mouse and the keyboard."""

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_editing import data, ids, open_copy, settle, win  # noqa: F401

LEFT = Qt.MouseButton.LeftButton


def drag_to(widget, pos):
    viewport, at = widget.viewport(), QPointF(pos)
    QApplication.sendEvent(
        viewport,
        QMouseEvent(QEvent.Type.MouseMove, at, viewport.mapToGlobal(at), Qt.MouseButton.NoButton,
                    LEFT, Qt.KeyboardModifier.NoModifier),
    )  # fmt: skip


def cell(pages, n):
    return pages.visualRect(pages.model().index(n, 0))


@pytest.fixture
def view(qtbot, win, open_copy):  # noqa: F811
    v = open_copy("outline_50_pages")
    qtbot.wait(100)
    return v


@pytest.mark.parametrize("grid", [True, False])
def test_pages_are_dragged_to_their_place(qtbot, win, view, grid):  # noqa: F811
    before = ids(view)
    if grid:
        win.ribbon.set_tab("pages")
    qtbot.wait(200)
    pages = view.grid if grid else view.thumbs
    start, end = cell(pages, 0).center(), cell(pages, 2)
    target = end.center() + (QPoint(20, 0) if grid else QPoint(0, 20))
    QTest.mousePress(pages.viewport(), LEFT, pos=start)
    drag_to(pages, start + QPoint(30, 30))
    drag_to(pages, start + QPoint(60, 60))
    drag_to(pages, target)
    assert pages._lifted == [0] and pages._drop_at == 3
    assert pages.viewport().cursor().shape() == Qt.CursorShape.ClosedHandCursor
    pages.viewport().grab()  # draws what is lifted
    QTest.mouseRelease(pages.viewport(), LEFT, pos=target)
    settle(qtbot, win)
    assert ids(view)[:4] == [before[1], before[2], before[0], before[3]]
    win.actions_["undo"].trigger()
    settle(qtbot, win)
    assert ids(view) == before


def test_escape_and_the_same_place_change_nothing(qtbot, win, view):  # noqa: F811
    win.ribbon.set_tab("pages")
    qtbot.wait(200)
    pages = view.grid
    start = cell(pages, 1).center()
    for how in ("escape", "same"):
        QTest.mousePress(pages.viewport(), LEFT, pos=start)
        drag_to(pages, start + QPoint(30, 0))
        drag_to(pages, start + QPoint(40, 0))
        assert pages._lifted == [1]
        if how == "escape":
            QTest.keyClick(pages, Qt.Key.Key_Escape)
            assert not pages._lifted
        QTest.mouseRelease(pages.viewport(), LEFT, pos=start + QPoint(40, 0))
    qtbot.wait(100)
    assert not view.state["dirty"] and not view.busy


def test_leaving_the_list_hands_over_to_the_system(qtbot, win, view, monkeypatch):  # noqa: F811
    win.ribbon.set_tab("pages")
    qtbot.wait(200)
    pages, out = view.grid, []
    monkeypatch.setattr(pages, "_drag_out", out.append)
    start = cell(pages, 1).center()
    QTest.mousePress(pages.viewport(), LEFT, pos=start)
    drag_to(pages, start + QPoint(30, 0))
    drag_to(pages, QPoint(60, -60))
    assert out == [[1]] and not pages._lifted


def test_pages_move_by_command(qtbot, win, view):  # noqa: F811
    before = ids(view)
    win.ribbon.set_tab("pages")
    view.grid.select_pages([1, 2])
    win.actions_["pages_later"].trigger()
    settle(qtbot, win)
    assert ids(view)[:5] == [before[0], before[3], before[1], before[2], before[4]]
    assert view.grid.selected_pages() == [2, 3]
    win.actions_["pages_earlier"].trigger()
    settle(qtbot, win)
    assert ids(view) == before
    view.grid.select_pages([0])
    assert not win.actions_["pages_earlier"].isEnabled()


def test_side_panel_stays_while_organising(qtbot, win, view):  # noqa: F811
    win.ribbon.set_tab("pages")
    assert view.side.isVisible() and win.actions_["sidebar"].isEnabled()
    view.thumbs.activated_page.emit(7)
    assert view.organizing and view.grid.selected_pages() == [7]
    win.actions_["sidebar"].trigger()
    assert not view.side.isVisible()


def test_overlays_have_their_own_cursor(win, view):  # noqa: F811
    view.canvas.viewport().setCursor(Qt.CursorShape.IBeamCursor)
    for bubble in (view.bubble, view.area_bubble):
        assert bubble.cursor().shape() == Qt.CursorShape.ArrowCursor
        for button in bubble.findChildren(type(bubble.layout().itemAt(0).widget())):
            assert button.cursor().shape() == Qt.CursorShape.ArrowCursor
