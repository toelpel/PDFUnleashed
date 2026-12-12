"""The real window against the real worker process."""

import time

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent, QGuiApplication, QWheelEvent
from PySide6.QtWidgets import QAbstractButton, QInputDialog

from pdfunleashed.infrastructure.storage.sessions import SessionStore
from pdfunleashed.infrastructure.storage.settings import Settings
from pdfunleashed.infrastructure.worker.client import WorkerClient
from pdfunleashed.ui import dialogs, theme
from pdfunleashed.ui.main_window import MainWindow
from pdfunleashed.ui.status_bar import describe_size
from pdfunleashed.ui.theme import ThemeManager, ThemeMode


def make_window(qapp, data):
    return MainWindow(
        WorkerClient(),
        ThemeManager(qapp, ThemeMode.LIGHT),
        SessionStore(data / "sessions"),
        Settings(data / "settings.json"),
    )


@pytest.fixture
def win(qtbot, qapp, tmp_path, monkeypatch):
    w = make_window(qapp, tmp_path / "data")
    # Unsaved changes of a test must never wait for an answer.
    monkeypatch.setattr(dialogs, "ask_unsaved", lambda *_: dialogs.DISCARD)
    qtbot.addWidget(w)
    w.resize(1000, 800)
    w.show()
    yield w
    w.close()


@pytest.fixture
def open_pdf(qtbot, win, fixtures):
    def go(name):
        n = len(win.views())
        win.open_path(fixtures / f"{name}.pdf")
        qtbot.waitUntil(lambda: len(win.views()) == n + 1, timeout=15000)
        canvas = win.current_view().canvas
        qtbot.waitUntil(
            lambda: canvas._rendered_once and canvas._pages[0].text is not None, timeout=15000
        )
        return canvas

    return go


def point(canvas, n, i):
    """Viewport point in the middle of character ``i``."""
    from pdfunleashed.domain.geometry import zoom_to_scale

    p = canvas._pages[n]
    x0, y0, x1, y1 = p.to_display.apply_rect(p.text.chars[i].rect)
    r, s = canvas._page_rect(n), zoom_to_scale(canvas.zoom)
    return QPoint(round(r.x() + (x0 + x1) / 2 * s), round(r.y() + (y0 + y1) / 2 * s))


def test_starts_empty(win):
    assert win.stack.currentWidget() is win.empty
    assert not win.status.isVisible()
    assert not win.actions_["zoom_in"].isEnabled()
    assert win.actions_["open"].isEnabled()


def test_tabs_are_independent(win, open_pdf):
    a = open_pdf("base14_text")
    b = open_pdf("outline_50_pages")
    b.go_to_page(20)
    assert win.status.page.value() == 21
    win.tabs.setCurrentIndex(0)
    assert win.current_view().canvas is a
    assert win.status.page.value() == 1
    win.open_path(win.views()[1].path)  # already open: switch, do not duplicate
    assert len(win.views()) == 2
    assert win.tabs.currentIndex() == 1
    win.actions_["close_tab"].trigger()
    win.actions_["close_tab"].trigger()
    assert win.stack.currentWidget() is win.empty


@pytest.mark.parametrize("name", ["base14_text", "rotated_page_90", "rotated_page_180",
                                  "rotated_page_270", "cropbox_rotated"])  # fmt: skip
def test_mouse_selection_copies_the_right_text(qtbot, win, open_pdf, name):
    canvas = open_pdf(name)
    win.actions_["fit_page"].trigger()
    text = canvas._pages[0].text
    vp = canvas.viewport()
    start, end = point(canvas, 0, 0), point(canvas, 0, 4)
    qtbot.mousePress(vp, Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(vp, end)
    qtbot.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=end)
    full = text.text(0, 5)
    assert canvas.selected_text() in (full, full[:4], full[1:], full[1:4])
    qtbot.mouseDClick(vp, Qt.MouseButton.LeftButton, pos=point(canvas, 0, 1))
    assert canvas.selected_text() == text.text(0, 99).split()[0]
    win.actions_["copy"].trigger()
    assert QGuiApplication.clipboard().text() == canvas.selected_text()
    qtbot.keyClick(canvas, Qt.Key.Key_Escape)
    assert not win.actions_["copy"].isEnabled()


