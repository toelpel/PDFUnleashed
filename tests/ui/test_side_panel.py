"""Bookmarks and comments beside the page."""

import pymupdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from test_editing import data, win  # noqa: F401
from test_reading import opened


@pytest.fixture
def view(qtbot, win, tmp_path):  # noqa: F811
    doc = pymupdf.open()
    for n in range(3):
        doc.new_page().insert_htmlbox((60, 80, 500, 700), f"<h1>Kapitel {n}</h1><p>{'Text. ' * 90}")
    doc[2].add_highlight_annot(doc[2].search_for("Kapitel 2")[0])
    doc.save(tmp_path / "a.pdf")
    return opened(qtbot, win, tmp_path / "a.pdf")


def titles(view):
    return [e["title"] for e in view.side.outline.entries()]


def test_bookmarks(qtbot, win, view):  # noqa: F811
    side = view.side
    side._outline_tab.click()
    assert not side.bookmarks.auto.isHidden()
    side.bookmarks.auto.click()
    qtbot.waitUntil(lambda: len(titles(view)) == 3, timeout=10000)
    assert titles(view) == ["Kapitel 0", "Kapitel 1", "Kapitel 2"]
    tree = side.outline
    tree.itemClicked.emit(tree.topLevelItem(2), 0)
    assert view.page == 2 and view.ways[0]
    win.actions_["bookmark"].trigger()
    qtbot.waitUntil(
        lambda: titles(view)[-1:] == ["Seite 3"] or len(titles(view)) == 4, timeout=9000
    )
    assert "Seite 3" in titles(view)
    item = next(i for i in (tree.topLevelItem(n) for n in range(4)) if i.text(0) == "Seite 3")
    item.setText(0, "Meine Stelle")
    qtbot.waitUntil(lambda: "Meine Stelle" in titles(view) and not view.busy, timeout=9000)
    item = next(i for i in (tree.topLevelItem(n) for n in range(4)) if i.text(0) == "Meine Stelle")
    tree.setCurrentItem(item)
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    qtbot.waitUntil(lambda: len(titles(view)) == 3 and not view.busy, timeout=9000)
    win.actions_["undo"].trigger()
    qtbot.waitUntil(lambda: "Meine Stelle" in titles(view), timeout=9000)


def test_levels(qtbot, win, view):  # noqa: F811
    side = view.side
    side._outline_tab.click()
    side.bookmarks.auto.click()
    qtbot.waitUntil(lambda: len(titles(view)) == 3, timeout=10000)
    tree = side.outline
    tree.shift(tree.topLevelItem(1), 1)
    qtbot.waitUntil(lambda: tree.topLevelItemCount() == 2 and not view.busy, timeout=9000)
    assert [e["level"] for e in tree.entries()] == [1, 2, 1]
    tree.remove(tree.topLevelItem(0))
    qtbot.waitUntil(lambda: titles(view) == ["Kapitel 1", "Kapitel 2"], timeout=9000)
    assert [e["level"] for e in tree.entries()] == [1, 1]


def test_comments(qtbot, win, view):  # noqa: F811
    win.actions_["comments"].trigger()
    panel = view.side.comments
    qtbot.waitUntil(lambda: panel.list.count() == 1, timeout=10000)
    assert "Kapitel 2" in panel.list.item(0).text() and "Seite 3" in panel.list.item(0).text()
    view.edit(0, "note", {"x": 100, "y": 100, "text": "Bitte prüfen"})
    qtbot.waitUntil(lambda: panel.list.count() == 2, timeout=10000)
    panel.list.itemClicked.emit(panel.list.item(1))
    assert view.page == 2 and view.canvas._flash
    panel.copy_all.click()
    text = QGuiApplication.clipboard().text().split("\n")
    assert text == [
        "Seite 1",
        "- Kommentar: Bitte prüfen",
        "",
        "Seite 3",
        "- Markiert: «Kapitel 2»",
    ]
    panel.filter.setText("prüf")
    assert panel.list.count() == 1
    panel.list.itemActivated.emit(panel.list.item(0))
    assert view.layer.editor is not None
    view.layer.close_editor(apply=False, force=True)
    panel.delete_wanted.emit(panel.list.item(0).data(Qt.ItemDataRole.UserRole))
    qtbot.waitUntil(lambda: len(panel._all) == 1, timeout=10000)
