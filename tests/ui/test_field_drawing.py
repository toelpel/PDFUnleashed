"""Drawing and changing form fields through the real window and worker; the file is checked."""

import pymupdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_editing import data, open_copy, settle, win  # noqa: F401
from test_page_editing import at, click, drag

from pdfunleashed.ui.form_design import FieldDialog

KEY = Qt.Key
LEFT = Qt.MouseButton.LeftButton


@pytest.fixture
def view(qtbot, win, open_copy):  # noqa: F811
    v = open_copy("base14_text")
    settle(qtbot, win)
    click(v, 5, 5)  # QTest remembers modifiers of earlier tests for its moves
    win.actions_["form_fields"].trigger()
    assert win._tool == "form_fields" and win.ribbon.tab == "edit"
    qtbot.waitUntil(lambda: v.canvas.fields(0) is not None, timeout=15000)
    return v


def quiet(qtbot, view):
    qtbot.waitUntil(lambda: not view.busy and not view._edits, timeout=15000)


def fields(view):
    return view.canvas.fields(0) or []


def saved(qtbot, win, view):  # noqa: F811
    win.actions_["save"].trigger()
    qtbot.waitUntil(lambda: not view.state["dirty"] and not view.busy, timeout=15000)
    doc = pymupdf.open(view.path)
    page = doc[0]
    return {
        w.field_name: (w.field_type_string, tuple(round(v) for v in w.rect)) for w in page.widgets()
    }


def test_draw_move_resize_and_delete(qtbot, win, view):  # noqa: F811
    design = view.canvas.design
    drag(view, (100, 300), (300, 320))
    quiet(qtbot, view)
    (f,) = fields(view)
    assert f["field"] == "Textfeld 1" and f["kind"] == "text"
    assert design.selected == (0, f["xref"])
    assert "«Textfeld 1» erstellt" in win.message._text.text()
    assert view.state["form"] and view.state["undo"] == "Formularfeld hinzufügen"
    view.canvas.viewport().grab()  # draws boxes, names and handles
    # Picked up in the middle, it moves; at its corner, it changes size.
    drag(view, (200, 310), (220, 340))
    quiet(qtbot, view)
    assert fields(view)[0]["rect"] == pytest.approx([120, 330, 320, 350], abs=1)
    drag(view, (320, 350), (360, 370))
    quiet(qtbot, view)
    assert fields(view)[0]["rect"] == pytest.approx([120, 330, 360, 370], abs=1)
    # The arrow keys move it a point, with Shift ten.
    before = fields(view)[0]["rect"]
    QTest.keyClick(view.canvas, KEY.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    quiet(qtbot, view)
    after = fields(view)[0]["rect"]
    assert after == pytest.approx([before[0] + 10, before[1], before[2] + 10, before[3]], abs=0.05)
    assert saved(qtbot, win, view) == {"Textfeld 1": ("Text", tuple(round(v) for v in after))}
    QTest.keyClick(view.canvas, KEY.Key_Delete)
    quiet(qtbot, view)
    assert fields(view) == [] and design.selected is None
    view.change("undo")
    quiet(qtbot, view)
    qtbot.waitUntil(lambda: len(fields(view)) == 1, timeout=15000)


def test_a_click_makes_a_field_of_the_chosen_kind(qtbot, win, view):  # noqa: F811
    win._use_field_kind("check")
    assert win._field_kinds["check"].isChecked()
    click(view, 100, 400)
    quiet(qtbot, view)
    (f,) = fields(view)
    assert f["kind"] == "check"
    x0, y0, x1, y1 = f["rect"]
    assert (x1 - x0, y1 - y0) == pytest.approx((12, 12), abs=0.5)
    assert (x0, (y0 + y1) / 2) == pytest.approx((100, 400), abs=1)


def test_a_list_asks_for_its_entries_and_the_properties_change(qtbot, win, view, monkeypatch):  # noqa: F811
    def answer(dialog):
        dialog.name.setText("Kanton")
        dialog.tip.setText("Wohnkanton")
        dialog.required.setChecked(True)
        dialog.options.setPlainText("Bern\n\nZürich\nGraubünden")
        dialog.free.setChecked(True)
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(FieldDialog, "exec", answer)
    win._use_field_kind("choice")
    drag(view, (100, 500), (260, 520))
    quiet(qtbot, view)
    qtbot.waitUntil(lambda: fields(view) and fields(view)[0]["field"] == "Kanton", timeout=15000)
    f = fields(view)[0]
    assert f["tip"] == "Wohnkanton" and f["required"] and f["free"]
    assert [o[1] for o in f["options"]] == ["Bern", "Zürich", "Graubünden"]
    assert view.state["undo"] == "Formularfeld ändern"
    assert saved(qtbot, win, view)["Kanton"][0] == "ComboBox"


def test_an_empty_name_is_not_taken(qtbot, win, view):  # noqa: F811
    drag(view, (100, 300), (300, 320))
    quiet(qtbot, view)
    dialog = FieldDialog(view.canvas, fields(view)[0])
    dialog.name.setText("  ")
    dialog.accept()
    assert dialog.result() == 0 and not dialog.error.isHidden()
    dialog.name.setText("Ort")
    dialog.lines.setChecked(True)
    assert dialog.changes() == {"name": "Ort", "lines": True}


def test_the_drawn_field_is_filled_with_the_fill_tool(qtbot, win, view):  # noqa: F811
    drag(view, (100, 300), (300, 320))
    quiet(qtbot, view)
    win.actions_["fill"].trigger()
    qtbot.waitUntil(lambda: view.layer.editor is not None, timeout=15000)
    view.layer.editor.field.setText("Muster")
    QTest.keyClick(view.layer.editor.field, KEY.Key_Return)
    quiet(qtbot, view)
    win.actions_["save"].trigger()
    qtbot.waitUntil(lambda: not view.state["dirty"] and not view.busy, timeout=15000)
    with pymupdf.open(view.path) as doc:
        page = doc[0]
        assert [w.field_value for w in page.widgets()] == ["Muster"]


def test_drawing_on_a_turned_page(qtbot, win, open_copy):  # noqa: F811
    v = open_copy("rotated_page_90")
    settle(qtbot, win)
    click(v, 5, 5)
    win.actions_["form_fields"].trigger()
    qtbot.waitUntil(lambda: v.canvas.fields(0) is not None, timeout=15000)
    vp = v.canvas.viewport()
    start = at(v, 300, 300)
    QTest.mousePress(vp, LEFT, pos=start)
    QTest.mouseMove(vp, start + type(start)(80, 5))
    QTest.mouseMove(vp, start + type(start)(160, 20))
    QTest.mouseRelease(vp, LEFT, pos=start + type(start)(160, 20))
    quiet(qtbot, v)
    (f,) = fields(v)
    x0, y0, x1, y1 = v.canvas.page_matrix(0).apply_rect(tuple(f["rect"]))
    assert x1 - x0 > y1 - y0  # wide as it was drawn on screen
