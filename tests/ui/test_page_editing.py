"""Editing on the page with mouse and keyboard, through the real window and worker."""

import pymupdf
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog
from test_editing import data, open_copy, settle, win  # noqa: F401

from pdfunleashed.ui import dialogs
from pdfunleashed.ui.page_editors import BoxEditor, NoteEditor, RunEditor

LEFT = Qt.MouseButton.LeftButton


@pytest.fixture
def page(qtbot, win, open_copy):  # noqa: F811
    """An open document in edit mode."""
    view = open_copy("base14_text")
    win.ribbon.set_tab("edit")
    ready(qtbot, win)
    return view


def ready(qtbot, win):  # noqa: F811
    view = win.current_view()
    qtbot.waitUntil(lambda: not view.busy and not view._edits, timeout=15000)
    qtbot.waitUntil(lambda: view.layer.contents(0) is not None, timeout=15000)


def at(view, x, y) -> QPoint:
    """Viewport position of a point in page space on the first page."""
    px, py = view.canvas.page_matrix(0).apply(x, y)
    return QPoint(round(px), round(py))


def drag(view, a, b, mods=Qt.KeyboardModifier.NoModifier):
    vp = view.canvas.viewport()
    QTest.mousePress(vp, LEFT, mods, at(view, *a))
    for k in range(1, 5):
        QTest.mouseMove(vp, at(view, a[0] + (b[0] - a[0]) * k / 4, a[1] + (b[1] - a[1]) * k / 4))
    QTest.mouseRelease(vp, LEFT, mods, at(view, *b))


def click(view, x, y, mods=Qt.KeyboardModifier.NoModifier):
    QTest.mouseClick(view.canvas.viewport(), LEFT, mods, at(view, x, y))


def run_at(view, word):
    return next(r for r in view.layer.contents(0)["runs"] if word in r["text"])


