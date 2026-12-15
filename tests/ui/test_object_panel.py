"""Exact position and size, lining up and spreading out, through the real window and worker."""

from itertools import pairwise

import pymupdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_editing import data, open_copy, settle, win  # noqa: F401
from test_page_editing import drag, page, ready  # noqa: F401

from pdfunleashed.ui.edit_layer import Ref
from pdfunleashed.ui.object_panel import MM, aligned, spread


def draw(qtbot, win, view, *boxes):  # noqa: F811
    for x0, y0, x1, y1 in boxes:
        win.actions_["rect"].trigger()
        drag(view, (x0, y0), (x1, y1))
        ready(qtbot, win)


def rects(view):
    return sorted(o["rect"] for o in view.layer.contents(0)["objects"])


def saved_rects(qtbot, win, view):  # noqa: F811
    win.actions_["save"].trigger()
    qtbot.waitUntil(lambda: not view.state["dirty"], timeout=15000)
    with pymupdf.open(view.path) as doc:
        drawn = [d["rect"] for d in doc[0].get_drawings() if d.get("fill") or d.get("color")]
    return sorted((round(r.x0), round(r.y0), round(r.x1), round(r.y1)) for r in drawn)


def type_into(field, value):
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, f"{value:.1f}".replace(".", field.locale().decimalPoint()))
    QTest.keyClick(field, Qt.Key.Key_Return)


def test_the_panel_opens_on_request(qtbot, win, page):  # noqa: F811
    assert page.panel.isHidden()
    draw(qtbot, win, page, (100, 560, 200, 620))
    assert page.style_bar.buttons["object_panel"].isVisible()
    win.actions_["object_panel"].trigger()
    assert not page.panel.isHidden()
    assert page.panel.geometry.isVisibleTo(page.panel)
    assert page.panel.x.value() == pytest.approx(100 * MM, abs=0.8)
    assert page.panel.w.value() == pytest.approx(100 * MM, abs=0.8)
    page.panel.closed.emit()
    assert page.panel.isHidden() and not win.actions_["object_panel"].isChecked()


def test_type_an_exact_place(qtbot, win, page):  # noqa: F811
    draw(qtbot, win, page, (100, 560, 200, 620))
    win.actions_["object_panel"].trigger()
    page.panel.ratio.setChecked(False)
    type_into(page.panel.x, 50.0)
    ready(qtbot, win)
    assert page.state["undo"] == "Position und Grösse ändern"
    assert rects(page)[0][0] == pytest.approx(50 / MM, abs=1)
    assert len(page.layer.selection) == 1  # still selected for the next number
    type_into(page.panel.w, 50.0)
    ready(qtbot, win)
    x0, y0, x1, y1 = rects(page)[0]
    assert (x1 - x0, y1 - y0) == pytest.approx((50 / MM, 60), abs=1.5)
    saved = saved_rects(qtbot, win, page)
    assert saved == [pytest.approx((x0, y0, x1, y1), abs=1.5)]


def test_the_ratio_is_kept(qtbot, win, page):  # noqa: F811
    draw(qtbot, win, page, (100, 560, 200, 610))
    win.actions_["object_panel"].trigger()
    assert not page.panel.ratio.isChecked()  # shapes start free, pictures keep it
    page.panel.ratio.setChecked(True)
    type_into(page.panel.w, 200 * MM)
    ready(qtbot, win)
    x0, y0, x1, y1 = rects(page)[0]
    assert (x1 - x0, y1 - y0) == pytest.approx((200, 100), abs=1.5)


def test_line_up_and_spread_out(qtbot, win, page):  # noqa: F811
    draw(qtbot, win, page, (100, 560, 140, 600), (170, 620, 230, 650), (400, 580, 440, 640))
    page.layer.select([Ref(0, "object", o["id"]) for o in page.layer.contents(0)["objects"]])
    win.actions_["object_panel"].trigger()
    assert page.panel.spread.isVisibleTo(page.panel)
    assert not page.panel.geometry.isVisibleTo(page.panel)
    page.panel.aligns["top"].click()
    ready(qtbot, win)
    assert page.state["undo"] == "Position und Grösse ändern"
    assert {round(r[1]) for r in rects(page)} == {560}
    page.panel.spread.findChildren(type(page.panel.aligns["top"]))[0].click()
    ready(qtbot, win)
    boxes = rects(page)
    gaps = [b[0] - a[2] for a, b in pairwise(boxes)]
    assert gaps[0] == pytest.approx(gaps[1], abs=1)
    assert boxes[0][0] == pytest.approx(100, abs=1) and boxes[-1][2] == pytest.approx(440, abs=1)
    assert saved_rects(qtbot, win, page) == [pytest.approx(b, abs=1.5) for b in boxes]
    win.actions_["undo"].trigger()
    ready(qtbot, win)
    assert {round(r[1]) for r in rects(page)} == {560}


def test_one_thing_lines_up_on_the_page(qtbot, win, page):  # noqa: F811
    draw(qtbot, win, page, (100, 560, 200, 620))
    win.actions_["object_panel"].trigger()
    page.panel.aligns["center"].click()
    ready(qtbot, win)
    x0, _, x1, _ = rects(page)[0]
    width = page.canvas.page_size(0)[0]
    assert (x0 + x1) / 2 == pytest.approx(width / 2, abs=1)


def test_comments_are_explained(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("base14_text")
    win.ribbon.set_tab("edit")
    ready(qtbot, win)
    win.actions_["object_panel"].trigger()
    assert "Bild" in view.panel.hint.text()
    assert not view.panel.lining.isVisibleTo(view.panel)


def test_alignment_arithmetic():
    assert aligned((10, 10, 20, 30), (0, 0, 100, 100), "right") == (90, 10, 100, 30)
    assert aligned((10, 10, 20, 30), (0, 0, 100, 100), "middle") == (10, 40, 20, 60)
    assert spread([(0, 0, 10, 5), (12, 0, 22, 5), (90, 0, 100, 5)], "across")[1] == (45, 0, 55, 5)
