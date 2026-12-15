"""The tab «Schützen» through the real window and worker."""

import pymupdf
import pytest
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog
from test_editing import data, open_copy, settle, win  # noqa: F401
from test_page_editing import at, click, drag

from pdfunleashed.ui.page_dialogs import CutDialog
from pdfunleashed.ui.protect import FindDialog, PasswordDialog, PropertiesDialog, RedactDialog

MARK = (60, 85, 200, 112)


def ready(qtbot, win):  # noqa: F811
    view = win.current_view()
    qtbot.waitUntil(lambda: not view.busy and not view._edits, timeout=15000)


@pytest.fixture
def letter(qtbot, win, tmp_path):  # noqa: F811
    doc = pymupdf.open()
    for n in range(2):
        p = doc.new_page(width=595, height=842)
        p.insert_text((72, 100), "Vertrag mit Musterfrau")
        p.insert_text((72, 140), f"Seite {n + 1}: Musterfrau, test@example.ch")
    doc.set_metadata({"title": "Geheimtitel"})
    file = tmp_path / "Brief.pdf"
    doc.save(file)
    win.open_path(file)
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    view = win.current_view()
    qtbot.waitUntil(lambda: view.canvas._rendered_once, timeout=15000)
    win.ribbon.set_tab("protect")
    ready(qtbot, win)
    return view


@pytest.fixture
def answer(monkeypatch, tmp_path):
    """Answer the next dialog of a kind; the file dialog takes the suggested name."""
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda _p, _t, name, kinds: (name, kinds))
    seen = []

    def go(kind, act):
        def look():
            d = QApplication.activeModalWidget()
            if not isinstance(d, kind):
                QTimer.singleShot(50, look)
                return
            seen.append(d)
            act(d)

        QTimer.singleShot(50, look)
        return seen

    return go


def test_mark_undo_and_delete(qtbot, win, letter):  # noqa: F811
    win.actions_["redact"].trigger()
    drag(letter, MARK[:2], MARK[2:])
    qtbot.waitUntil(lambda: letter.state["undo"] == "Zum Schwärzen markieren", timeout=15000)
    ready(qtbot, win)
    spot = QPointF(at(letter, 130, 98))
    qtbot.waitUntil(lambda: letter.layer._mark_at(spot) is not None, timeout=5000)
    click(letter, 130, 98)
    assert [r.kind for r in letter.layer.selection] == ["annot"]
    QTest.keyClick(letter.canvas.viewport(), Qt.Key.Key_Delete)
    qtbot.waitUntil(lambda: letter.state["undo"] == "Objekte löschen", timeout=15000)


def test_redact_into_a_new_file(qtbot, win, letter, answer):  # noqa: F811
    original = letter.path.read_bytes()
    answer(FindDialog, lambda d: (d.field.setText("Musterfrau"), d.kinds["email"].setChecked(True),
                                  d.ok.click()))  # fmt: skip
    win.actions_["redact_find"].trigger()
    qtbot.waitUntil(lambda: "6 Stellen" in win.message._text.text(), timeout=15000)
    ready(qtbot, win)
    answer(RedactDialog, lambda d: d.ok.click())
    win.actions_["redact_apply"].trigger()
    qtbot.waitUntil(lambda: len(win.views()) == 2, timeout=20000)
    done = win.current_view()
    assert done.path.name == "Brief geschwärzt.pdf" and letter.path.read_bytes() == original
    doc = pymupdf.open(done.path)
    assert "Musterfrau" not in "".join(p.get_text() for p in doc)
    assert "test@" not in "".join(p.get_text() for p in doc)
    assert "Vertrag" in doc[1].get_text() and not doc.metadata["title"]


def test_offers_words_that_stand_elsewhere(qtbot, win, letter, answer):  # noqa: F811
    win.actions_["redact"].trigger()
    drag(letter, (130, 85), (215, 112))  # «Musterfrau» on the first line only
    qtbot.waitUntil(lambda: bool(letter.state["undo"]), timeout=15000)
    ready(qtbot, win)

    def second(d):
        assert not d.list.count()
        d.reject()

    def first(d):
        item = d.list.item(0)
        assert item.text() == "musterfrau (3)"
        item.setCheckState(Qt.CheckState.Checked)
        answer(RedactDialog, second)
        d.ok.click()

    seen = answer(RedactDialog, first)
    win.actions_["redact_apply"].trigger()
    qtbot.waitUntil(lambda: len(seen) == 2, timeout=20000)