def middle(rect):
    return (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2


def test_replace_text_with_preview(qtbot, win, page):  # noqa: F811
    run = run_at(page, "Zahlbar")
    page.layer.edit_line(0, run)
    editor = page.layer.editor
    assert isinstance(editor, RunEditor)
    assert editor.field.text() == run["text"]
    editor.field.selectAll()
    QTest.keyClicks(editor.field, run["text"].replace("Zahlbar", "Bezahlt"))
    qtbot.waitUntil(lambda: editor.state == "ok", timeout=15000)
    assert page.layer._preview is not None
    assert not page.state["dirty"]  # a preview changes nothing
    QTest.keyClick(editor.field, Qt.Key.Key_Return)
    ready(qtbot, win)
    assert page.state["undo"] == "Text ersetzen"
    assert run_at(page, "Bezahlt")
    win.actions_["undo"].trigger()
    ready(qtbot, win)
    assert run_at(page, "Zahlbar")


def test_escape_discards_a_text_change(qtbot, win, page):  # noqa: F811
    page.layer.edit_line(0, run_at(page, "Zahlbar"))
    editor = page.layer.editor
    QTest.keyClicks(editor.field, "xx")
    QTest.keyClick(editor.field, Qt.Key.Key_Escape)
    ready(qtbot, win)
    assert page.layer.editor is None
    assert not page.state["dirty"]


def test_impossible_text_explains_itself_and_stays(qtbot, page):
    page.layer.edit_line(0, run_at(page, "Zahlbar"))
    editor = page.layer.editor
    QTest.keyClicks(editor.field, " noch viel mehr Text" * 8)
    qtbot.waitUntil(lambda: editor.state == "refused", timeout=15000)
    assert editor.status.text()
    QTest.keyClick(editor.field, Qt.Key.Key_Return)
    click(page, 300, 780)
    assert page.layer.editor is editor  # typed text is not thrown away by a stray click
    assert not page.state["dirty"]


def test_characters_missing_in_the_font(qtbot, win, page):  # noqa: F811
    page.layer.edit_line(0, run_at(page, "Zahlbar"))
    editor = page.layer.editor
    editor.field.setText(editor.run["text"].replace("Zahlbar", chr(0x10C) + "ahlbar"))
    editor._typed()
    qtbot.waitUntil(lambda: editor.state == "font", timeout=15000)
    assert editor.swap.isVisible()
    editor.swap.click()
    qtbot.waitUntil(lambda: editor.state == "ok", timeout=15000)
    QTest.keyClick(editor.field, Qt.Key.Key_Return)
    ready(qtbot, win)
    assert run_at(page, chr(0x10C) + "ahlbar")


def test_type_new_text(qtbot, win, page):  # noqa: F811
    win.actions_["add_text"].trigger()
    click(page, 100, 600)
    editor = page.layer.editor
    assert isinstance(editor, BoxEditor)
    assert win._tool == "edit"
    QTest.keyClicks(editor.field, "Neuer Text")
    page.style_bar.bold.click()
    click(page, 300, 780)  # clicking elsewhere finishes
    ready(qtbot, win)
    obj = page.layer.contents(0)["objects"][0]
    assert obj["text"] == "Neuer Text" and obj["bold"]
    assert [r.key for r in page.layer.selection] == [obj["id"]]
    QTest.mouseDClick(page.canvas.viewport(), LEFT, pos=at(page, *middle(obj["rect"])))
    editor = page.layer.editor
    editor.field.setPlainText("")
    QTest.keyClick(editor.field, Qt.Key.Key_Escape)
    ready(qtbot, win)
    assert page.layer.contents(0)["objects"] == []  # emptied text is gone


@pytest.mark.parametrize("kind", ["rect", "ellipse", "line", "arrow"])
def test_draw_select_move_delete(qtbot, win, page, kind):  # noqa: F811
    win.actions_[kind].trigger()
    drag(page, (100, 560), (200, 620))
    ready(qtbot, win)
    assert win._tool == "edit"
    before = page.layer.contents(0)["objects"][0]["rect"]
    assert before == pytest.approx([100, 560, 200, 620], abs=2)
    # Grab the outline between two handles: shapes without fill are only solid there.
    grab = {"rect": (125, 560), "ellipse": (185.4, 568.8)}.get(kind, (125, 575))
    drag(page, grab, (grab[0] + 90, grab[1] + 50), Qt.KeyboardModifier.AltModifier)
    ready(qtbot, win)
    after = page.layer.contents(0)["objects"][0]["rect"]
    assert after[0] - before[0] == pytest.approx(90, abs=4)
    assert after[2] - after[0] == pytest.approx(before[2] - before[0], abs=1)
    page.canvas.setFocus()
    QTest.keyClick(page.canvas, Qt.Key.Key_Delete)
    ready(qtbot, win)
    assert page.layer.contents(0)["objects"] == []
    for _ in range(3):
        if page.state["undo"]:
            win.actions_["undo"].trigger()
            settle(qtbot, win)
    assert not page.state["dirty"]


def test_text_in_a_bundled_font(qtbot, win, page):  # noqa: F811
    win.actions_["add_text"].trigger()
    click(page, 100, 600)
    editor = page.layer.editor
    editor.field.insertPlainText("Grüezi mitenand")  # keyClicks types ASCII only
    bar = page.style_bar.family
    bar.setCurrentIndex(bar.findData("p052"))
    assert "P052" in editor.field.styleSheet()  # shown in the font it gets
    assert bar.itemData(bar.currentIndex(), Qt.ItemDataRole.FontRole).family() == "P052"
    click(page, 300, 780)
    ready(qtbot, win)
    assert page.layer.contents(0)["objects"][0]["family"] == "p052"
    win.actions_["save"].trigger()
    qtbot.waitUntil(lambda: not page.state["dirty"], timeout=15000)
    with pymupdf.open(page.path) as doc:
        spans = [s for b in doc[0].get_text("dict")["blocks"] for line in b.get("lines", ())
                 for s in line["spans"] if "Grüezi" in s["text"]]  # fmt: skip
    assert spans and spans[0]["font"].split("+")[-1].startswith("P052")


def test_quick_edits_are_not_lost(qtbot, win, page):  # noqa: F811
    win.actions_["ink"].trigger()
    for k in range(4):
        drag(page, (100 + 20 * k, 600), (110 + 20 * k, 640))
    ready(qtbot, win)
    assert len(page.layer.contents(0)["objects"]) == 4
    assert win._tool == "ink"  # drawing goes on until Escape
    QTest.keyClick(page.canvas, Qt.Key.Key_Escape)
    assert win._tool == "edit"


def test_keyboard_moves_in_one_step(qtbot, win, page):  # noqa: F811
    win.actions_["rect"].trigger()
    drag(page, (100, 560), (200, 620))
    ready(qtbot, win)
    page.canvas.setFocus()
    for _ in range(5):
        QTest.keyClick(page.canvas, Qt.Key.Key_Right)
    qtbot.waitUntil(lambda: page.state["undo"] == "Objekte verschieben", timeout=5000)
    ready(qtbot, win)
    assert page.layer.contents(0)["objects"][0]["rect"][0] == pytest.approx(105, abs=2)
    win.actions_["undo"].trigger()
    ready(qtbot, win)
    assert page.layer.contents(0)["objects"][0]["rect"][0] == pytest.approx(100, abs=2)


def test_style_applies_to_the_selection(qtbot, win, page):  # noqa: F811
    win.actions_["rect"].trigger()
    drag(page, (100, 560), (200, 620))
    ready(qtbot, win)
    assert page.style_bar.fill.isVisible() and not page.style_bar.family.isVisible()
    page.style_bar.fill.picked.emit("#ffe066")
    ready(qtbot, win)
    assert page.layer.contents(0)["objects"][0]["fill"] == "#ffe066"
    assert len(page.layer.selection) == 1


def test_marquee_selects_and_copies(qtbot, win, page):  # noqa: F811
    for x in (100, 220):
        win.actions_["rect"].trigger()
        drag(page, (x, 560), (x + 60, 620))
        ready(qtbot, win)
    drag(page, (80, 540), (320, 660))
    assert len(page.layer.selection) == 2
    win.actions_["copy"].trigger()
    win.actions_["paste"].trigger()
    ready(qtbot, win)
    assert len(page.layer.contents(0)["objects"]) == 4


def test_insert_image_from_file_and_clipboard(qtbot, win, page, tmp_path, monkeypatch):  # noqa: F811
    image = QImage(60, 30, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.red)
    path = tmp_path / "bild.png"
    image.save(str(path))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(path), ""))
    win.actions_["add_image"].trigger()
    click(page, 300, 600)
    ready(qtbot, win)
    assert [o["type"] for o in page.layer.contents(0)["objects"]] == ["image"]
    QGuiApplication.clipboard().setImage(image)
    win.actions_["paste"].trigger()
    ready(qtbot, win)
    assert len(page.layer.contents(0)["objects"]) == 2
    assert page.style_bar.buttons["image_replace"].isVisible()