def test_ctrl_wheel_keeps_the_point_under_the_cursor(win, open_pdf):
    canvas = open_pdf("outline_50_pages")
    canvas.set_zoom(2.0)
    canvas.go_to_page(3)
    pos = QPointF(300, 200)
    before = canvas._viewport_to_display(pos)
    canvas.wheelEvent(QWheelEvent(pos, pos, QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                                  Qt.KeyboardModifier.ControlModifier,
                                  Qt.ScrollPhase.NoScrollPhase, False))  # fmt: skip
    after = canvas._viewport_to_display(pos)
    assert canvas.zoom == 2.5
    assert after[0] == before[0]
    assert after[1:] == pytest.approx(before[1:], abs=1)


def test_fit_width_has_no_horizontal_scrollbar(win, open_pdf):
    canvas = open_pdf("outline_50_pages")
    for width in (700, 901, 1203):
        win.resize(width, 700)
        QGuiApplication.processEvents()
        assert canvas.horizontalScrollBar().maximum() == 0


def test_page_navigation(win, open_pdf):
    canvas = open_pdf("outline_50_pages")
    assert not win.actions_["prev"].isEnabled()
    win.actions_["last"].trigger()
    assert canvas.current_page == 49
    assert not win.actions_["next"].isEnabled()
    win.status.page.setValue(7)
    assert canvas.current_page == 6


def test_hand_tool_pans(qtbot, win, open_pdf):
    canvas = open_pdf("outline_50_pages")
    win.actions_["hand"].trigger()
    vp = canvas.viewport()
    qtbot.mousePress(vp, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
    qtbot.mouseMove(vp, QPoint(200, 300))
    qtbot.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=QPoint(200, 300))
    assert canvas.verticalScrollBar().value() == 100


def test_bad_file_shows_a_message_and_opens_no_tab(qtbot, win, fixtures):
    win.open_path(fixtures / "not_a_pdf.pdf")
    qtbot.waitUntil(win.message.isVisible, timeout=15000)
    assert "not_a_pdf.pdf" in win.message.text()
    assert win.views() == []


@pytest.mark.parametrize("answer", ["geheim", None])
def test_password_dialog(qtbot, win, fixtures, monkeypatch, answer):
    asked = []

    def fake(*args, **_kw):
        asked.append(args)
        first_wrong = "falsch" if len(asked) == 1 and answer else answer
        return first_wrong or "", first_wrong is not None

    monkeypatch.setattr(QInputDialog, "getText", fake)
    win.open_path(fixtures / "encrypted.pdf")
    if answer:
        qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
        assert len(asked) == 2  # wrong once, then right
    else:
        qtbot.waitUntil(lambda: len(asked) == 1, timeout=15000)
        assert win.views() == []


def test_drop_opens_only_pdfs(qtbot, win, fixtures):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(fixtures / n)) for n in ("base14_text.pdf", "x.txt")])
    win.dropEvent(QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime,
                             Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))  # fmt: skip
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)


def test_worker_crash_does_not_take_the_window_down(qtbot, win, open_pdf):
    canvas = open_pdf("base14_text")
    old = win._worker.pid
    canvas._rendered_once = False
    win._worker._process.kill()
    qtbot.waitUntil(lambda: win._worker.pid != old, timeout=15000)
    qtbot.waitUntil(lambda: canvas._rendered_once, timeout=15000)
    assert win.message.isVisible()
    assert len(win.views()) == 1


def test_repeated_crashes_stop_instead_of_looping(qtbot, win, open_pdf):
    open_pdf("base14_text")
    gave_up = []
    win._worker.gave_up.connect(lambda: gave_up.append(1))
    for _ in range(6):
        if gave_up:
            break
        pid = win._worker.pid
        win._worker._process.kill()
        qtbot.waitUntil(lambda pid=pid: bool(gave_up) or win._worker.pid != pid, timeout=15000)
    assert gave_up
    assert "startet nicht mehr" in win.message.text()


