"""Recognising text and checking it, through the real window and both worker processes."""

import pymupdf
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from test_editing import data, open_copy, settle, win  # noqa: F401

pytest.importorskip("rapidocr")

ROW = [[60, 80], [160, 80], [160, 100], [60, 100]]


def word(text, score=1.0, x=60, line=0):
    return {"t": text, "c": score, "l": line,
            "q": [[x, 80], [x + 100, 80], [x + 100, 100], [x, 100]]}  # fmt: skip


class FakeRecogniser:
    """Answers at once with the words it was given."""

    def __init__(self, words, fail=None):
        self.words, self.fail, self.asked = words, fail, 0

    def request(self, _op, args, done, failed=None, **_):
        self.asked += 1
        if self.fail:
            failed(*self.fail)
            return
        s = args["w"] / 595
        words = [w | {"q": [[x * s, y * s] for x, y in w["q"]]} for w in self.words]
        done({"words": words, "turn": 0, "model": "fake"}, b"")

    def cancel(self, _group):
        pass

    def shutdown(self):
        pass


@pytest.fixture
def scan(win, open_copy):  # noqa: F811
    def go(words=(), fail=None):
        win._ocr = FakeRecogniser(list(words), fail)
        return open_copy("scan_page")

    return go


def recognise(qtbot, win, view):  # noqa: F811
    win.actions_["ocr_all"].trigger()
    qtbot.waitUntil(lambda: not view.recognition.running, timeout=15000)


def test_a_scan_offers_recognition(qtbot, win, scan):  # noqa: F811
    scan()
    qtbot.waitUntil(win.message.isVisible, timeout=5000)
    assert "Scan" in win.message.text()


def test_a_normal_document_does_not(qtbot, win, open_copy):  # noqa: F811
    open_copy("base14_text")
    qtbot.wait(300)
    assert not win.message.isVisible()


def test_checking_word_by_word(qtbot, win, scan):  # noqa: F811
    view = scan([word("Rechnug", 0.5), word("sicher", 1.0, 170), word("Summe2025", 0.99, 280)])
    recognise(qtbot, win, view)
    assert view.reviewing and win.ribbon.tab == "ocr"
    panel = view.review.panel
    assert panel.list.count() == 2 and panel.field.text() == "Rechnug"
    panel.field.setText("Rechnung")
    QTest.keyClick(panel.field, Qt.Key.Key_Return)
    assert panel.field.text() == "Summe2025"
    panel._drop()
    assert panel.list.count() == 0 and panel.ring.percent == 100
    assert not view.state["dirty"]  # nothing has changed so far
    view.review.apply.click()
    settle(qtbot, win)
    qtbot.waitUntil(lambda: not view.reviewing, timeout=5000)
    assert view.state["undo"] == "Text erkennen"
    win.save(view)
    settle(qtbot, win)
    assert pymupdf.open(view.path)[0].get_text().split() == ["Rechnung", "sicher"]
    assert not win.actions_["ocr_remove"].isChecked()
    win.actions_["ocr_remove"].trigger()
    settle(qtbot, win)
    assert view.state["undo"] == "Erkannten Text entfernen"


def test_discarding_changes_nothing(qtbot, win, scan):  # noqa: F811
    view = scan([word("Hallo")])
    recognise(qtbot, win, view)
    view.review._discard.click()
    assert not view.reviewing and not view.recognition.active and not view.state["dirty"]


def test_results_survive_a_look_at_another_tab(qtbot, win, scan):  # noqa: F811
    view = scan([word("Hallo")])
    recognise(qtbot, win, view)
    for tab in ("start", "pages"):
        win.ribbon.set_tab(tab)
        assert not view.reviewing
    win.ribbon.set_tab("ocr")
    assert view.reviewing and view.review.apply.isEnabled()


def test_a_page_that_was_turned_loses_its_words(qtbot, win, scan):  # noqa: F811
    view = scan([word("Hallo")])
    recognise(qtbot, win, view)
    win.actions_["rotate_right"].trigger()
    settle(qtbot, win)
    assert not view.recognition.results and not view.review.apply.isEnabled()


@pytest.mark.parametrize("code", ["ocr_missing", "ocr"])
def test_problems_are_explained(qtbot, win, scan, code):  # noqa: F811
    view = scan(fail=(code, "Es geht nicht."))
    recognise(qtbot, win, view)
    canvas = view.review.canvas
    assert canvas._note(canvas.result) == "Es geht nicht."
    assert not view.review.apply.isEnabled()


def test_text_of_a_marked_area_is_read(qtbot, win, scan):  # noqa: F811
    view = scan([word("Aus"), word("Bild", x=170)])
    view.layer.area = (0, [50, 50, 300, 200])
    win._copy_area_text(view)
    qtbot.waitUntil(lambda: QGuiApplication.clipboard().text() == "Aus Bild", timeout=5000)


def test_clicking_a_word_and_keyboard_zoom(qtbot, win, scan):  # noqa: F811
    view = scan([word("Hallo")])
    recognise(qtbot, win, view)
    canvas = view.review.canvas
    for side in (0, 1):
        spot = canvas._to_view(side, (60, 80, 160, 100)).center().toPoint()
        canvas.current = -1
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=spot)
        assert canvas.current == 0
    before = canvas.zoom
    win.actions_["zoom_in"].trigger()
    assert canvas.zoom > before and win.status.percent.text().startswith(f"{canvas.zoom:.0%}"[:2])


@pytest.mark.parametrize("size", [(640, 480), (760, 560)])
def test_small_windows_show_everything(qtbot, win, scan, size):  # noqa: F811
    view = scan([word("Hallo", 0.5)])
    recognise(qtbot, win, view)
    win.resize(*size)
    qtbot.wait(100)
    assert view.review.apply.visibleRegion().boundingRect().size() == view.review.apply.size()
    assert view.review.canvas.viewport().width() > 200
    card = view.review.panel._card
    assert card.height() >= card.sizeHint().height()


def test_for_real(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("scan_page")
    win.actions_["ocr_page"].trigger()
    qtbot.waitUntil(lambda: not view.recognition.running, timeout=60000)
    assert any("Klimaschutz" in w["t"] for w in view.recognition.words())
    assert view.recognition.result(view.model.pages[0]).turn == 0


def test_text_in_a_scan_is_changed_by_clicking_it(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("scan_page")
    win.ribbon.set_tab("edit")
    assert "Scan" in win.message.text()  # it has to be recognised first
    win.message._act()
    qtbot.waitUntil(lambda: not view.recognition.running, timeout=60000)
    view.review.apply.click()
    qtbot.waitUntil(lambda: not view.busy and not view.reviewing, timeout=20000)
    win.ribbon.set_tab("edit")
    qtbot.waitUntil(lambda: view.layer.contents(0) is not None, timeout=15000)
    run = next(r for r in view.layer.contents(0)["runs"] if "Gescannter" in r["text"])
    x, y = view.canvas.page_matrix(0).apply(
        (run["rect"][0] + run["rect"][2]) / 2, (run["rect"][1] + run["rect"][3]) / 2
    )
    QTest.mouseClick(
        view.canvas.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(round(x), round(y))
    )
    editor = view.layer.editor
    assert editor.field.text() == "Gescannter Brief"
    editor.field.setText("Neuer Brief")
    editor._typed()
    qtbot.waitUntil(lambda: editor.state != "checking", timeout=20000)
    assert editor.state == "ok", editor.status.text()
    QTest.keyClick(editor.field, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: view.state["undo"] == "Text im Scan ersetzen", timeout=15000)
