"""Finding the way through documents: back, two pages, page colours, presenting, resuming."""

import pymupdf
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from test_editing import data, win  # noqa: F401
from test_window import make_window

LEFT = Qt.MouseButton.LeftButton


@pytest.fixture
def book(tmp_path):
    doc = pymupdf.open()
    for n in range(9):
        doc.new_page(width=420, height=595).insert_text((60, 80), f"Seite {n + 1}")
    doc[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(50, 60, 200, 90), "page": 6,
                        "to": pymupdf.Point(0, 100)})  # fmt: skip
    doc[0].draw_rect((0, 300, 420, 595), fill=(0, 0, 0))
    doc.save(tmp_path / "Buch.pdf")
    return tmp_path / "Buch.pdf"


def opened(qtbot, w, path):
    w.open_path(path)
    qtbot.waitUntil(lambda: len(w.views()) == 1, timeout=15000)
    view = w.current_view()
    qtbot.waitUntil(lambda: view.canvas._rendered_once, timeout=15000)
    return view


@pytest.fixture
def view(qtbot, win, book):  # noqa: F811
    return opened(qtbot, win, book)


def test_back_after_a_link(qtbot, win, view):  # noqa: F811
    c, a = view.canvas, win.actions_
    qtbot.waitUntil(lambda: bool(c._pages[0].links), timeout=5000)
    c.verticalScrollBar().setValue(20)
    start = c.verticalScrollBar().value()
    assert not a["back"].isEnabled()
    win._follow(view, c._pages[0].links[0])
    assert c.current_page == 6
    win.status.page_entered.emit(2)
    assert c.current_page == 2
    a["back"].trigger()
    assert c.current_page == 6
    QTest.mouseClick(c.viewport(), Qt.MouseButton.BackButton)
    assert c.current_page == 0 and abs(c.verticalScrollBar().value() - start) < 3
    assert not a["back"].isEnabled() and a["forward"].isEnabled()
    a["forward"].trigger()
    assert c.current_page == 6


def test_link_preview(qtbot, win, view):  # noqa: F811
    c = view.canvas
    qtbot.waitUntil(lambda: bool(c._pages[0].links), timeout=5000)
    x, y = c.page_matrix(0).apply(100, 75)
    QTest.mouseMove(c.viewport(), QPointF(x, y).toPoint())
    c.peek.point_at(c._link_at(QPointF(x, y)))
    qtbot.waitUntil(c.peek.isVisible, timeout=5000)
    assert c.peek.pixmap().width() > 100
    c.peek.point_at(None)
    assert not c.peek.isVisible()


@pytest.mark.parametrize("continuous", [True, False])
def test_two_pages(win, view, continuous):  # noqa: F811
    c = view.canvas
    c.set_continuous(continuous)
    c.set_spread("pair")
    c.set_fit("page")
    a, b = c.page_rect(0), c.page_rect(1)
    assert a.top() == b.top() and 0 < b.left() - a.right() < 6
    assert c.page_at(b.center()) == 1
    n, x, _ = c._viewport_to_display(b.center())
    assert n == 1 and x == pytest.approx(210, abs=2)
    win.actions_["next"].trigger()
    assert c.current_page in (2, 3) and {2, 3} <= set(c.visible_pages())
    win.actions_["last"].trigger()
    assert 8 in c.visible_pages()
    c.set_spread("book")
    c.go_to_page(0)
    assert list(c.row(0)) == [0] and list(c.row(1)) == [1, 2] and list(c.row(8)) == [7, 8]
    assert c.page_rect(0).left() > c.viewport().width() / 2 - 4  # the title page is on the right


def test_page_colours(qtbot, win, view):  # noqa: F811
    c = view.canvas
    c.set_fit("page")
    qtbot.wait(300)

    def colour(y):
        return (
            c.viewport()
            .grab()
            .toImage()
            .pixelColor(QPointF(*c.page_matrix(0).apply(380, y)).toPoint())
        )

    assert colour(40).name() == "#ffffff"
    c.set_colours("night")
    assert colour(40).lightness() < 40 and colour(400).lightness() > 240
    c.set_colours("sepia")
    assert 215 < colour(40).lightness() < 250 and colour(400).lightness() < 10
    win.actions_["edit_tool"].trigger()
    assert colour(40).name() == "#ffffff"  # true colours while editing


def test_pictures_keep_their_colours_at_night(qtbot, win, tmp_path):  # noqa: F811
    doc, red = pymupdf.open(), pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 20, 20))
    red.set_rect(red.irect, (200, 30, 30))
    page = doc.new_page()
    page.insert_image((100, 100, 200, 200), pixmap=red)
    page = doc.new_page()
    page.insert_image(page.rect, pixmap=red, keep_proportion=False)  # a scan is text, not a photo
    doc.save(tmp_path / "bild.pdf")
    win.open_path(tmp_path / "bild.pdf")
    qtbot.waitUntil(lambda: bool(win.current_view()), timeout=20000)
    c = win.current_view().canvas
    c.set_fit("page")
    c.set_colours("night")

    def colour(n, x, y):
        spot = QPointF(*c.page_matrix(n).apply(x, y)).toPoint()
        return c.viewport().grab().toImage().pixelColor(spot)

    qtbot.waitUntil(lambda: colour(0, 150, 150).red() > 180, timeout=20000)
    assert colour(0, 50, 50).lightness() < 40
    c.go_to_page(1)
    qtbot.waitUntil(lambda: 0 < colour(1, 150, 150).red() < 90, timeout=20000)


def test_hint_leaves_with_its_document(qtbot, win, view, tmp_path):  # noqa: F811
    doc, grey = pymupdf.open(), pymupdf.Pixmap(pymupdf.csGRAY, (0, 0, 20, 20))
    grey.clear_with(200)
    page = doc.new_page()
    page.insert_image(page.rect, pixmap=grey, keep_proportion=False)
    doc.save(tmp_path / "scan.pdf")
    win.open_path(tmp_path / "scan.pdf")
    qtbot.waitUntil(lambda: win.message.isVisible() and "Scan" in win.message.text(), timeout=20000)
    win.tabs.setCurrentIndex(0)
    assert not win.message.isVisible()


def test_presenting(qtbot, win, view):  # noqa: F811
    c, a = view.canvas, win.actions_
    a["present"].trigger()
    assert win.isFullScreen() and c.presenting and not win.ribbon.isVisible()
    QTest.keyClick(c, Qt.Key.Key_Right)
    assert c.current_page == 1
    QTest.mouseClick(c.viewport(), LEFT)
    assert c.current_page == 2 and list(c.visible_pages()) == [2]
    QTest.mouseClick(c.viewport(), Qt.MouseButton.RightButton)
    assert c.current_page == 1
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert not win.isFullScreen() and not c.presenting and not a["present"].isChecked()
    assert win.ribbon.isVisible() and len(c.visible_pages()) >= 1 and c._continuous


def test_resuming(qtbot, qapp, data, book):  # noqa: F811
    w = make_window(qapp, data)
    w.show()
    view = opened(qtbot, w, book)
    view.canvas.go_to_page(5, 50)
    w.close()
    w = make_window(qapp, data)
    w.show()
    assert w.empty._resume.isVisible() and "Buch" in w.empty._resume.text()
    w.empty._resume.click()
    qtbot.waitUntil(lambda: len(w.views()) == 1, timeout=15000)
    c = w.current_view().canvas
    qtbot.waitUntil(lambda: c.current_page == 5, timeout=5000)
    assert "Seite 6" in w.message.text()
    w.message._action.click()
    assert c.current_page == 0
    w.close()