def test_comment_tools(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("base14_text")
    win.ribbon.set_tab("comment")
    c = view.canvas
    qtbot.waitUntil(lambda: c._pages[0].text is not None, timeout=15000)
    r = c._pages[0].text.rects(0, 10)[0]
    drag(view, (r[0] + 1, (r[1] + r[3]) / 2), (r[2] - 1, (r[1] + r[3]) / 2))
    assert c.has_selection()
    assert view.bubble.isVisible()
    win.actions_["highlight"].trigger()
    settle(qtbot, win)
    qtbot.waitUntil(lambda: bool(c.annots(0)), timeout=15000)
    assert not c.has_selection()
    win.actions_["note"].trigger()
    click(view, 300, 500)
    assert isinstance(view.layer.editor, NoteEditor)
    QTest.keyClicks(view.layer.editor.field, "Bitte ansehen")
    QTest.keyClick(view.layer.editor.field, Qt.Key.Key_Escape)
    settle(qtbot, win)
    qtbot.waitUntil(lambda: len(c.annots(0)) == 2, timeout=15000)
    assert win.ribbon.tab == "comment" and win._tool == "select"
    click(view, 305, 505)  # reading: a click opens the comment
    assert view.layer.editor.field.toPlainText() == "Bitte ansehen"
    view.layer.close_editor(apply=False)
    win._use_stamp("Entwurf")
    click(view, 300, 700)
    settle(qtbot, win)
    win.actions_["save"].trigger()
    settle(qtbot, win)
    kinds = [a.type[1] for a in pymupdf.open(view.path)[0].annots()]
    assert kinds == ["Highlight", "Text", "Stamp"]


def test_signature(qtbot, win, page, monkeypatch):  # noqa: F811
    def sign(dialog):
        dialog.pad.strokes = [[QPointF(10 + 5 * k, 50 + (k % 3) * 20) for k in range(20)]]
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(dialogs.SignatureDialog, "exec", sign)
    win.actions_["sign"].trigger()
    assert win._tool == "sign"
    click(page, 300, 700)
    ready(qtbot, win)
    assert page.layer.contents(0)["objects"][0]["type"] == "ink"
    assert win._settings["signature"]
    win._tool = "edit"


@pytest.mark.parametrize("how", ["photo", "typed"])
def test_signature_from_a_photo_or_a_name(qtbot, win, page, monkeypatch, tmp_path, how):  # noqa: F811
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent))
    from test_signature_image import photo

    picture = tmp_path / "unterschrift.jpg"
    photo().save(str(picture), "JPG")

    def sign(dialog):
        if how == "photo":
            dialog.tabs.setCurrentIndex(2)
            dialog.load_photo(picture)
        else:
            dialog.tabs.setCurrentIndex(1)
            dialog.name.setText("Anna Muster")
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(dialogs.SignatureDialog, "exec", sign)
    win.actions_["sign"].trigger()
    assert win._tool == "sign"
    stored = win._settings["signature"]
    assert stored[:2] == ["image", "signature.png"]
    assert (win._settings.folder / "signature.png").is_file()
    click(page, 300, 700)
    ready(qtbot, win)
    assert not win.message.isVisible(), win.message.text()
    made = page.layer.contents(0)["objects"][0]
    assert made["type"] == "image"
    w, h = made["box"][2] - made["box"][0], made["box"][3] - made["box"][1]
    assert w == pytest.approx(150, abs=1) and h / w == pytest.approx(stored[2], rel=0.05)
    win.actions_["save"].trigger()
    settle(qtbot, win)
    with pymupdf.open(page.path) as doc:  # transparent: the page shows through the paper
        info = [i for i in doc[0].get_images(full=True)]
        assert any(i[1] for i in info)  # it has a soft mask
    win._tool = "edit"


