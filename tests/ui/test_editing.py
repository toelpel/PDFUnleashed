"""Page organising, search, saving, closing and recovery through the real window and worker."""

import shutil

import pymupdf
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QDragMoveEvent, QDropEvent, QGuiApplication
from PySide6.QtWidgets import QDialog, QFileDialog
from test_window import make_window

from pdfunleashed.infrastructure.storage.sessions import SessionStore
from pdfunleashed.ui import dialogs
from pdfunleashed.ui.pages import decode_pages, encode_pages


@pytest.fixture
def data(tmp_path):
    return tmp_path / "data"


@pytest.fixture
def win(qtbot, qapp, data, monkeypatch):
    QGuiApplication.clipboard().clear()
    w = make_window(qapp, data)
    w.resize(1100, 800)
    w.show()
    yield w
    monkeypatch.setattr(dialogs, "ask_unsaved", lambda *_: dialogs.DISCARD)
    qtbot.waitUntil(lambda: w._quitting or not any(v.busy for v in w.views()), timeout=15000)
    w.close()
    w.deleteLater()


def settle(qtbot, win):
    qtbot.waitUntil(lambda: not any(v.busy for v in win.views()), timeout=15000)


@pytest.fixture
def open_copy(qtbot, win, fixtures, tmp_path):
    def go(name, title=None):
        path = tmp_path / f"{title or name}.pdf"
        shutil.copyfile(fixtures / f"{name}.pdf", path)
        n = len(win.views())
        win.open_path(path)
        qtbot.waitUntil(lambda: len(win.views()) == n + 1, timeout=15000)
        view = win.current_view()
        qtbot.waitUntil(lambda: view.canvas._rendered_once, timeout=15000)
        return view

    return go


def trigger(qtbot, win, name):
    win.actions_[name].trigger()
    settle(qtbot, win)


def ids(view):
    return [p["id"] for p in view.model.pages]


# ------------------------------------------------------------------ pages
def test_organise_undo_and_save(qtbot, win, open_copy):
    view = open_copy("outline_50_pages")
    before = ids(view)
    original = view.path.read_bytes()
    assert not win.actions_["save"].isEnabled()
    win.actions_["organize"].trigger()
    assert view.organizing
    view.grid.select_pages([1, 2])
    trigger(qtbot, win, "delete_pages")
    assert ids(view) == before[:1] + before[3:]
    view.grid.select_pages([0])
    trigger(qtbot, win, "rotate_right")
    assert view.model.pages[0]["rotation"] == 90
    assert view.grid.selected_pages() == [0]
    trigger(qtbot, win, "undo")
    trigger(qtbot, win, "undo")
    assert ids(view) == before
    assert not win.actions_["undo"].isEnabled()
    assert not win.actions_["save"].isEnabled()
    trigger(qtbot, win, "redo")
    assert win.windowTitle().startswith("•")
    assert win.tabs.tabText(0).startswith("•")
    assert view.path.read_bytes() == original
    trigger(qtbot, win, "save")
    assert not win.windowTitle().startswith("•")
    assert pymupdf.open(view.path).page_count == 48


def test_single_page_commands_in_reading_mode(qtbot, win, open_copy):
    view = open_copy("outline_50_pages")
    view.canvas.go_to_page(4)
    trigger(qtbot, win, "rotate_left")
    assert [p["rotation"] for p in view.model.pages[3:6]] == [0, 270, 0]
    assert view.canvas.current_page == 4
    trigger(qtbot, win, "duplicate")
    assert len(view.model.pages) == 51
    assert view.canvas.current_page == 5


def test_rapid_commands_never_hit_the_wrong_page(qtbot, win, open_copy):
    """A second command while the first is running must not act on outdated page numbers."""
    view = open_copy("outline_50_pages")
    before = ids(view)
    view.change("delete", pages=[0])
    view.change("delete", pages=[0])
    settle(qtbot, win)
    assert ids(view) == before[1:]


def test_untouched_pages_stay_rendered(qtbot, win, open_copy):
    view = open_copy("outline_50_pages")
    qtbot.waitUntil(lambda: not view.canvas._pending, timeout=15000)
    kept = [k for k in view.canvas._cache._items if k[0][0] == view.model.pages[0]["id"]]
    view.change("delete", pages=[30])
    settle(qtbot, win)
    assert kept
    assert all(view.canvas._cache.get(k) is not None for k in kept)