def test_a_hidden_word_may_be_kept(qtbot, win, tmp_path, answer):  # noqa: F811
    """The gate stops; the message names word and place and offers to keep it."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "Vertrag mit Musterfrau")
    doc.set_page_labels([{"startpage": 0, "prefix": "Musterfrau-", "style": "D"}])
    file = tmp_path / "Vertrag.pdf"
    doc.save(file)
    win.open_path(file)
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    view = win.current_view()
    qtbot.waitUntil(lambda: view.canvas._rendered_once, timeout=15000)
    view.change("mark", pages=[[0, [[60, 85, 250, 112]]]])
    ready(qtbot, win)
    answer(RedactDialog, lambda d: d.ok.click())
    win.actions_["redact_apply"].trigger()
    text = win.message._text
    qtbot.waitUntil(lambda: "Nicht gespeichert" in text.text(), timeout=20000)
    assert "«Musterfrau» steht noch unsichtbar in der Seitennummerierung" in text.text()
    assert not (tmp_path / "Vertrag geschwärzt.pdf").exists()
    assert win.message._action.text() == "«Musterfrau» behalten und speichern"
    win.message._action.click()
    qtbot.waitUntil(lambda: len(win.views()) == 2, timeout=20000)
    assert "Wie gewählt steht noch unsichtbar in der Datei: «Musterfrau»" in text.text()
    written = pymupdf.open(tmp_path / "Vertrag geschwärzt.pdf")
    assert "Musterfrau" not in written[0].get_text()
    assert written[0].get_label() == "Musterfrau-1"  # kept, as chosen


def test_asks_to_mark_first(qtbot, win, letter):  # noqa: F811
    win.actions_["redact_apply"].trigger()
    qtbot.waitUntil(lambda: "zuerst" in win.message._text.text(), timeout=15000)
    assert win._tool == "redact"


def test_reminder_when_saving_with_marks(qtbot, win, letter):  # noqa: F811
    letter.change("mark", pages=[[0, [list(MARK)]]])
    ready(qtbot, win)
    win.actions_["save"].trigger()
    qtbot.waitUntil(lambda: "noch lesbar" in win.message._text.text(), timeout=15000)


def test_password(qtbot, win, letter, answer):  # noqa: F811
    def fill(d):
        assert not d.ok.isEnabled()
        d.first.setText("geheim1")
        d.second.setText("geheim2")
        d.ok.click()
        assert d.isVisible() and d.error.isVisible()
        d.second.setText("geheim1")
        d.ok.click()

    answer(PasswordDialog, fill)
    win.actions_["protect"].trigger()
    out = letter.path.with_name("Brief geschützt.pdf")
    qtbot.waitUntil(out.exists, timeout=15000)
    assert pymupdf.open(out).authenticate("geheim1")
    assert not win.actions_["unprotect"].isEnabled()


def test_properties(qtbot, win, letter, answer):  # noqa: F811
    def fill(d):
        assert not d.ok.isEnabled()
        assert d.fields["title"].text() == "Geheimtitel"
        d.fields["title"].setText("Neu")
        d.ok.click()

    answer(PropertiesDialog, fill)
    win.actions_["properties"].trigger()
    qtbot.waitUntil(lambda: letter.state["dirty"], timeout=15000)
    win.actions_["undo"].trigger()
    qtbot.waitUntil(lambda: not letter.state["undo"], timeout=15000)


def test_cut(qtbot, win, letter, answer):  # noqa: F811
    win.actions_["area"].trigger()
    drag(letter, MARK[:2], (300, MARK[3]))
    qtbot.waitUntil(lambda: letter.layer.area is not None, timeout=5000)

    def accept(d):
        if d.ok.isEnabled():
            d.ok.click()
        else:
            QTimer.singleShot(50, lambda: accept(d))

    answer(CutDialog, accept)
    letter.area_bubble.cut_wanted.emit()
    qtbot.waitUntil(lambda: letter.state["undo"] == "Bereich ausschneiden", timeout=15000)
    mime = QGuiApplication.clipboard().mimeData()
    assert mime.hasImage() and "Vertrag" in mime.text()
    win.save(letter)
    qtbot.waitUntil(lambda: not letter.state["dirty"], timeout=15000)
    assert "Vertrag" not in pymupdf.open(letter.path)[0].get_text()
