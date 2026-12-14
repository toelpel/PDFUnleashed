"""What the user gets to see of updates."""

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtGui import QDesktopServices
from test_window import make_window

from pdfunleashed.infrastructure import setup, update


@pytest.fixture
def copy(monkeypatch):
    """Pretends to be an installed copy of version 1.0.0; 1.1.0 is out."""
    state = {"installed": True, "latest": "1.1.0", "loaded": [], "begun": []}
    monkeypatch.setattr(setup, "portable_root", lambda: Path("C:/x"))
    monkeypatch.setattr(setup, "runs_installed", lambda *_: state["installed"])
    monkeypatch.setattr(setup, "is_default", lambda: True)
    monkeypatch.setattr(setup, "version", lambda *_: "1.0.0")

    def latest():
        if not state["latest"]:
            raise OSError
        return update.Release(state["latest"], 1, "0" * 64)

    def stage(data, release, stopped):
        state["loaded"].append(release.version)
        return data / release.version

    monkeypatch.setattr(update, "latest", latest)
    monkeypatch.setattr(update, "stage", stage)
    monkeypatch.setattr(
        update, "install_when_closed", lambda root, **how: state["begun"].append((root, how))
    )
    return state


@pytest.fixture
def start(qtbot, qapp, tmp_path, copy):
    def go():
        w = make_window(qapp, tmp_path / "data")
        qtbot.addWidget(w)
        w.resize(1000, 700)
        w.show()
        w.start_updates(tmp_path)
        return w

    return go


def idle(qtbot, win):
    qtbot.waitUntil(lambda: not win.updates._busy, timeout=5000)


def test_loads_in_the_background_and_installs_at_the_end(qtbot, start, copy, tmp_path):
    win = start()
    assert not win.updates.button.isVisible()
    win.updates.look()
    qtbot.waitUntil(win.updates.button.isVisible, timeout=5000)
    assert win.updates.button.text() == "Update bereit"
    assert "1.1.0" in win.updates.button.toolTip()
    assert not win.message.isVisible()  # it does not interrupt
    win.updates.look()  # not again so soon
    assert not win.updates._busy and copy["loaded"] == ["1.1.0"]
    win.close()
    win.finish_updates()
    assert copy["begun"] == [(tmp_path / "1.1.0", {"restart": False, "files": []})]


def test_restart_now_opens_the_documents_again(qtbot, start, copy, fixtures):
    win = start()
    path = fixtures / "simple.pdf"
    if not path.exists():
        path = sorted(fixtures.glob("*.pdf"))[0]
    win.open_path(path)
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    qtbot.waitUntil(lambda: not any(v.busy for v in win.views()), timeout=15000)
    win.updates.look()
    qtbot.waitUntil(win.updates.button.isVisible, timeout=5000)
    win.updates.act.trigger()
    assert not win.isVisible()
    win.finish_updates()
    ((_, how),) = copy["begun"]
    assert how["restart"] and [p.name for p in how["files"]] == [path.name]


def test_switched_off(qtbot, start, copy):
    win = start()
    win.updates.automatic.setChecked(False)
    win.updates.look()
    assert not win.updates._busy and not copy["loaded"]
    win.updates.search.trigger()  # still possible by hand
    qtbot.waitUntil(win.updates.button.isVisible, timeout=5000)
    win.finish_updates()
    assert not copy["begun"]  # but then only when asked to
    win.updates.restart = True
    win.finish_updates()
    assert len(copy["begun"]) == 1


def test_portable_copy_only_says_so(qtbot, start, copy, monkeypatch):
    copy["installed"] = False
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    win = start()
    win.updates.look()
    qtbot.waitUntil(win.updates.button.isVisible, timeout=5000)
    assert win.updates.button.text() == "Update verfügbar" and not copy["loaded"]
    win.updates.act.trigger()
    assert opened == ["https://github.com/toelpel/PDFUnleashed/releases/tag/v1.1.0"]
    win.finish_updates()
    assert not copy["begun"]


def test_answers_when_asked(qtbot, start, copy):
    win = start()
    for latest, words in (("1.0.0", "neueste Version (1.0.0)"), ("", "nicht möglich"),
                          ("1.1.0", "Version 1.1.0 ist bereit")):  # fmt: skip
        copy["latest"] = latest
        win.updates.search.trigger()
        idle(qtbot, win)
        qtbot.waitUntil(lambda words=words: words in win.message.text(), timeout=5000)