def test_hung_worker_is_restarted(qtbot, qapp, fixtures):
    worker = WorkerClient(timeout_ms=1)  # every real request exceeds this
    restarted, failed = [], []
    worker.restarted.connect(lambda: restarted.append(1))
    worker.request("inspect", {"path": str(fixtures / "outline_50_pages.pdf")},
                   lambda *_: None, lambda code, _m: failed.append(code))  # fmt: skip
    qtbot.waitUntil(lambda: bool(restarted), timeout=15000)
    assert failed == ["worker_crashed"]
    worker.shutdown()


def test_closing_ends_the_worker(qtbot, qapp, tmp_path):
    w = make_window(qapp, tmp_path)
    w.show()
    process = w._worker._process
    t = time.perf_counter()
    w.close()
    assert time.perf_counter() - t < 2
    process.join(2)
    assert not process.is_alive()


def test_theme_switch_recolours_everything(win, open_pdf):
    open_pdf("base14_text")
    assert theme.tokens() is theme.LIGHT
    icon_before = win.actions_["open"].icon().pixmap(24, 24).toImage()
    win.actions_["theme"].trigger()
    assert theme.tokens() is theme.DARK
    assert win.actions_["open"].icon().pixmap(24, 24).toImage() != icon_before
    grab = win.grab().toImage()
    assert grab.pixelColor(grab.width() // 2, 3).lightness() < 90


def test_every_button_is_accessible(win, open_pdf):
    open_pdf("base14_text")
    for b in win.findChildren(QAbstractButton):
        if b.isVisible() and b.objectName() != "qt_toolbar_ext_button":
            assert b.accessibleName() or b.text() or b.parent().accessibleName(), b
    for name in ("open", "zoom_in", "copy"):
        assert "Ctrl" in win.actions_[name].toolTip()


def test_shortcuts_are_unique():
    from pdfunleashed.ui.actions import SPECS

    keys = [k for s in SPECS.values() for k in s.shortcuts]
    assert len(keys) == len(set(keys))


def test_toolbar_labels_are_never_elided(win, qapp):
    win.resize(640, 480)
    qapp.processEvents()
    for action in win.ribbon.bars["start"].actions():
        b = win.ribbon.bars["start"].widgetForAction(action)
        if b.isVisible() and action.text():
            assert b.width() >= b.sizeHint().width()


@pytest.mark.parametrize(("w", "h", "text"), [(595, 842, "A4"), (842, 595, "A4"),
                                              (612, 792, "Letter"), (100, 100, "35 × 35 mm")])  # fmt: skip
def test_paper_names(w, h, text):
    assert text in describe_size(w, h)


def test_every_command_on_the_ribbon_says_what_it_does(win):
    from pdfunleashed.ui.ribbon import TABS
    from pdfunleashed.ui.tips import TIPS

    used = {c for _, groups in TABS.values() for group in groups for c in group}
    for name in (*used, "save", "undo", "redo"):
        action = win.actions_[name]
        title, *rest = action.toolTip().split("\n")
        assert title.startswith(action.text().removesuffix(" …")), name
        assert " ".join(rest) == TIPS[name] and "ß" not in TIPS[name], name
    win.actions_.set_hint("undo", "Seiten drehen")
    assert win.actions_["undo"].toolTip().count("\n") == 2
    assert set(TIPS) <= set(win.actions_.names())


def test_a_printed_form_from_the_home_page(qtbot, win, fixtures, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    path = tmp_path / "Anmeldung.pdf"
    path.write_bytes((fixtures / "flat_form.pdf").read_bytes())
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))
    win._start("with:fill")
    qtbot.waitUntil(lambda: win.current_view() is not None, timeout=15000)
    view = win.current_view()
    qtbot.waitUntil(lambda: view.canvas.blank_mode, timeout=15000)
    assert "Leere Linien" in win.message._text.text()
    win._start("search_files")
    assert win._file_search is not None and win._file_search.isVisible()
    win._file_search.close()
