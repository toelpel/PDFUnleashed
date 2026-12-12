"""Two documents side by side."""

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_editing import data, open_copy, settle, win  # noqa: F401


def test_two_documents_side_by_side(qtbot, win, open_copy):  # noqa: F811
    first = open_copy("base14_text", "Offerte")
    assert not win.actions_["side_by_side"].isEnabled()
    second = open_copy("outline_50_pages", "Vertrag")
    third = open_copy("flat_form", "Formular")
    win.tabs.setCurrentIndex(0)
    assert first.side.isVisible()
    win.actions_["side_by_side"].trigger()
    assert win._pair is second and win.beside.isVisible()
    # No sidebars while two are shown; the setting itself stays.
    assert not first.side.isVisible() and not second.side.isVisible()
    assert win._settings["sidebar"] is True
    assert win.stack.currentWidget() is first and win.current_view() is first
    assert first.isVisible() and second.isVisible()
    # A click into the right one makes it the current document; the left one stays.
    QTest.mouseClick(second.canvas.viewport(), Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: win.current_view() is second, timeout=5000)
    assert win.stack.currentWidget() is first and first.isVisible()
    win.actions_["fit_width"].trigger()  # acts on the current one only
    # Another tab replaces the left one.
    win.tabs.setCurrentIndex(2)
    assert win.stack.currentWidget() is third and win._pair is second
    assert not first.isVisible()
    # Back to one document.
    win.actions_["side_by_side"].trigger()
    assert win._pair is None and not win.beside.isVisible()
    assert win.stack.currentWidget() is third
    assert third.side.isVisible() and win.actions_["sidebar"].isChecked()
    assert second.parent() is win.stack


def test_closing_the_left_one_of_three(qtbot, win, open_copy):  # noqa: F811
    first = open_copy("base14_text", "Offerte")
    second = open_copy("outline_50_pages", "Vertrag")
    third = open_copy("flat_form", "Formular")
    win._show_beside(third, left=first)
    win.close_tab(win.views().index(first))
    settle(qtbot, win)
    assert win._pair is third and win.stack.currentWidget() is second
    assert second.isVisible() and third.isVisible()
    assert win.current_view() is second


def test_closing_one_of_the_two(qtbot, win, open_copy):  # noqa: F811
    first = open_copy("base14_text", "Offerte")
    second = open_copy("outline_50_pages", "Vertrag")
    win._show_beside(first)
    assert win.current_view() is second and win._pair is first
    win.close_tab(win.views().index(first))
    settle(qtbot, win)
    assert win._pair is None and win.views() == [second]
    assert win.stack.currentWidget() is second and not win.beside.isVisible()
    assert not win.actions_["side_by_side"].isChecked()


def test_beside_from_the_tab_menu(qtbot, win, open_copy):  # noqa: F811
    first = open_copy("base14_text", "Offerte")
    second = open_copy("outline_50_pages", "Vertrag")
    win.tabs.setCurrentIndex(0)
    menu = win._tab_menu_for(1)
    action = next(a for a in menu.actions() if a.text() == "Daneben anzeigen")
    action.trigger()
    menu.deleteLater()
    assert win._pair is second and win.current_view() is first


def test_scrolling_together(qtbot, win, open_copy):  # noqa: F811
    first = open_copy("outline_50_pages", "Fassung 1")
    second = open_copy("outline_50_pages", "Fassung 2")
    win._show_beside(second, left=first)
    for view in (first, second):
        qtbot.waitUntil(lambda v=view: v.canvas.page_count == 50, timeout=10000)
    assert not win._sync_scroll.isChecked()  # off unless asked for
    first.canvas.go_to_page(7)
    assert second.canvas.current_page == 0
    win._sync_scroll.trigger()
    assert win._settings["sync_scroll"] is True
    assert second.canvas.current_page == 7  # catches up at once
    first.canvas.go_to_page(20, 100)
    assert second.canvas.top_position()[0] == 20
    assert abs(second.canvas.top_position()[1] - first.canvas.top_position()[1]) < 2
    second.canvas.go_to_page(3)  # works the other way round too
    assert first.canvas.current_page == 3
    win._sync_scroll.trigger()
    first.canvas.go_to_page(30)
    assert second.canvas.current_page == 3