def test_trouble_is_silent_and_tried_again_later(qtbot, start, copy):
    copy["latest"] = ""
    win = start()
    win.updates.look()
    idle(qtbot, win)
    assert not win.message.isVisible() and not win.updates._is_due()
    win._settings["checked"] = (datetime.now() - timedelta(hours=3.5)).isoformat()
    assert not win.updates._is_due()
    win._settings["checked"] = (datetime.now() - timedelta(hours=4.5)).isoformat()
    assert win.updates._is_due()
    win._settings["checked"] = (datetime.now() + timedelta(days=400)).isoformat()
    assert win.updates._is_due()  # the clock was wrong


def test_says_so_once_after_an_update(start, copy, monkeypatch):
    start()
    monkeypatch.setattr(setup, "version", lambda *_: "1.1.0")
    win = start()
    assert "1.1.0" in win.message.text() and win.message.isVisible()
    assert not start().message.isVisible()


def test_from_source_there_is_no_update(qtbot, qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(update, "latest", lambda: pytest.fail("must not look"))
    win = make_window(qapp, tmp_path / "data")
    qtbot.addWidget(win)
    win.start_updates(tmp_path)
    win.updates.look(asked=True)
    assert not win.updates._busy


def test_each_start_looks_unless_it_has_just_looked(qtbot, start, copy):
    from pdfunleashed.ui.updates import AT_START

    win = start()
    win._settings["checked"] = (datetime.now() - timedelta(minutes=30)).isoformat()
    win.updates.look(after=AT_START)
    assert not win.updates._busy and not copy["loaded"]
    win._settings["checked"] = (datetime.now() - timedelta(hours=2)).isoformat()
    win.updates.look(after=AT_START)  # a release of this morning is found in the afternoon
    idle(qtbot, win)
    assert copy["loaded"] == ["1.1.0"]
    assert win.updates.button.isVisible()  # also on the start page, without a document
    assert not win.views()


def test_about_looks_by_itself_and_offers_the_restart(qtbot, start, copy):
    from pdfunleashed.ui.updates import AboutDialog

    win = start()
    copy["latest"] = "1.0.0"
    about = AboutDialog(win, win.updates)
    qtbot.waitUntil(lambda: win.updates.state == "latest", timeout=5000)
    assert "neuesten Stand" in about.status.text() and about.button.text() == "Erneut suchen"
    assert about.close_button.isDefault() and not about.button.isDefault()
    copy["latest"] = "1.1.0"
    about.button.click()
    qtbot.waitUntil(lambda: win.updates.state == "ready", timeout=5000)
    assert "1.1.0 ist bereit" in about.status.text()
    assert about.button.text() == "Jetzt neu starten"
    assert about.button.isDefault() and not about.close_button.isDefault()  # the thing to do
    assert not win.message.isVisible()  # the dialog says it; the window does not
    about.button.click()
    assert not win.isVisible() and win.updates.restart


def test_about_without_automatic_updates_offers_a_button(qtbot, start, copy):
    from pdfunleashed.ui.updates import AboutDialog

    copy["installed"] = False
    win = start()
    win.updates.automatic.setChecked(False)
    about = AboutDialog(win, win.updates)
    assert win.updates.state == "idle" and not win.updates._busy
    assert about.button.text() == "Nach Updates suchen"
    about.button.click()
    qtbot.waitUntil(lambda: win.updates.state == "known", timeout=5000)
    assert "1.1.0 ist verfügbar" in about.status.text()
    assert about.button.text() == "Herunterladen …"
    copy["latest"] = ""
    win.updates.known = ""
    win.updates.look(asked=True, quiet=True)
    qtbot.waitUntil(lambda: win.updates.state == "failed", timeout=5000)
    assert "nicht möglich" in about.status.text()


def test_about_from_source(qtbot, qapp, tmp_path, monkeypatch):
    from pdfunleashed.ui.updates import AboutDialog

    monkeypatch.setattr(setup, "portable_root", lambda: None)
    w = make_window(qapp, tmp_path / "data")
    qtbot.addWidget(w)
    w.start_updates(tmp_path)
    about = AboutDialog(w, w.updates)
    assert "Quelltext" in about.status.text() and not about.button.isVisibleTo(about)
