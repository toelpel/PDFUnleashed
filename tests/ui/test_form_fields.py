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


def saved(view):
    """What the file holds, read while it may still be being written."""
    try:
        return values(view)
    except pymupdf.FileDataError, pymupdf.FileNotFoundError, RuntimeError:
        return {}  # the save replaces the file; look again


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
    win.actions_["save"].trigger()
    qtbot.waitUntil(lambda: saved(form).get("bemerkung") == "Offen", timeout=15000)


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
    qtbot.waitUntil(lambda: form.canvas.fields(0) == [], timeout=5000)
    assert win.actions_["fill"].isEnabled()  # what is left are places to write on


# ------------------------------------------------------------------ forms without fields
def editing(qtbot, view, kind):
    qtbot.waitUntil(
        lambda: view.layer.editor is not None and view.layer.editor.data["kind"] == kind,
        timeout=15000,
    )
    return view.layer.editor


def test_a_printed_form_is_filled_with_the_keyboard(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("flat_form")
    original = view.path.read_bytes()
    assert win.actions_["fill"].isEnabled()
    win.actions_["fill"].trigger()
    assert "blau markiert" in win.message.text()
    name = editing(qtbot, view, "text")
    assert name.data["blank"] and name.field.hasFocus()
    assert name.field.accessibleName() == "Zum Ausfüllen"
    QTest.keyClicks(name.field, "Anna Muster")
    QTest.keyClick(name.field, KEY.Key_Tab)
    street = editing(qtbot, view, "text")
    assert street.data["rect"] != name.data["rect"]
    QTest.keyClicks(street.field, "Bahnhofstrasse 1")
    QTest.keyClick(street.field, KEY.Key_Tab)
    box = editing(qtbot, view, "check")
    QTest.keyClick(box.field, KEY.Key_Space)
    quiet(qtbot, view)
    view.layer.close_editor(apply=True, force=True)
    quiet(qtbot, view)
    assert view.state["undo"] in ("Ausfüllen", "Ankreuzen")
    win.actions_["save"].trigger()
    qtbot.waitUntil(lambda: not view.state["dirty"] and not view.busy, timeout=15000)
    assert view.path.read_bytes() != original
    with pymupdf.open(view.path) as doc:
        page = doc[0]
        assert not list(page.widgets())  # no form fields were made
        words = page.get_text("words")
        anna = next(w for w in words if w[4] == "Anna")
        assert 100 <= anna[0] < 110 and 128 < anna[3] <= 143  # on the name line
        street = next(w for w in words if w[4] == "Bahnhofstrasse")
        assert street[3] <= 182 and street[0] > 100
        first_box = pymupdf.Rect(60, 250, 72, 262)
        ticks = [
            d for d in page.get_drawings() if d["rect"] in first_box and d["rect"] != first_box
        ]
        assert ticks  # in the first box


def test_a_page_without_places_says_so(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("base14_text")
    win.actions_["fill"].trigger()
    qtbot.waitUntil(lambda: "nichts zum Ausfüllen" in win.message.text(), timeout=15000)
    assert not view.canvas.blank_mode and view.layer.editor is None


def test_the_places_go_when_another_tool_is_chosen(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("flat_form")
    win.actions_["fill"].trigger()
    editing(qtbot, view, "text")
    assert view.canvas.blank_mode
    win.actions_["hand"].trigger()
    assert not view.canvas.blank_mode


def test_places_before_the_page_shown_are_found_too(qtbot, win, fixtures, tmp_path):  # noqa: F811
    doc = pymupdf.open(fixtures / "flat_form.pdf")
    doc.new_page()  # an empty last page, without places
    path = tmp_path / "Zwei Seiten.pdf"
    doc.save(path)
    win.open_path(path)
    qtbot.waitUntil(lambda: win.current_view() is not None, timeout=15000)
    view = win.current_view()
    qtbot.waitUntil(lambda: view.canvas._rendered_once, timeout=15000)
    view.canvas.go_to_page(1)
    win.actions_["fill"].trigger()
    name = editing(qtbot, view, "text")
    assert name.page == 0 and name.data["blank"]
    assert "nichts zum Ausfüllen" not in win.message.text()


def test_fields_made_from_a_printed_form(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("flat_form")
    assert win.actions_["make_form"].isEnabled()
    win.actions_["make_form"].trigger()
    qtbot.waitUntil(lambda: view.state["form"], timeout=15000)
    assert "5 Formularfelder erstellt" in win.message.text()
    name = editing(qtbot, view, "text")
    assert not name.data.get("blank") and name.data["name"] == "Name"
    QTest.keyClicks(name.field, "Anna Muster")
    view.layer.close_editor(apply=True, force=True)
    quiet(qtbot, view)
    save(qtbot, win, view)
    assert values(view)["Name"] == "Anna Muster"


def test_undo_takes_the_made_fields_away_on_screen_too(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("flat_form")
    win.actions_["make_form"].trigger()
    editing(qtbot, view, "text")
    view.layer.close_editor(apply=False, force=True)
    quiet(qtbot, view)
    view.change("undo")
    qtbot.waitUntil(lambda: not view.state["form"] and view.canvas.fields(0) == [], timeout=15000)
