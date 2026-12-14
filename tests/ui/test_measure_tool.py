"""Measuring lengths and areas on the page, at the scale of a plan."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from test_editing import data, open_copy, settle, win  # noqa: F401
from test_page_editing import at, click, drag

from pdfunleashed.ui import dialogs

LEFT = Qt.MouseButton.LeftButton


@pytest.fixture
def view(qtbot, win, open_copy):  # noqa: F811
    v = open_copy("base14_text")
    settle(qtbot, win)
    return v


def test_a_length_at_full_size_and_on_a_plan(qtbot, win, view, monkeypatch):  # noqa: F811
    win.actions_["measure"].trigger()
    assert win.ribbon.tab == "extras" and win._tool == "measure"
    original = view.path.read_bytes()
    drag(view, (72, 300), (72 + 283.4646, 300))  # 10 cm on paper
    layer = view.canvas.measure
    assert [m.done for m in layer.items] == [True]
    assert layer.summary() == "10 cm"
    view.canvas.viewport().grab()  # draws line and label

    def known(dialog):
        dialog.known.setValue(5)  # that line is 5 m in reality
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(dialogs.ScaleDialog, "exec", known)
    win._set_scale()
    assert layer.scale.label() == "1:50"
    assert layer.summary() == "5 m"
    QGuiApplication.clipboard().clear()
    QTest.keyClick(view.canvas, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert QGuiApplication.clipboard().text() == "5 m"
    # Nothing is written into the document.
    assert not view.state["dirty"] and view.path.read_bytes() == original


def test_shift_makes_the_line_straight(qtbot, win, view):  # noqa: F811
    win.actions_["measure"].trigger()
    drag(view, (100, 300), (300, 310), Qt.KeyboardModifier.ShiftModifier)
    (m,) = view.canvas.measure.items
    assert m.points[-1][1] == pytest.approx(300, abs=0.5)


def test_an_area_is_closed_by_a_double_click(qtbot, win, view, monkeypatch):  # noqa: F811
    monkeypatch.setattr(dialogs.ScaleDialog, "exec", lambda d: (d.ratio.setCurrentText("1:100"),
                                                                d.accept(), d.result())[2])  # fmt: skip
    win._set_scale()
    win._use_measure("area")
    corners = [(100, 100), (100 + 72, 100), (100 + 72, 100 + 72), (100, 100 + 72)]
    vp = view.canvas.viewport()
    for x, y in corners:
        click(view, x, y)
        QTest.mouseMove(vp, at(view, x + 1, y + 1))
    QTest.mouseDClick(vp, LEFT, pos=at(view, *corners[-1]))
    (m,) = view.canvas.measure.items
    assert m.done and len(m.points) == 4
    assert view.canvas.measure.summary() == "6.45 m² · Umfang 10.16 m"
    view.canvas.viewport().grab()
    QTest.keyClick(view.canvas, Qt.Key.Key_Escape)  # lets go of it
    assert view.canvas.measure.selected is None and view.canvas.measure.items


def test_measurements_stay_when_another_tool_is_chosen(qtbot, win, view):  # noqa: F811
    win.actions_["measure"].trigger()
    drag(view, (72, 300), (300, 300))
    layer = view.canvas.measure
    vp = view.canvas.viewport()
    QTest.mousePress(vp, LEFT, pos=at(view, 72, 400))  # one that is not finished yet
    win.actions_["select"].trigger()
    assert [m.done for m in layer.items] == [True]
    assert layer.selected is None


def test_a_measurement_is_picked_up_changed_and_deleted(qtbot, win, view):  # noqa: F811
    win.actions_["measure"].trigger()
    layer = view.canvas.measure
    drag(view, (72, 300), (72 + 283.4646, 300), Qt.KeyboardModifier.AltModifier)
    drag(view, (72, 400), (172, 400), Qt.KeyboardModifier.AltModifier)
    first, second = layer.items
    assert layer.selected is second
    # Its end is dragged further: the same measurement gets longer, no new one is made.
    drag(
        view, (72 + 283.4646, 300), (72 + 2 * 283.4646 * 0.9, 300), Qt.KeyboardModifier.AltModifier
    )
    assert len(layer.items) == 2 and layer.selected is first
    assert layer.summary() == "18 cm"
    # Dragged by its line, it moves as a whole.
    drag(view, (200, 300), (200, 350), Qt.KeyboardModifier.AltModifier)
    assert first.points[0] == pytest.approx((72, 350), abs=1)
    assert layer.summary() == "18 cm"
    QTest.keyClick(view.canvas, Qt.Key.Key_Delete)
    assert layer.items == [second] and layer.selected is None
    # A click beside every measurement starts no new one and lets go.
    click(view, 400, 600)
    assert layer.items == [second]


def test_a_path_and_an_angle(qtbot, win, view):  # noqa: F811
    win._use_measure("path")
    assert win._measure_kinds["path"].isChecked()
    vp = view.canvas.viewport()
    points = [(100, 100), (100 + 72, 100), (100 + 72, 100 + 72)]
    for x, y in points:
        click(view, x, y, Qt.KeyboardModifier.AltModifier)
        QTest.mouseMove(vp, at(view, x + 1, y + 1))
    QTest.keyClick(view.canvas, Qt.Key.Key_Return)
    layer = view.canvas.measure
    (m,) = layer.items
    assert m.kind == "path" and m.done and len(m.points) == 3
    assert layer.summary() == "50.8 mm"  # two inches
    win._use_measure("angle")
    for x, y in [(300, 100), (300, 200), (400, 200)]:
        click(view, x, y, Qt.KeyboardModifier.AltModifier)
        QTest.mouseMove(vp, at(view, x + 1, y + 1))
    angle = layer.items[-1]
    assert angle.kind == "angle" and angle.done and layer.summary() == "90°"
    view.canvas.viewport().grab()  # draws the arc


def test_measurements_go_into_the_document(qtbot, win, view, tmp_path, monkeypatch):  # noqa: F811
    win.actions_["measure"].trigger()
    layer = view.canvas.measure
    drag(view, (72, 300), (72 + 283.4646, 300), Qt.KeyboardModifier.AltModifier)
    drag(view, (72, 400), (172, 400), Qt.KeyboardModifier.AltModifier)
    layer.keep([layer.items[0]])
    qtbot.waitUntil(lambda: len(layer.items) == 1 and not view.busy, timeout=15000)
    assert view.state["undo"] == "Messung ins PDF übernehmen"
    assert "ins PDF übernommen" in win.message._text.text()
    win.actions_["save"].trigger()
    qtbot.waitUntil(lambda: not view.state["dirty"] and not view.busy, timeout=15000)
    import pymupdf

    with pymupdf.open(view.path) as doc:
        page = doc[0]
        kept = [(a.type[1], a.info["content"]) for a in page.annots()]
    assert kept == [("Line", "10 cm"), ("FreeText", "10 cm")]
    # The one left over is still there to be kept later.
    assert layer.items[0].points[0] == pytest.approx((72, 400), abs=1)


def test_points_go_onto_the_corners_of_the_drawing(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("flat_form")
    settle(qtbot, win)
    click(view, 5, 5)  # QTest remembers Alt from an earlier test for its moves: let go of it
    win.actions_["measure"].trigger()
    layer = view.canvas.measure
    vp = view.canvas.viewport()

    def corners() -> bool:  # hovering asks for them; pages read again forget them
        QTest.mouseMove(vp, at(view, 101, 143))
        return layer._corners.get(view.canvas.page_key(0)) is not None

    qtbot.waitUntil(corners, timeout=15000)
    drag(view, (101.5, 143), (398.5, 141))  # a bit beside both ends of the name line
    (m,) = layer.items
    assert m.points == [(100.0, 142.0), (400.0, 142.0)]
    layer.clear()
    drag(view, (101.5, 143), (398.5, 141), Qt.KeyboardModifier.AltModifier)
    assert layer.items[0].points[0] != (100.0, 142.0)  # Alt: where the mouse is


def test_a_plan_brings_its_own_scale(qtbot, win, open_copy, monkeypatch):  # noqa: F811
    from pdfunleashed.domain import measure

    view = open_copy("scaled_plan", "Grundriss")
    settle(qtbot, win)
    win.actions_["measure"].trigger()
    layer = view.canvas.measure
    qtbot.waitUntil(lambda: "aus der Datei" in layer.summary(), timeout=5000)
    assert layer.summary() == "Massstab 1:50 (aus der Datei)"
    qtbot.waitUntil(lambda: "aus der Datei" in win.status.size_label.text(), timeout=5000)
    drag(view, (60, 100), (60 + 283.4646, 100))  # the wall: 10 cm on paper
    assert layer.summary() == "5 m"
    drag(view, (360, 700), (360 + 141.7323, 700))  # 5 cm in the detail at 1:10
    assert layer.summary() == measure.format_length(500)
    # A scale the user sets wins over the plan's own.
    monkeypatch.setattr(dialogs.ScaleDialog, "exec", lambda d: (d.ratio.setCurrentText("1:100"),
                                                                d.accept(), d.result())[2])  # fmt: skip
    win._set_scale()
    assert layer.own_scale and layer.summary() == "5 m"


@pytest.mark.parametrize("name", ["rotated_page_90", "rotated_page_270", "cropbox_rotated"])
def test_lengths_on_turned_pages(qtbot, win, open_copy, name):  # noqa: F811
    view = open_copy(name)
    settle(qtbot, win)
    win.actions_["measure"].trigger()
    drag(view, (100, 100), (100, 100 + 283.4646), Qt.KeyboardModifier.AltModifier)
    assert [m.done for m in view.canvas.measure.items] == [True]
    assert view.canvas.measure.summary() == "10 cm"
