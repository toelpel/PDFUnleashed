"""The window in another language, and choosing one."""

import pytest
from PySide6.QtCore import QCoreApplication
from test_editing import data, win  # noqa: F401

from pdfunleashed.ui import i18n
from pdfunleashed.ui.boot import Translator


@pytest.fixture
def french(qapp):
    translator = Translator(qapp, i18n.catalogue("fr"))
    qapp.installTranslator(translator)
    yield
    qapp.removeTranslator(translator)


def test_the_window_speaks_french(french, win):  # noqa: F811
    assert win.actions_["save"].text() != "Speichern"
    title = win.actions_["open"].text().removesuffix("…").rstrip()
    assert win.actions_["open"].toolTip().startswith(title) and "…" not in title
    menus = [a.text() for a in win._file_menu.actions()]
    assert any("Langue" in t or "Language" in t for t in menus)


def test_messages_of_the_worker_are_translated(french):
    from pdfunleashed.infrastructure.worker.client import worker_text

    text = "Die PDF-Verarbeitung wurde unerwartet beendet."
    assert worker_text(text) != text
    assert worker_text("Etwas ganz Neues") == "Etwas ganz Neues"  # stays German
    assert QCoreApplication.translate("Worker", "") == ""


def test_choosing_a_language_is_kept(win):  # noqa: F811
    win._set_language("it")
    assert win._settings["language"] == "it"
    assert "nächsten Start" in win.message.text()