def test_last_page_is_protected(qtbot, win, open_copy):
    view = open_copy("base14_text")
    assert not win.actions_["delete_pages"].isEnabled()
    view.change("delete", pages=[0])
    qtbot.waitUntil(win.message.isVisible, timeout=15000)
    assert "Mindestens eine Seite" in win.message.text()
    assert not view.state["dirty"]


def drop(pages, pos, mime):
    """What Qt does when something is dragged over the list and released."""
    move = QDragMoveEvent(pos, Qt.DropAction.MoveAction | Qt.DropAction.CopyAction, mime,
                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)  # fmt: skip
    pages.dragMoveEvent(move)
    pages.dropEvent(QDropEvent(QPointF(pos), Qt.DropAction.MoveAction | Qt.DropAction.CopyAction,
                               mime, Qt.MouseButton.LeftButton,
                               Qt.KeyboardModifier.NoModifier))  # fmt: skip


@pytest.mark.parametrize("grid", [True, False])
def test_drag_and_drop_moves_pages(qtbot, win, open_copy, grid):
    view = open_copy("outline_50_pages")
    before = ids(view)
    view.set_organizing(grid)
    pages = view.grid if grid else view.thumbs
    qtbot.waitUntil(lambda: pages.visualRect(pages.model().index(2, 0)).height() > 0)
    r = pages.visualRect(pages.model().index(2, 0))
    pos = QPoint(r.left() + 4, r.center().y()) if grid else QPoint(r.center().x(), r.top() + 2)
    assert pages.drop_position(pos) == 2
    drop(pages, pos, encode_pages(view.session, [0]))
    settle(qtbot, win)
    assert ids(view)[:3] == [before[1], before[0], before[2]]
    assert view.grid.selected_pages() == [1]


def test_drop_behind_the_last_page(qtbot, win, open_copy):
    view = open_copy("links_and_widgets")
    view.set_organizing(True)
    qtbot.wait(50)
    pos = QPoint(view.grid.viewport().width() - 3, view.grid.viewport().height() - 3)
    assert view.grid.drop_position(pos) == 2


def test_pages_are_copied_between_tabs(qtbot, win, open_copy):
    a = open_copy("outline_50_pages", "A")
    a.thumbs.select_pages([3, 5])
    win.actions_["copy_pages"].trigger()
    b = open_copy("base14_text", "B")
    trigger(qtbot, win, "paste_pages")
    assert len(b.model.pages) == 3
    assert len(a.model.pages) == 50
    assert not a.state["dirty"]
    drop(b.grid, QPoint(5, 5), encode_pages(a.session, [0]))
    settle(qtbot, win)
    assert len(b.model.pages) == 4
    win.tabs.setCurrentIndex(0)
    win.close_tab(0)  # source gone: nothing left to paste
    assert not win.actions_["paste_pages"].isEnabled()


@pytest.mark.parametrize("data", [b"", b"[]", b"{}", b'{"session":1,"pages":[1]}',
                                  b'{"session":"s","pages":["x"]}'])  # fmt: skip
def test_foreign_drag_data_is_ignored(data):
    from PySide6.QtCore import QMimeData

    from pdfunleashed.ui.pages import MIME

    mime = QMimeData()
    mime.setData(MIME, data)
    assert decode_pages(mime) is None


def test_insert_dialogs(qtbot, win, open_copy, fixtures, tmp_path, monkeypatch):
    from PIL import Image

    view = open_copy("base14_text")
    picture = tmp_path / "bild.png"
    Image.new("RGB", (60, 30), "red").save(picture)
    monkeypatch.setattr(QDialog, "exec", lambda _d: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(dialogs._Form, "exec", lambda d: (d.accept(), d.result())[1])
    trigger(qtbot, win, "insert_blank")
    assert len(view.model.pages) == 2
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *_: (str(fixtures / "links_and_widgets.pdf"), "")
    )
    win.actions_["insert_pdf"].trigger()
    qtbot.waitUntil(lambda: len(view.model.pages) == 4, timeout=15000)
    settle(qtbot, win)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_: ([str(picture)], ""))
    trigger(qtbot, win, "insert_images")
    assert len(view.model.pages) == 5


def test_blank_page_dialog_values(win):
    d = dialogs.BlankPageDialog(win, (300, 400))
    assert d.values() == (300, 400, 1)
    d.format.setCurrentText("A4")
    d.orientation.setCurrentIndex(1)
    assert [round(v) for v in d.values()] == [842, 595, 1]
    d.format.setCurrentIndex(d.format.count() - 1)
    d.width_mm.setValue(25.4)
    assert round(d.values()[0]) == 72


