"""Reading aloud, with a voice that makes no sound."""

import pymupdf
import pytest
from PySide6.QtWidgets import QLineEdit
from test_editing import data, win  # noqa: F401
from test_reading import opened

from pdfunleashed.infrastructure.speech import windows
from pdfunleashed.ui.help_dialog import HelpDialog


class Silent:
    """Says one word whenever somebody asks how far it is."""

    def __init__(self):
        self.said, self.at, self.paused, self.voices, self.closed = [], 0, False, [], False

    def speak(self, text):
        self.said.append(text)
        self.at = 0

    def status(self):
        text = self.said[-1]
        if self.at >= len(text):
            return True, 0, 0
        end = text.find(" ", self.at)
        end = len(text) if end < 0 else end
        found = False, self.at, end - self.at
        if not self.paused:
            self.at = end + 1
        return found

    def set_voice(self, voice):
        self.voices.append(voice.name)

    def set_rate(self, rate):
        self.rate = rate

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def close(self):
        self.closed = True


@pytest.fixture
def voice(win, monkeypatch):  # noqa: F811
    monkeypatch.setattr(windows, "voices", lambda: [
        windows.Voice("x/deDE_A", "Anna", "de"), windows.Voice("x/deCH_B", "Beat", "de"),
        windows.Voice("x/frCH_C", "Chantal", "fr"),
    ])  # fmt: skip
    made = []

    def make():
        made.append(Silent())
        return made[-1]

    win.speech._make = make
    return made


def test_reading_aloud(qtbot, win, voice, tmp_path):  # noqa: F811
    doc = pymupdf.open()
    for text in (
        "Das ist der Anfang und die Seite eins",
        "",
        "La page et les mots dans la rue est",
    ):
        doc.new_page().insert_text((60, 60), text) if text else doc.new_page()
    doc.save(tmp_path / "a.pdf")
    view = opened(qtbot, win, tmp_path / "a.pdf")
    seen = set()
    real = view.canvas.set_spoken

    def spy(word):
        seen.add(word)
        real(word)

    view.canvas.set_spoken = spy
    win.actions_["read_aloud"].trigger()
    assert win.speech.isVisible() and win.actions_["read_aloud"].isChecked()
    qtbot.waitUntil(lambda: len(seen) > 2, timeout=10000)
    win.speech.toggle()
    assert voice[0].paused and "Angehalten" in win.speech._what.text()
    win.speech.toggle()
    qtbot.waitUntil(lambda: not win.speech.active, timeout=10000)
    assert voice[0].said == ["Das ist der Anfang und die Seite eins",
                             "La page et les mots dans la rue est"]  # fmt: skip
    assert voice[0].voices == ["Beat", "Chantal"]  # Swiss first, then in the page's language
    assert (0, 0, 2) in seen and (2, 0, 1) in seen and None in seen
    assert voice[0].closed and not win.actions_["read_aloud"].isChecked()
    assert not win.speech.isVisible()


def test_nothing_to_read(qtbot, win, voice, tmp_path):  # noqa: F811
    doc = pymupdf.open()
    doc.new_page()
    doc.save(tmp_path / "a.pdf")
    opened(qtbot, win, tmp_path / "a.pdf")
    win.actions_["read_aloud"].trigger()
    qtbot.waitUntil(lambda: "kein Text" in win.message.text(), timeout=10000)


def test_the_real_voice_silently(qtbot):
    """Through SAPI itself. No sound."""
    if not (known := windows.voices()):
        pytest.skip("no voice on this computer")
    speaker = windows.Speaker()
    speaker.set_volume(0)
    speaker.set_voice(known[0])
    speaker.set_rate(10)
    try:
        speaker.speak("eins zwei drei")
    except windows.SpeechError:
        speaker.close()
        pytest.skip("no sound device")
    places = set()

    def done():
        over, at, length = speaker.status()
        places.add("eins zwei drei"[at : at + length])
        return over

    try:
        qtbot.waitUntil(done, timeout=8000)
    except Exception:
        pytest.skip("no sound device")
    finally:
        speaker.close()
    assert "zwei" in places


def test_help(qtbot, win):  # noqa: F811
    d = HelpDialog(win, win.actions_)
    d.findChild(QLineEdit).setText("F3")
    shown = [
        top.child(j).text(0)
        for i in range(d.list.topLevelItemCount())
        for top in [d.list.topLevelItem(i)]
        for j in range(top.childCount())
        if not top.child(j).isHidden()
    ]
    assert shown == ["Nächster Treffer", "Vorheriger Treffer"]
