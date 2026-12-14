"""The local AI in the window: offered before it is loaded, then used to mark names (ADR-0012)."""

import pymupdf
from PySide6.QtWidgets import QDialog
from test_editing import data, settle, win  # noqa: F401

from pdfunleashed.infrastructure.ai import models
from pdfunleashed.ui import local_ai
from pdfunleashed.ui.protect import FindDialog


def letter(path):
    doc = pymupdf.open()
    page = doc.new_page()
    for n, line in enumerate(["Sehr geehrte Frau Sophie Dubois,", "wir danken für Ihre Bestellung.",
                              "Freundliche Grüsse", "Thomas Keller, Muster Treuhand GmbH"]):  # fmt: skip
        page.insert_text((72, 100 + 18 * n), line)
    doc.save(path)
    return path


def test_names_are_marked_with_the_local_model(qtbot, win, ai_models, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(win.ai, "model", lambda name: models.Model(name, ai_models / name))
    win.open_path(letter(tmp_path / "brief.pdf"))
    qtbot.waitUntil(lambda: win.current_view() is not None, timeout=15000)
    view = win.current_view()
    settle(qtbot, win)

    def answer(dialog: FindDialog):
        dialog.names.setChecked(True)
        assert dialog.ok.isEnabled()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(FindDialog, "exec", answer)
    offered = []
    monkeypatch.setattr(local_ai.ModelDialog, "exec", lambda d: offered.append(d) or 0)
    win.actions_["redact_find"].trigger()
    qtbot.waitUntil(lambda: "markiert" in win.message.text(), timeout=60000)
    assert not offered  # the model is there: nothing to load
    assert win.message.text().startswith("3 Stellen markiert"), win.message.text()
    settle(qtbot, win)
    marked = []
    win._worker.request("redaction", {"session": view.session}, lambda r, _p: marked.append(r))
    qtbot.waitUntil(lambda: bool(marked), timeout=15000)
    assert marked[0]["marks"] == [[0, 3]]  # Dubois, Keller, the company


def test_a_missing_model_is_offered_and_can_be_declined(qtbot, win, monkeypatch, tmp_path):  # noqa: F811
    win.open_path(letter(tmp_path / "brief.pdf"))
    qtbot.waitUntil(lambda: win.current_view() is not None, timeout=15000)
    settle(qtbot, win)
    monkeypatch.setattr(FindDialog, "exec", lambda d: d.names.setChecked(True) or 1)
    offered = []
    monkeypatch.setattr(local_ai.ModelDialog, "exec", lambda d: offered.append(d.model.name) or 0)
    win.actions_["redact_find"].trigger()
    assert offered == ["personal"] and "markiert" not in win.message.text()


def test_loading_from_the_dialog(qtbot, win, monkeypatch):  # noqa: F811
    def install(target, progress, stopped, **_):
        target.folder.mkdir(parents=True)
        for name in target.spec["files"]:
            (target.folder / name).write_bytes(b"\0" * 0)
        progress(target.size // 2, target.size)
        raise OSError("offline")

    monkeypatch.setattr(models, "install", install)
    target = win.ai.model("personal")
    dialog = local_ai.ModelDialog(win, target)
    qtbot.addWidget(dialog)
    assert "596 MB" in dialog.load.parent().parent().findChildren(type(dialog.status))[1].text()
    dialog.load.click()
    qtbot.waitUntil(lambda: dialog.load.isEnabled(), timeout=5000)
    assert dialog.load.text() == "Nochmals versuchen" and "Internet" in dialog.status.text()
    assert not target.installed

    overview = local_ai.ModelsDialog(win, win._settings.folder)
    qtbot.addWidget(overview)
    assert overview.buttons["personal"].text() == "Laden …"


TERMS = [  # (heading, text): a contract of a few pages, each paragraph on its own topic
    ("1. Mietzins", "Der monatliche Mietzins beträgt CHF 1'850 und ist jeweils im Voraus auf den "
     "Ersten des Monats zu bezahlen. Nebenkosten werden zusätzlich als Akonto erhoben und einmal "
     "im Jahr abgerechnet."),
    ("2. Kündigung", "Das Mietverhältnis kann von beiden Parteien unter Einhaltung einer Frist von "
     "drei Monaten auf das Ende eines jeden Monats, ausser Dezember, aufgelöst werden. Die "
     "Kündigung bedarf der Schriftform."),
    ("3. Haustiere", "Das Halten von Katzen und kleinen Hunden ist nach vorgängiger Rücksprache mit "
     "der Verwaltung gestattet. Für Schäden durch Tiere haftet die Mieterschaft vollumfänglich."),
    ("4. Unterhalt", "Kleine Reparaturen bis CHF 150 wie das Ersetzen von Glühbirnen, Dichtungen "
     "oder Duschschläuchen gehen zu Lasten der Mieterschaft. Grössere Schäden sind sofort zu melden."),
    ("5. Waschküche", "Die Waschküche steht gemäss Plan im Treppenhaus zur Verfügung. Nach dem "
     "Gebrauch sind Maschinen und Boden zu reinigen und die Fenster zu schliessen."),
]  # fmt: skip


def contract(path):
    doc = pymupdf.open()
    for n, (head, text) in enumerate(TERMS):
        page = doc.new_page() if n % 2 == 0 else doc[-1]
        top = 72 if n % 2 == 0 else 400
        page.insert_text((72, top), head, fontsize=13)
        page.insert_textbox(pymupdf.Rect(72, top + 12, 520, top + 200), text, fontsize=11)
    doc.save(path)
    return path


def test_search_by_meaning_finds_the_passage(qtbot, win, ai_models, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(win.ai, "model", lambda name: models.Model(name, ai_models / name))
    win.open_path(contract(tmp_path / "vertrag.pdf"))
    qtbot.waitUntil(lambda: win.current_view() is not None, timeout=15000)
    view = win.current_view()
    settle(qtbot, win)
    bar = view.search
    win.actions_["find"].trigger()
    assert bar.meaning.isVisible()
    bar.meaning.setChecked(True)
    assert not bar.case.isVisible() and not bar.more.isVisible()
    for question, page, heading in [
        ("How much notice do I need to give to move out?", 0, "Kündigung"),
        ("Darf ich eine Katze haben?", 1, "Haustiere"),
        ("Wer bezahlt eine kaputte Glühbirne?", 1, "Unterhalt"),
    ]:
        bar.field.setText(question)
        bar.restart()
        qtbot.waitUntil(lambda: "von" in bar.count.text(), timeout=120000)
        first_page, number = bar._hits[0]
        assert first_page == page, (question, bar._hits)
        rects = bar._areas[page][number]
        text = view.canvas  # the hit is shown where the passage stands
        assert rects and text.current_page == page
        read = []
        win._worker.request("passages", {"session": view.session, "pages": [page]},
                            lambda r, _p, read=read: read.append(r))  # fmt: skip
        qtbot.waitUntil(lambda read=read: len(read) == 1, timeout=15000)
        passage = next(t for t, r in read[0][0][1] if r == rects)
        assert heading in passage, (question, passage)


def test_search_by_meaning_says_when_nothing_is_meant(qtbot, win, ai_models, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(win.ai, "model", lambda name: models.Model(name, ai_models / name))
    win.open_path(contract(tmp_path / "vertrag.pdf"))
    qtbot.waitUntil(lambda: win.current_view() is not None, timeout=15000)
    bar = win.current_view().search
    settle(qtbot, win)
    win.actions_["find"].trigger()
    bar.meaning.setChecked(True)
    for question in ("Steuererklärung", "Lieferbedingungen"):
        bar.field.setText(question)
        bar.restart()
        qtbot.waitUntil(lambda: bar.count.text() == "Keine Treffer", timeout=120000)


def test_search_by_meaning_offers_the_model_first(qtbot, win, monkeypatch, tmp_path):  # noqa: F811
    win.open_path(contract(tmp_path / "vertrag.pdf"))
    qtbot.waitUntil(lambda: win.current_view() is not None, timeout=15000)
    bar = win.current_view().search
    settle(qtbot, win)
    offered = []
    monkeypatch.setattr(local_ai.ModelDialog, "exec", lambda d: offered.append(d.model.name) or 0)
    win.actions_["find"].trigger()
    bar.meaning.setChecked(True)
    assert offered == ["meaning"]
    assert not bar.meaning.isChecked() and bar.case.isVisible()  # declined: as before


def test_share_check_counts_names_when_the_model_is_loaded(
    qtbot,
    win,  # noqa: F811
    ai_models,
    monkeypatch,
    tmp_path,
):
    from PySide6.QtWidgets import QLabel

    from pdfunleashed.ui.share_check_dialog import ShareCheckDialog

    monkeypatch.setattr(win.ai, "model", lambda name: models.Model(name, ai_models / name))
    win.open_path(letter(tmp_path / "brief.pdf"))
    qtbot.waitUntil(lambda: win.current_view() is not None, timeout=15000)
    settle(qtbot, win)
    seen = []
    monkeypatch.setattr(ShareCheckDialog, "exec", lambda d: seen.append(
        " ".join(w.text() for w in d.findChildren(QLabel))) or 0)  # fmt: skip
    win.actions_["share_check"].trigger()
    qtbot.waitUntil(lambda: bool(seen), timeout=60000)
    assert "Persönliche Daten: 2 Namen, 1 Firma" in seen[0], seen[0]


def test_share_check_without_the_model_offers_nothing(qtbot, win, monkeypatch, tmp_path):  # noqa: F811
    from pdfunleashed.ui.share_check_dialog import ShareCheckDialog

    win.open_path(letter(tmp_path / "brief.pdf"))
    qtbot.waitUntil(lambda: win.current_view() is not None, timeout=15000)
    settle(qtbot, win)
    offered, seen = [], []
    monkeypatch.setattr(local_ai.ModelDialog, "exec", lambda d: offered.append(d) or 0)
    monkeypatch.setattr(ShareCheckDialog, "exec", lambda d: seen.append(d) or 0)
    win.actions_["share_check"].trigger()
    qtbot.waitUntil(lambda: bool(seen), timeout=15000)
    assert not offered
