"""Filling a form through the real window and worker."""

import pymupdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_editing import data, open_copy, settle, win  # noqa: F401
from test_page_editing import click

KEY = Qt.Key


@pytest.fixture
def form(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("form")
    qtbot.waitUntil(lambda: view.canvas.fields(0) is not None, timeout=15000)
    return view


def field(view, name, nth=0):
    return [f for f in view.canvas.fields(0) if f["name"] == name][nth]


def middle(f):
    x0, y0, x1, y1 = f["rect"]
    return (x0 + x1) / 2, (y0 + y1) / 2


def quiet(qtbot, view):
    qtbot.waitUntil(lambda: not view.busy and not view._edits, timeout=15000)


def values(view):
    doc = pymupdf.open(view.path)
    return {w.field_name: w.field_value for p in doc for w in p.widgets() if w.field_value != "Off"}


def save(qtbot, win, view):  # noqa: F811
    win.actions_["save"].trigger()
    qtbot.waitUntil(lambda: not view.state["dirty"] and not view.busy, timeout=15000)


def test_fill_with_the_keyboard_only(qtbot, win, form):  # noqa: F811
    assert "Formular" in win.message._text.text()
    win.actions_["fill"].trigger()

    def editor(name):
        qtbot.waitUntil(
            lambda: form.layer.editor is not None and form.layer.editor.data["name"] == name,
            timeout=15000,
        )
        return form.layer.editor

    box = editor("Vorname und Name").field
    assert box.hasFocus()
    QTest.keyClicks(box, "Muster")
    QTest.keyClick(box, KEY.Key_Tab)
    box = editor("bemerkung").field
    QTest.keyClicks(box, "Eins")
    QTest.keyClick(box, KEY.Key_Return)
    QTest.keyClicks(box, "Zwei")
    QTest.keyClick(box, KEY.Key_Tab)
    box = editor("plz").field
    QTest.keyClicks(box, "80012")  # only four fit
    QTest.keyClick(box, KEY.Key_Return)
    box = editor("land").field
    QTest.keyClick(box, KEY.Key_Down)
    QTest.keyClick(box, KEY.Key_Tab)
    box = editor("farbe").field
    QTest.keyClick(box, KEY.Key_Tab)
    QTest.keyClick(editor("anrede").field, KEY.Key_Tab)
    quiet(qtbot, form)
    assert form.layer.editor is not None  # the changes did not close it
    QTest.keyClick(form.layer.editor.field, KEY.Key_Space)
    QTest.keyClick(form.layer.editor.field, KEY.Key_Tab)
    QTest.keyClick(form.layer.editor.field, KEY.Key_Tab)
    QTest.keyClick(editor("news").field, KEY.Key_Space)
    quiet(qtbot, form)
    save(qtbot, win, form)
    found = values(form)
    assert found["name"] == "Muster" and found["bemerkung"] == "Eins\nZwei"
    assert found["plz"] == "8001" and found["land"] == "CH"
    assert found["anrede"] == "Herr" and found["news"] == "Ja"


def test_fill_with_the_mouse(qtbot, win, form):  # noqa: F811
    click(form, *middle(field(form, "news")))
    quiet(qtbot, form)
    assert form.state["undo"] == "Formular ausfüllen"
    click(form, *middle(field(form, "bemerkung")))
    form.layer.editor.field.setPlainText("Grüezi")
    click(form, 500, 600)  # elsewhere
    assert form.layer.editor is None
    quiet(qtbot, form)
    click(form, *middle(field(form, "nummer")))  # locked
    assert form.layer.editor is None
    save(qtbot, win, form)
    assert values(form)["news"] == "Ja" and values(form)["bemerkung"] == "Grüezi"
    win.actions_["undo"].trigger()
    quiet(qtbot, form)
    save(qtbot, win, form)
    assert "bemerkung" not in {k for k, v in values(form).items() if v}


def test_escape_drops_what_was_typed(qtbot, win, form):  # noqa: F811
    click(form, *middle(field(form, "bemerkung")))
    form.layer.editor.field.setPlainText("Nein")
    QTest.keyClick(form.layer.editor.field, KEY.Key_Escape)
    assert form.layer.editor is None and not form.busy


def test_saving_keeps_what_is_being_typed(qtbot, win, form):  # noqa: F811
    click(form, *middle(field(form, "news")))
    quiet(qtbot, form)
    click(form, *middle(field(form, "bemerkung")))
    form.layer.editor.field.setPlainText("Offen")
    save_to = lambda: values(form).get("bemerkung") == "Offen"  # noqa: E731
    win.actions_["save"].trigger()
    qtbot.waitUntil(save_to, timeout=15000)


def test_several_open_choices(qtbot, win, form):  # noqa: F811
    click(form, *middle(field(form, "land")))
    popup = QApplication.activePopupWidget()
    assert popup is not None
    box = form.layer.editor.field
    box.hidePopup()
    box.setCurrentIndex(box.findData("LI"))
    box.activated.emit(box.currentIndex())
    quiet(qtbot, form)
    save(qtbot, win, form)
    assert values(form)["land"] == "LI"


def test_finish_the_form(qtbot, win, form):  # noqa: F811
    win.actions_["flatten"].trigger()
    quiet(qtbot, form)
    assert form.state["undo"] == "Formular abschliessen"
    qtbot.waitUntil(lambda: not win.actions_["fill"].isEnabled(), timeout=5000)
    qtbot.waitUntil(lambda: form.canvas.fields(0) == [], timeout=5000)
