"""Editing paragraphs and replacing text through the real window and worker."""

import pymupdf
import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_editing import data, open_copy, settle, win  # noqa: F401
from test_page_editing import LEFT, at, click, drag, middle, page, ready, run_at  # noqa: F401

from pdfunleashed.ui.page_editors import ParagraphEditor, RunEditor, SectionEditor

SENTENCE = "Der Besteller bezahlt die Rechnung innert dreissig Tagen nach Erhalt der Ware"


@pytest.fixture
def letter(qtbot, win, tmp_path):  # noqa: F811
    """Two pages: a paragraph of three lines with a line below it, and a second page."""
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    lines = (SENTENCE[:38], SENTENCE[38:] + ".", "Der Besteller prüft die Ware sofort und")
    for n, text in enumerate((*lines, "meldet Mängel.")):
        p.insert_text((72, 100 + n * 14), text.strip(), fontsize=11)
    p.insert_text((72, 162), "Freundliche Grüsse", fontsize=11)
    doc.new_page(width=595, height=842).insert_text((72, 100), "Besteller: Muster AG")
    file = tmp_path / "Brief.pdf"
    doc.save(file)
    win.open_path(file)
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    view = win.current_view()
    qtbot.waitUntil(lambda: view.canvas._rendered_once, timeout=15000)
    win.ribbon.set_tab("edit")
    ready(qtbot, win)
    return view


def edit_paragraph(qtbot, view, word):
    spot = at(view, *middle(run_at(view, word)["rect"]))
    vp, none = view.canvas.viewport(), Qt.KeyboardModifier.NoModifier
    QTest.mouseClick(vp, LEFT, none, spot)
    QTest.mouseDClick(vp, LEFT, none, spot)
    qtbot.waitUntil(lambda: isinstance(view.layer.editor, ParagraphEditor), timeout=15000)
    return view.layer.editor


def text_of(view):
    return " ".join(
        r["text"] for n in range(len(view.model.pages)) if view.layer.contents(n)
        for r in view.layer.contents(n)["runs"]
    )  # fmt: skip


def put(editor, old, new):
    cursor = editor.field.document().find(old)
    assert not cursor.isNull()
    cursor.insertText(new)


