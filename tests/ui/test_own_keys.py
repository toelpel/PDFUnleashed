"""Your own keys for any command (F1)."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QMessageBox
from test_editing import data, win  # noqa: F401

from pdfunleashed.infrastructure.storage.settings import Settings
from pdfunleashed.ui import help_dialog
from pdfunleashed.ui.actions import ActionRegistry
from pdfunleashed.ui.help_dialog import HelpDialog, KeyDialog


def row(dialog, name):
    for i in range(dialog.list.topLevelItemCount()):
        top = dialog.list.topLevelItem(i)
        for j in range(top.childCount()):
            if top.child(j).data(0, Qt.ItemDataRole.UserRole) == name:
                return top.child(j)
    raise KeyError(name)


def answer(monkeypatch, keys: str | None, *, defaults: bool = False):
    def run(d):
        if defaults:
            d._defaults()
        else:
            d.field.setKeySequence(QKeySequence(keys or ""))
            d.accept()
        return d.result()

    monkeypatch.setattr(KeyDialog, "exec", run)


def test_any_command_gets_its_own_key_and_keeps_it(qtbot, win, data, monkeypatch):  # noqa: F811
    d = HelpDialog(win, win.actions_, win._keys_changed)
    qtbot.addWidget(d)
    measure = row(d, "measure")
    assert measure.text(1) == "G"
    interleave = row(d, "interleave")  # had no key: listed under «Weitere Befehle»
    assert interleave.text(1) == "" and interleave.parent().text(0) == "Weitere Befehle"
    answer(monkeypatch, "Ctrl+Alt+M")
    d.edit(interleave)
    assert win.actions_["interleave"].shortcuts() == [QKeySequence("Ctrl+Alt+M")]
    assert interleave.text(1) == QKeySequence("Ctrl+Alt+M").toString(
        QKeySequence.SequenceFormat.NativeText
    )
    assert "Ctrl+Alt+M" in win.actions_["interleave"].toolTip()
    # Kept for the next start.
    assert Settings(data / "settings.json")["keys"] == {"interleave": ["Ctrl+Alt+M"]}
    fresh = ActionRegistry(win)
    fresh.apply_own(Settings(data / "settings.json")["keys"])
    assert fresh["interleave"].shortcuts() == [QKeySequence("Ctrl+Alt+M")]
    # Back to the defaults.
    answer(monkeypatch, None, defaults=True)
    d.edit(interleave)
    assert win.actions_["interleave"].shortcuts() == []
    assert Settings(data / "settings.json")["keys"] == {}


def test_a_key_that_is_taken_moves_only_if_wanted(qtbot, win, data, monkeypatch):  # noqa: F811
    d = HelpDialog(win, win.actions_, win._keys_changed)
    qtbot.addWidget(d)
    answers = [QMessageBox.StandardButton.No]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: answers.pop(0))
    answer(monkeypatch, "G")
    d.edit(row(d, "interleave"))
    assert win.actions_["measure"].shortcuts() == [QKeySequence("G")]
    assert win.actions_["interleave"].shortcuts() == []
    answers.append(QMessageBox.StandardButton.Yes)
    d.edit(row(d, "interleave"))
    assert win.actions_["measure"].shortcuts() == []
    assert win.actions_["interleave"].shortcuts() == [QKeySequence("G")]
    assert row(d, "measure").text(1) == ""
    assert d.reset_all.isEnabled()
    d._reset_all()
    assert win.actions_["measure"].shortcuts() == [QKeySequence("G")]
    assert Settings(data / "settings.json")["keys"] == {}
    assert not d.reset_all.isEnabled()


def test_keys_the_program_needs_are_refused(qtbot, win, monkeypatch):  # noqa: F811
    k = KeyDialog(win, win.actions_, "measure")
    qtbot.addWidget(k)
    k.field.setKeySequence(QKeySequence("Esc"))
    k.accept()
    assert k.result() != KeyDialog.DialogCode.Accepted and "braucht das Programm" in k.error.text()
    k.field.clear()
    k.accept()
    assert k.keys == []  # no key at all is allowed
    assert QKeySequence("Tab") in help_dialog.RESERVED