def test_page_range_dialog_explains_mistakes(win):
    d = dialogs.PageRangeDialog(win, "x.pdf", 5)
    d.range.setText("7")
    d.accept()
    assert "1 bis 5" in d.error.text()
    d.range.setText("2-3")
    d.accept()
    assert d.pages == [1, 2]


def test_signed_documents_ask_once(qtbot, win, open_copy, monkeypatch):
    view = open_copy("signed_flag")
    answers, asked = [False, True], []
    monkeypatch.setattr(dialogs, "confirm_signed", lambda *_: asked.append(1) or answers.pop(0))
    trigger(qtbot, win, "rotate_right")
    assert not view.state["dirty"]
    trigger(qtbot, win, "rotate_right")
    trigger(qtbot, win, "rotate_right")
    assert view.model.pages[0]["rotation"] == 180
    assert len(asked) == 2


# ------------------------------------------------------------------ reading
def test_search_steps_through_the_document(qtbot, win, open_copy):
    view = open_copy("outline_50_pages")
    win.actions_["find"].trigger()
    bar = view.search
    bar.field.setText("kapitel 4")
    qtbot.waitUntil(lambda: bar.count.text() == "1 von 11", timeout=20000)
    assert view.canvas.current_page == 3
    win.actions_["find_next"].trigger()
    assert view.canvas._hit == (39, 0)
    qtbot.keyClick(bar.field, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert view.canvas._hit == (3, 0)
    bar.words.setChecked(True)
    qtbot.waitUntil(lambda: bar.count.text() == "1 von 1", timeout=20000)
    bar.field.setText("gibtesnicht")
    qtbot.waitUntil(lambda: bar.count.text() == "Keine Treffer", timeout=20000)
    qtbot.keyClick(bar.field, Qt.Key.Key_Escape)
    assert bar.isHidden()
    assert view.canvas._hits == {}


def test_search_follows_page_changes(qtbot, win, open_copy):
    view = open_copy("outline_50_pages")
    win.actions_["find"].trigger()
    view.search.field.setText("Kapitel 50")
    qtbot.waitUntil(lambda: view.canvas._hit == (49, 0), timeout=20000)
    view.change("delete", pages=[0])
    qtbot.waitUntil(lambda: view.canvas._hit == (48, 0), timeout=20000)


@pytest.mark.parametrize(
    ("name", "query"), [("rotated_page_90", "Kontroll"), ("cropbox_rotated", "Zweite")]
)
def test_hits_are_scrolled_into_view_on_rotated_pages(qtbot, win, open_copy, name, query):
    view = open_copy(name)
    win.actions_["zoom_100"].trigger()
    for _ in range(4):
        win.actions_["zoom_in"].trigger()
    win.actions_["find"].trigger()
    view.search.field.setText(query)
    qtbot.waitUntil(lambda: view.canvas._hit is not None, timeout=20000)
    c = view.canvas
    n, i = c._hit
    from pdfunleashed.domain.geometry import zoom_to_scale

    x0, y0, x1, y1 = c._pages[n].to_display.apply_rect(c._hits[n][i][0])
    page, s = c._page_rect(n), zoom_to_scale(c.zoom)
    centre = QPoint(round(page.x() + (x0 + x1) / 2 * s), round(page.y() + (y0 + y1) / 2 * s))
    assert c.viewport().rect().contains(centre)


def test_outline_navigates(qtbot, win, open_copy):
    view = open_copy("outline_50_pages")
    tree = view.side.outline
    qtbot.waitUntil(lambda: tree.topLevelItemCount() == 50, timeout=15000)
    tree.itemClicked.emit(tree.topLevelItem(19), 0)
    assert view.canvas.current_page == 19
    view.change("delete", pages=[0])
    # The bookmark of the deleted page stays visible but leads nowhere.
    qtbot.waitUntil(lambda: tree.topLevelItem(0).isDisabled(), timeout=15000)
    tree.itemClicked.emit(tree.topLevelItem(20), 0)
    assert view.canvas.current_page == 19
    assert tree.topLevelItem(20).text(0) == "Kapitel 21"


def test_thumbnails_follow_the_page_and_render_lazily(qtbot, win, open_copy):
    view = open_copy("outline_50_pages")
    qtbot.waitUntil(lambda: len(view.thumbs._cache._items) >= 3, timeout=15000)
    qtbot.wait(300)
    assert len(view.thumbs._cache._items) < 15
    view.canvas.go_to_page(30)
    assert view.thumbs.selected_pages() == [30]
    qtbot.waitUntil(lambda: view.thumbs.thumbnail(30) is not None, timeout=15000)
    view.thumbs.clicked.emit(view.model.index(2, 0))
    assert view.canvas.current_page == 2


def test_links(qtbot, win, open_copy, monkeypatch):
    view = open_copy("links_and_widgets")
    c = view.canvas
    qtbot.waitUntil(lambda: c._pages[0].links is not None, timeout=15000)
    opened, asked, answer = [], [], [False]
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    monkeypatch.setattr(
        dialogs, "confirm_link", lambda _w, u: asked.append(u.toString()) or answer[0]
    )
    x0, y0, x1, y1 = c._pages[0].links[0]["r"]
    from pdfunleashed.domain.geometry import zoom_to_scale

    r, s = c._page_rect(0), zoom_to_scale(c.zoom)
    pos = QPoint(round(r.x() + (x0 + x1) / 2 * s), round(r.y() + (y0 + y1) / 2 * s))
    qtbot.mouseClick(c.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    assert asked == ["https://example.org"]
    assert opened == []
    answer[0] = True
    qtbot.mouseClick(c.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    assert opened == ["https://example.org"]
    for uri in ("file:///C:/Windows/System32/calc.exe", "javascript:alert(1)", ""):
        win._follow(view, {"uri": uri})
    win._follow(view, {})
    assert len(asked) == 2
    assert len(opened) == 1
    win._follow(view, {"page": 1, "y": 0.0})
    assert c.current_page == 1


def test_single_page_view(qtbot, win, open_copy):
    view = open_copy("outline_50_pages")
    c = view.canvas
    win.actions_["fit_page"].trigger()
    win.actions_["continuous"].trigger()
    assert list(c._visible()) == [0]
    win.actions_["next"].trigger()
    assert list(c._visible()) == [1]
    qtbot.keyClick(c, Qt.Key.Key_PageDown)
    assert c.current_page == 2
    qtbot.keyClick(c, Qt.Key.Key_PageUp)
    assert c.current_page == 1
    win.actions_["last"].trigger()
    qtbot.keyClick(c, Qt.Key.Key_PageDown)
    assert c.current_page == 49
    win.actions_["continuous"].trigger()
    assert c.current_page == 49


def test_full_screen(qtbot, win, open_copy):
    view = open_copy("base14_text")
    win.actions_["fullscreen"].trigger()
    assert win.isFullScreen()
    assert not win.ribbon.isVisible()
    assert not view.side.isVisible()
    qtbot.keyClick(view.canvas, Qt.Key.Key_Escape)
    assert not win.isFullScreen()
    assert win.ribbon.isVisible()
    assert view.side.isVisible()


def test_recent_files(qtbot, win, open_copy):
    view = open_copy("base14_text")
    path = view.path
    win.close_tab(0)
    recent = win.empty._recent
    assert recent.topLevelItemCount() == 1
    assert recent.topLevelItem(0).text(2).startswith("Heute")
    recent.itemClicked.emit(recent.topLevelItem(0), 0)
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    win.close_tab(0)
    path.unlink()
    win.empty.file_chosen.emit(path)
    qtbot.waitUntil(lambda: recent.topLevelItemCount() == 0, timeout=15000)
    assert "nicht gefunden" in win.message.text()


# ------------------------------------------------------------------ save, close, recover
def test_save_as(qtbot, win, open_copy, tmp_path, monkeypatch):
    view = open_copy("base14_text")
    old, original = view.path, view.path.read_bytes()
    trigger(qtbot, win, "rotate_right")
    target = tmp_path / "Kopie ohne Endung"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(target), ""))
    trigger(qtbot, win, "save_as")
    assert view.path == tmp_path / "Kopie ohne Endung.pdf"
    assert pymupdf.open(view.path)[0].rotation == 90
    assert old.read_bytes() == original
    assert "Kopie ohne Endung" in win.windowTitle()


@pytest.mark.parametrize("answer", [dialogs.SAVE, dialogs.DISCARD, dialogs.CANCEL])
@pytest.mark.parametrize("whole_window", [True, False])
def test_closing_asks_about_changes(qtbot, win, open_copy, monkeypatch, answer, whole_window):
    view = open_copy("base14_text")
    trigger(qtbot, win, "rotate_right")
    monkeypatch.setattr(dialogs, "ask_unsaved", lambda *_: answer)
    if whole_window:
        win.close()
    else:
        win.close_tab(0)
    if answer == dialogs.CANCEL:
        qtbot.wait(100)
        assert win.isVisible()
        assert win.views() == [view]
        return
    qtbot.waitUntil(lambda: not win.views(), timeout=15000)
    if whole_window:
        qtbot.waitUntil(lambda: not win.isVisible(), timeout=15000)
    rotation = pymupdf.open(view_path(view))[0].rotation
    assert rotation == (90 if answer == dialogs.SAVE else 0)


def view_path(view):
    return view.path


def test_closing_without_changes_does_not_ask(qtbot, win, open_copy, monkeypatch):
    open_copy("base14_text")
    monkeypatch.setattr(dialogs, "ask_unsaved", lambda *_: pytest.fail("asked"))
    win.close()
    assert not win.isVisible()


def test_failed_save_keeps_the_tab_open(qtbot, win, open_copy, monkeypatch):
    view = open_copy("base14_text")
    trigger(qtbot, win, "rotate_right")
    view.path.chmod(0o444)
    monkeypatch.setattr(dialogs, "ask_unsaved", lambda *_: dialogs.SAVE)
    win.close_tab(0)
    settle(qtbot, win)
    view.path.chmod(0o666)
    assert win.views() == [view]
    assert view.state["dirty"]
    assert "Speichern unter" in win.message.text()


def test_worker_crash_keeps_unsaved_changes(qtbot, win, open_copy):
    view = open_copy("outline_50_pages")
    view.change("delete", pages=[0, 1])
    settle(qtbot, win)
    expected, old = ids(view), win._worker.pid
    win._worker._process.kill()
    qtbot.waitUntil(lambda: win._worker.pid != old, timeout=15000)
    trigger(qtbot, win, "rotate_right")
    assert ids(view) == expected
    assert view.model.pages[0]["rotation"] == 90
    for _ in range(2):
        trigger(qtbot, win, "undo")
    assert len(view.model.pages) == 50


def test_crash_recovery(qtbot, qapp, win, open_copy, data, monkeypatch):
    """Simulate a dead app: its lock is released, nothing is cleaned up."""
    view = open_copy("outline_50_pages")
    view.change("delete", pages=[0])
    settle(qtbot, win)
    open_copy("base14_text")  # unchanged, must not be offered
    path, original = view.path, view.path.read_bytes()
    win._worker.shutdown()
    for lock in win.store._locks:
        lock.close()
    win._quitting = True

    other = make_window(qapp, data)
    qtbot.addWidget(other)
    other.show()
    asked = []
    monkeypatch.setattr(
        dialogs, "ask_recovery", lambda _w, names: asked.append(names) or dialogs.RESTORE
    )
    other.recover(other.store.orphans())
    qtbot.waitUntil(lambda: len(other.views()) == 1, timeout=15000)
    assert asked == [[path.name]]
    again = other.views()[0]
    qtbot.waitUntil(lambda: bool(again.model.pages), timeout=15000)
    assert len(again.model.pages) == 49
    assert again.state["dirty"]
    assert path.read_bytes() == original
    other.save(again)
    settle(qtbot, other)
    assert pymupdf.open(path).page_count == 49
    other.close()
    assert SessionStore(data / "sessions").orphans() == []


def test_running_instances_do_not_recover_each_other(qtbot, win, open_copy, data):
    view = open_copy("base14_text")
    view.change("rotate", pages=[0], degrees=90)
    settle(qtbot, win)
    assert SessionStore(data / "sessions").orphans() == []
    assert view.folder.is_dir()


def test_closing_removes_the_working_copies(qtbot, win, open_copy, data):
    view = open_copy("base14_text")
    folder = view.folder
    win.close_tab(0)
    qtbot.waitUntil(lambda: not folder.exists(), timeout=15000)
    open_copy("outline_50_pages")
    win.close()
    assert list((data / "sessions").iterdir()) == []


def test_closed_documents_ask_the_worker_for_nothing(qtbot, win, open_copy):
    open_copy("outline_50_pages")
    win.close_tab(0)
    qtbot.wait(400)
    assert not win.message.isVisible()


def test_dropped_files_are_inserted(qtbot, win, open_copy, fixtures, monkeypatch):
    from PySide6.QtCore import QMimeData

    view = open_copy("base14_text")
    view.set_organizing(True)
    monkeypatch.setattr(dialogs._Form, "exec", lambda d: (d.accept(), d.result())[1])
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(fixtures / "links_and_widgets.pdf"))])
    drop(view.grid, QPoint(5, 5), mime)
    qtbot.waitUntil(lambda: len(view.model.pages) == 3, timeout=15000)
    assert view.grid.selected_pages() == [0, 1]