# ------------------------------------------------------------------ paragraphs
def test_double_click_edits_the_paragraph(qtbot, win, letter):  # noqa: F811
    editor = edit_paragraph(qtbot, letter, "bezahlt")
    assert editor.block["lines"] > 1
    put(editor, "dreissig", "spätestens dreissig")
    qtbot.waitUntil(lambda: editor.state == "ok", timeout=15000)
    assert letter.layer._preview is not None and not letter.state["dirty"]
    QTest.keyClick(editor.field, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    ready(qtbot, win)
    assert letter.state["undo"] == "Absatz ändern"
    assert "spätestens" in text_of(letter)
    win.actions_["undo"].trigger()
    ready(qtbot, win)
    assert "spätestens" not in text_of(letter) and not letter.state["dirty"]


def test_escape_leaves_the_paragraph_alone(qtbot, win, letter):  # noqa: F811
    editor = edit_paragraph(qtbot, letter, "bezahlt")
    put(editor, "dreissig", "zehn")
    qtbot.waitUntil(lambda: editor.state == "ok", timeout=15000)
    QTest.keyClick(editor.field, Qt.Key.Key_Escape)
    ready(qtbot, win)
    assert letter.layer.editor is None and not letter.state["dirty"]


def test_the_button_takes_over_what_was_typed(qtbot, letter):
    letter.layer.edit_line(0, run_at(letter, "bezahlt"))
    editor = letter.layer.editor
    assert isinstance(editor, RunEditor) and editor.whole.isVisible()
    editor.field.setText(editor.run["text"].replace("bezahlt", "überweist"))
    editor._typed()
    editor.whole.click()
    qtbot.waitUntil(lambda: isinstance(letter.layer.editor, ParagraphEditor), timeout=15000)
    assert "überweist" in letter.layer.editor.field.toPlainText()


def test_text_below_can_make_room(qtbot, win, letter):  # noqa: F811
    old = run_at(letter, "Grüsse")["rect"]
    editor = edit_paragraph(qtbot, letter, "bezahlt")
    assert not editor.push.isVisible()
    put(editor, "dreissig", "dreissig " * 30)
    qtbot.waitUntil(lambda: editor.state == "refused", timeout=15000)
    assert editor.push.isVisible()
    editor.push.click()
    qtbot.waitUntil(lambda: editor.state == "ok", timeout=15000)
    editor._accept()
    ready(qtbot, win)
    assert run_at(letter, "Grüsse")["rect"][1] > old[1] + 20


# ------------------------------------------------------------------ whole sections
def test_one_click_opens_the_paragraph_at_the_word(qtbot, win, letter):  # noqa: F811
    _, y0, x1, y1 = run_at(letter, "bezahlt")["rect"]
    click(letter, x1 - 1, (y0 + y1) / 2)
    qtbot.waitUntil(lambda: isinstance(letter.layer.editor, ParagraphEditor), timeout=15000)
    editor = letter.layer.editor
    line = len(run_at(letter, "bezahlt")["text"])
    assert abs(editor.field.textCursor().position() - line) <= 2
    editor.line.click()  # and back to only this line
    assert isinstance(letter.layer.editor, RunEditor)


def test_the_buttons_keep_their_words(qtbot, win, letter):  # noqa: F811
    """A short paragraph makes a narrow editor; its buttons must still show all their text."""
    _, y0, x1, y1 = run_at(letter, "bezahlt")["rect"]
    click(letter, x1 - 1, (y0 + y1) / 2)
    qtbot.waitUntil(lambda: isinstance(letter.layer.editor, ParagraphEditor), timeout=15000)
    editor = letter.layer.editor
    QApplication.processEvents()
    for button in (editor.line, editor.free, editor._ok, editor._cancel):
        assert button.isVisible() and button.width() >= button.sizeHint().width(), button.text()


def test_a_line_that_stands_alone_is_edited_as_a_line(qtbot, letter):
    run = run_at(letter, "Grüsse")
    letter.layer.edit_run(0, run)
    qtbot.waitUntil(lambda: letter.layer.editor is not None, timeout=15000)
    assert isinstance(letter.layer.editor, RunEditor)


# ------------------------------------------------------------------ formatting
def select(editor, word):
    cursor = editor.field.document().find(word)
    assert not cursor.isNull()
    editor.field.setTextCursor(cursor)


def spans(path):
    with pymupdf.open(path) as doc:
        return [s for b in doc[0].get_text("dict")["blocks"] for ln in b.get("lines", [])
                for s in ln["spans"]]  # fmt: skip


def test_bold_needs_the_bold_font_in_the_pdf(qtbot, win, letter):  # noqa: F811
    editor = edit_paragraph(qtbot, letter, "bezahlt")
    select(editor, "bezahlt")
    assert editor.format.isVisible() and not editor.bold.isEnabled()
    assert "Frei umschreiben" in editor.bold.toolTip()


def test_format_a_paragraph(qtbot, win, tmp_path):  # noqa: F811
    """Bold from a font of the page, a colour and a size; checked in the saved file."""
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    for n, text in enumerate((SENTENCE[:38], SENTENCE[38:] + ".")):
        p.insert_text((72, 100 + n * 14), text.strip(), fontsize=11)
    p.insert_text((72, 400), "Wichtig", fontsize=9, fontname="hebo")
    doc.save(tmp_path / "Brief.pdf")
    win.open_path(tmp_path / "Brief.pdf")
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    view = win.current_view()
    qtbot.waitUntil(lambda: view.canvas._rendered_once, timeout=15000)
    win.ribbon.set_tab("edit")
    ready(qtbot, win)
    editor = edit_paragraph(qtbot, view, "bezahlt")
    select(editor, "bezahlt")
    assert editor.bold.isEnabled() and not editor.bold.isChecked()
    editor.bold.click()
    select(editor, "Rechnung")
    editor._colour("#cc1100")
    editor.size.setValue(13)
    qtbot.waitUntil(lambda: editor.state == "ok", timeout=15000)
    QTest.keyClick(editor.field, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    ready(qtbot, win)
    assert view.state["undo"] == "Absatz ändern"
    win.actions_["save"].trigger()
    settle(qtbot, win)
    found = {s["text"].strip(): s for s in spans(view.path) if s["text"].strip()}
    bold = [t for t, s in found.items() if "Bold" in s["font"]]
    assert bold == ["bezahlt", "Wichtig"]
    assert found["Rechnung"]["color"] == 0xCC1100
    assert {round(s["size"]) for t, s in found.items() if t != "Wichtig"} == {13}


def test_a_paragraph_is_rewritten_freely(qtbot, win, letter):  # noqa: F811
    editor = edit_paragraph(qtbot, letter, "bezahlt")
    put(editor, "dreissig", "sechzig")
    editor.free.click()
    qtbot.waitUntil(lambda: isinstance(letter.layer.editor, SectionEditor), timeout=15000)
    editor = letter.layer.editor
    assert "sechzig" in editor.field.toPlainText()
    qtbot.waitUntil(lambda: editor.state == "ok", timeout=15000)
    assert letter.layer._preview is not None and not letter.state["dirty"]
    editor.set_text("Ganz neu geschrieben.\n\nMit einem zweiten Absatz.")
    qtbot.waitUntil(lambda: editor.state == "ok", timeout=15000)
    QTest.keyClick(editor.field, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    ready(qtbot, win)
    assert letter.state["undo"] == "Abschnitt umschreiben"
    assert len(letter.layer.contents(0)["objects"]) == 1 and len(letter.layer.selection) == 1
    assert "Besteller" not in text_of(letter) or "Muster" in text_of(letter)
    win.actions_["undo"].trigger()
    ready(qtbot, win)
    assert "dreissig" in text_of(letter) and not letter.layer.contents(0)["objects"]


def test_dragging_over_text_opens_the_section(qtbot, letter):
    drag(letter, (40, 80), (500, 190))
    qtbot.waitUntil(lambda: isinstance(letter.layer.editor, SectionEditor), timeout=15000)
    text = letter.layer.editor.field.toPlainText()
    assert text.startswith("Der Besteller") and text.endswith("Freundliche Grüsse")


def test_a_frame_may_start_on_the_text(qtbot, letter):
    x0, y0, _, y1 = run_at(letter, "bezahlt")["rect"]
    drag(letter, (x0 + 20, (y0 + y1) / 2 - 1), (560, 190))
    qtbot.wait(100)
    assert not isinstance(letter.layer.editor, RunEditor)
    drag(letter, (x0 - 30, y0 - 20), (560, 190))
    qtbot.waitUntil(lambda: isinstance(letter.layer.editor, SectionEditor), timeout=15000)


def test_the_whole_paragraph_is_shown_and_moved(qtbot, win, letter):  # noqa: F811
    layer, run = letter.layer, run_at(letter, "bezahlt")
    QTest.mouseMove(letter.canvas.viewport(), at(letter, *middle(run["rect"])))
    rect = layer._hovered_para()
    assert rect[3] - rect[1] > 3 * (run["rect"][3] - run["rect"][1])
    x0, y0 = rect[:2]
    QTest.mouseMove(letter.canvas.viewport(), at(letter, x0 - 5, y0 - 5))  # the knob
    assert layer._hover[1] == "para"
    assert letter.canvas.viewport().cursor().shape() == Qt.CursorShape.SizeAllCursor
    drag(letter, (x0 - 5, y0 - 5), (x0 + 35, y0 + 295))
    ready(qtbot, win)
    assert letter.state["undo"] == "Text verschieben"
    moved = run_at(letter, "bezahlt")["rect"]
    assert abs(moved[0] - run["rect"][0] - 40) < 2 and abs(moved[1] - run["rect"][1] - 300) < 2
    win.actions_["undo"].trigger()
    ready(qtbot, win)
    assert abs(run_at(letter, "bezahlt")["rect"][1] - run["rect"][1]) < 0.1


def test_text_in_a_form_object_can_be_rewritten(qtbot, win, tmp_path):  # noqa: F811
    inner = pymupdf.open()
    p = inner.new_page(width=595, height=842)
    for n in range(3):
        p.insert_text((72, 100 + 14 * n), f"Eine Zeile Nummer {n} in einem Formularobjekt")
    doc = pymupdf.open()
    doc.new_page(width=595, height=842).show_pdf_page(pymupdf.Rect(0, 0, 595, 842), inner, 0)
    doc.save(tmp_path / "X.pdf")
    win.open_path(tmp_path / "X.pdf")
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    view = win.current_view()
    qtbot.waitUntil(lambda: view.canvas._rendered_once, timeout=15000)
    win.ribbon.set_tab("edit")
    ready(qtbot, win)
    click(view, *middle(run_at(view, "Nummer 1")["rect"]))
    qtbot.waitUntil(lambda: isinstance(view.layer.editor, SectionEditor), timeout=15000)
    editor = view.layer.editor
    assert editor.state == "same" and editor._ok.isEnabled()
    editor._ok.click()  # unchanged: only the box is wanted
    ready(qtbot, win)
    assert len(view.layer.contents(0)["objects"]) == 1 and not view.layer.contents(0)["runs"]


def test_no_editor_part_is_ever_a_window_of_its_own(qtbot, letter):
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget

    class Watch(QObject):
        seen: list = []  # noqa: RUF012

        def eventFilter(self, what, event):
            if event.type() == QEvent.Type.Show and isinstance(what, QWidget) and what.isWindow():
                self.seen.append(what)
            return False

    watch = Watch()
    QApplication.instance().installEventFilter(watch)
    try:
        edit_paragraph(qtbot, letter, "bezahlt").free.click()
        qtbot.waitUntil(lambda: isinstance(letter.layer.editor, SectionEditor), timeout=15000)
        letter.layer.edit_line(0, run_at(letter, "bezahlt"))
    finally:
        QApplication.instance().removeEventFilter(watch)
    assert not watch.seen


# ------------------------------------------------------------------ replacing
def open_replace(qtbot, win, view, query, replacement):  # noqa: F811
    win.actions_["replace"].trigger()
    bar = view.search
    bar.field.setText(query)
    bar.replacement.setText(replacement)
    bar.restart()
    qtbot.waitUntil(lambda: bar._current >= 0, timeout=15000)
    return bar


def test_replace_one_after_the_other(qtbot, win, letter):  # noqa: F811
    bar = open_replace(qtbot, win, letter, "Besteller", "Käufer")
    count = len(bar._hits)
    for n in range(count):
        bar.one.click()
        qtbot.waitUntil(lambda n=n: len(bar._hits) == count - n - 1 and not letter.busy,
                        timeout=15000)  # fmt: skip
        assert not bar.problem.text()
    assert letter.state["undo"] == "Text ersetzen"
    win.actions_["undo"].trigger()
    settle(qtbot, win)
    qtbot.waitUntil(lambda: len(bar._hits) == 1, timeout=15000)


def test_a_replacement_that_contains_the_query_moves_on(qtbot, win, letter):  # noqa: F811
    bar = open_replace(qtbot, win, letter, "Besteller", "Besteller*in")
    first = bar._hits[bar._current]
    bar.one.click()
    qtbot.waitUntil(lambda: letter.state["dirty"] and bar._current > 0, timeout=15000)
    assert bar._hits[bar._current] != first


def in_dialog(qtbot, win, letter, act):  # noqa: F811
    """Run ``act(dialog)`` inside the modal dialog."""
    errors = []

    def go():
        dialog = QApplication.activeModalWidget()
        try:
            qtbot.waitUntil(lambda: dialog.ok.isEnabled(), timeout=15000)
            act(dialog)
        except BaseException as exc:  # must reach the test, not the event loop
            errors.append(exc)
        if dialog.isVisible():
            dialog._busy = False
            dialog.reject()

    QTimer.singleShot(200, go)
    letter.search.every.click()
    if errors:
        raise errors[0]
    settle(qtbot, win)


def test_replace_all_with_exceptions(qtbot, win, letter):  # noqa: F811
    open_replace(qtbot, win, letter, "Besteller", "Käufer")

    def act(dialog):
        total = dialog.list.count()
        assert total >= 3
        qtbot.waitUntil(lambda: dialog.preview._picture is not None, timeout=15000)
        assert not dialog.preview._text
        dialog.list.item(0).setCheckState(Qt.CheckState.Unchecked)
        assert str(total - 1) in dialog.ok.text() and not dialog.all.isChecked()
        dialog.ok.click()
        qtbot.waitUntil(lambda: not dialog.isVisible(), timeout=30000)
        assert dialog.replaced == total - 1

    in_dialog(qtbot, win, letter, act)
    target = letter.path.with_name("neu.pdf")
    letter.save(target, overwrite=False, then=None)
    settle(qtbot, win)
    text = "".join(p.get_text() for p in pymupdf.open(target))
    assert text.count("Besteller") == 1 and text.count("Käufer") >= 2


def test_replace_all_says_what_is_not_possible(qtbot, win, letter):  # noqa: F811
    open_replace(qtbot, win, letter, "Besteller", "Käčuf")

    def act(dialog):
        dialog.ok.click()
        qtbot.waitUntil(lambda: not dialog._busy, timeout=30000)
        assert dialog.error.isVisible() and dialog.error.text()
        assert not letter.state["dirty"]
        dialog.font_ok.setChecked(True)
        dialog.ok.click()
        qtbot.waitUntil(lambda: not dialog.isVisible(), timeout=30000)

    in_dialog(qtbot, win, letter, act)
    assert letter.state["dirty"]


def test_changes_are_not_started_twice(qtbot, win, letter):  # noqa: F811
    open_replace(qtbot, win, letter, "Besteller", "Käufer")

    def act(dialog):
        dialog.ok.click()
        dialog.ok.click()
        dialog.reject()  # cannot be called back
        assert dialog.isVisible()
        qtbot.waitUntil(lambda: not dialog.isVisible(), timeout=30000)

    in_dialog(qtbot, win, letter, act)
    win.actions_["undo"].trigger()
    settle(qtbot, win)
    assert not letter.state["dirty"]