def test_reading_shows_no_handles(win, open_copy):  # noqa: F811
    view = open_copy("base14_text")
    assert win._tool == "select"
    assert not view.layer.active
    click(view, 100, 100)
    assert view.layer.selection == [] and view.layer.editor is None


def test_tabs_bring_their_tool(qtbot, win, page):  # noqa: F811
    assert win._tool == "edit"
    for tab, tool in (("comment", "select"), ("edit", "edit"), ("pages", "select"),
                      ("start", "select")):  # fmt: skip
        win.ribbon.set_tab(tab)
        assert win._tool == tool
        assert page.organizing == (tab == "pages")
    win.actions_["rect"].trigger()
    assert win.ribbon.tab == "edit"
    win.actions_["organize"].trigger()
    assert win.ribbon.tab == "pages"
    win.actions_["hand"].trigger()
    assert win.ribbon.tab == "start" and not page.organizing


def test_command_search(qtbot, win, page):  # noqa: F811
    search = win.ribbon.search
    win.activateWindow()
    search.setFocus()
    search.focusInEvent(__import__("PySide6.QtGui", fromlist=["QFocusEvent"]).QFocusEvent(
        __import__("PySide6.QtCore", fromlist=["QEvent"]).QEvent.Type.FocusIn))  # fmt: skip
    QTest.keyClicks(search, "Rechteck")
    QTest.keyClick(search, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: win._tool == "rect", timeout=3000)


def test_protected_documents_cannot_be_edited(qtbot, win, page):  # noqa: F811
    page.state["blocked"] = "geschuetzt"
    win._sync()
    assert not win.actions_["add_text"].isEnabled()
    page.edit(0, "add", {"objects": []})
    assert win.message.text().endswith("geschuetzt")


def test_ticking_boxes(qtbot, win, page):  # noqa: F811
    win.actions_["tick"].trigger()
    for k, kind in enumerate(("check", "cross", "date")):
        win._use_tick(kind)
        click(page, 100, 600 + 30 * k)
        ready(qtbot, win)
        assert win._tool == "tick"  # the next one can follow
    objects = page.layer.contents(0)["objects"]
    assert [o["type"] for o in objects] == ["ink", "ink", "text"]
    assert len(objects[0]["points"]) == 1 and len(objects[1]["points"]) == 2
    assert objects[2]["text"].count(".") == 2
    x0, y0, x1, y1 = objects[0]["box"]
    assert abs((x0 + x1) / 2 - 100) < 2 and abs((y0 + y1) / 2 - 600) < 2 and x1 - x0 < 13
    for _ in range(3):
        win.actions_["undo"].trigger()
        ready(qtbot, win)
    assert page.layer.contents(0)["objects"] == []


def test_ticking_quickly(qtbot, win, page):  # noqa: F811
    win.actions_["tick"].trigger()
    for k in range(4):
        click(page, 100, 560 + 30 * k)
    qtbot.waitUntil(
        lambda: (c := page.layer.contents(0)) is not None and len(c["objects"]) == 4, timeout=10000
    )


def test_initials_on_every_page(qtbot, win, open_copy, monkeypatch):  # noqa: F811
    view = open_copy("outline_50_pages")
    asked = []

    def initials(dialog):
        asked.append(dialog.windowTitle())
        dialog.tabs.setCurrentIndex(1)
        dialog.name.setText("AM")
        dialog.accept()
        return dialog.result()

    def where(dialog):
        assert dialog.skip_last.isChecked()
        dialog.place.setCurrentIndex(1)  # bottom left
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(dialogs.SignatureDialog, "exec", initials)
    monkeypatch.setattr(dialogs.InitialsDialog, "exec", where)
    win._initials_everywhere(view)
    settle(qtbot, win)
    assert asked == ["Neues Kürzel"]
    assert win._settings["initials"][:2] == ["image", "initials.png"]
    assert view.state["undo"] == "Kürzel auf allen Seiten"
    win.actions_["save"].trigger()
    settle(qtbot, win)
    with pymupdf.open(view.path) as doc:
        assert all(doc[n].get_images() for n in range(49)) and not doc[49].get_images()
        box = doc[0].get_image_rects(doc[0].get_images()[0][0])[0]
        assert box.x0 == pytest.approx(28.35, abs=0.5)
    win._initials_everywhere(view)  # asks only where, the initials are known
    assert asked == ["Neues Kürzel"]
    settle(qtbot, win)
