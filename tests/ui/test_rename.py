"""Renaming the open file."""

import pymupdf
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication
from test_editing import data, win  # noqa: F401
from test_reading import opened

from pdfunleashed.ui.rename_dialog import RenameDialog


def sample(path):
    doc = pymupdf.open()
    page = doc.new_page()
    for n, text in enumerate(("Muster Elektro AG", "12.06.2026", "Rechnung 17")):
        page.insert_text((60, 60 + 20 * n), text)
    doc.save(path)
    return path


def rename(win, use):  # noqa: F811
    def now():
        d = QApplication.activeModalWidget()
        if isinstance(d, RenameDialog):
            use(d)
        else:
            QTimer.singleShot(50, now)

    QTimer.singleShot(50, now)
    win.actions_["rename"].trigger()


def test_rename_and_back(qtbot, win, tmp_path):  # noqa: F811
    path = sample(tmp_path / "scan.pdf")
    (tmp_path / "Da.pdf").write_bytes(b"x")
    view = opened(qtbot, win, path)
    seen = []

    def use(d):
        seen.append(d.ok.isEnabled())
        d.entry.setText("da")
        seen.append((d.ok.isEnabled(), "schon" in d.error.text()))
        d.choices[0].click()
        d.ok.click()

    rename(win, use)
    new = tmp_path / "2026-06-12 Rechnung Muster Elektro AG.pdf"
    qtbot.waitUntil(lambda: view.path == new, timeout=10000)
    assert seen == [False, (False, True)]
    assert new.exists() and not path.exists()
    assert win.tabs.tabText(0) == new.name
    assert win._settings.recent[0] == new

    view.change("rotate", pages=[0], degrees=90)  # it still saves, to the new place
    qtbot.waitUntil(lambda: view.state["dirty"] and not view.busy, timeout=10000)
    win.save(view)
    qtbot.waitUntil(lambda: not view.state["dirty"], timeout=10000)
    with pymupdf.open(new) as doc:
        assert doc[0].rotation == 90
    assert not path.exists()

    win.actions_["copy_path"].trigger()
    assert QGuiApplication.clipboard().text() == str(new)
    win._rename_to(view, "Scan.pdf", back=True)
    qtbot.waitUntil(lambda: view.path.name == "Scan.pdf", timeout=10000)
    win._rename_to(view, "scan.pdf", back=True)  # only upper and lower case
    qtbot.waitUntil(lambda: [p.name for p in tmp_path.glob("[sS]can.pdf")] == ["scan.pdf"])


def test_never_over_another(qtbot, win, tmp_path):  # noqa: F811
    path = sample(tmp_path / "a.pdf")
    (tmp_path / "b.pdf").write_bytes(b"anders")
    view = opened(qtbot, win, path)
    win._rename_to(view, "b.pdf")
    qtbot.waitUntil(lambda: "gibt es schon" in win.message.text(), timeout=10000)
    assert (tmp_path / "b.pdf").read_bytes() == b"anders" and path.exists()
    assert view.path == path


def test_close_others(qtbot, win, tmp_path):  # noqa: F811
    opened(qtbot, win, sample(tmp_path / "a.pdf"))
    win.open_path(sample(tmp_path / "b.pdf"))
    qtbot.waitUntil(lambda: len(win.views()) == 2, timeout=10000)
    win.actions_["close_others"].trigger()
    qtbot.waitUntil(lambda: [v.path.name for v in win.views()] == ["b.pdf"], timeout=10000)


def test_start_with_a_task(qtbot, win, tmp_path, monkeypatch):  # noqa: F811
    """A tile of the home page asks for the file, then goes on by itself."""
    from PySide6.QtWidgets import QFileDialog

    path = sample(tmp_path / "a.pdf")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(path), ""))
    win.empty.command.emit("with:codes")
    qtbot.waitUntil(lambda: "kein lesbarer" in win.message.text(), timeout=30000)


def test_keys_are_called_as_on_the_keyboard(qapp):
    from PySide6.QtCore import QCoreApplication, QLibraryInfo
    from PySide6.QtGui import QKeySequence

    from pdfunleashed.ui.boot import Translator

    translator = Translator()
    place = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    assert translator.load("qtbase_de", place)
    qapp.installTranslator(translator)
    try:
        keys = QKeySequence("Ctrl+Shift+S")
        assert keys.toString(QKeySequence.SequenceFormat.NativeText) == "Ctrl+Shift+S"
        assert QCoreApplication.translate("QPlatformTheme", "Cancel") == "Abbrechen"
        assert QCoreApplication.translate("Help", "Maus") == "Maus"  # not lost
    finally:
        qapp.removeTranslator(translator)
