"""Becoming the program that opens PDFs: the user chooses in the Windows settings."""

from PySide6.QtGui import QDesktopServices
from test_editing import data, win  # noqa: F401

from pdfunleashed.infrastructure import setup


def test_asked_once_and_confirmed(qtbot, win, monkeypatch):  # noqa: F811
    opened, default = [], [False]
    monkeypatch.setattr(setup, "portable_root", lambda: "x")
    monkeypatch.setattr(setup, "is_installed", lambda: True)
    monkeypatch.setattr(setup, "runs_installed", lambda: True)
    monkeypatch.setattr(setup, "is_default", lambda: default[0])
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    win.offer_setup()
    assert "immer mit PDF Unleashed" in win.message.text()
    win.message._act()
    assert opened[0].startswith("ms-settings:defaultapps?registeredAppUser=PDF")
    win._default_chosen()
    assert "Windows-Einstellungen" in win.message.text()  # not chosen yet
    default[0] = True
    win._default_chosen()
    assert "öffnen sich jetzt" in win.message.text()
    win.message.hide()
    default[0] = False
    win.offer_setup()
    assert not win.message.isVisible()


def test_another_start_opens_tabs_here(qtbot, win, fixtures):  # noqa: F811
    win.receive([fixtures / "base14_text.pdf", fixtures / "outline_50_pages.pdf"])
    qtbot.waitUntil(lambda: len(win.views()) == 2, timeout=20000)
    win.receive([])
    assert win.isVisible() and len(win.views()) == 2
