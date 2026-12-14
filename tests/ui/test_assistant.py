"""Questions about the document and its summary, in the side panel, with the real model (ADR-0013)."""

from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from test_editing import data, settle, win  # noqa: F401
from test_local_ai_ui import contract

from pdfunleashed.infrastructure.ai import models
from pdfunleashed.ui import local_ai
from pdfunleashed.ui.side_panel import ASSISTANT


@pytest.fixture
def assistant_model() -> Path:
    folder = Path(__file__).parents[2] / "models" / "ai"
    if not all((folder / n / "complete").is_file() for n in ("assistant", "meaning")):
        pytest.skip("the assistant model is not in models/ai (see docs/adr/0013-assistant.md)")
    return folder


def opened(qtbot, win, path, monkeypatch, folder=None):  # noqa: F811
    if folder:
        monkeypatch.setattr(win.ai, "model", lambda name: models.Model(name, folder / name))
    win.open_path(path)
    qtbot.waitUntil(lambda: win.current_view() is not None, timeout=15000)
    view = win.current_view()
    settle(qtbot, win)
    view.side.select(ASSISTANT)
    return view


def test_an_answer_names_the_passage_it_comes_from(qtbot, win, assistant_model, monkeypatch,  # noqa: F811
                                                   tmp_path):  # fmt: skip
    view = opened(qtbot, win, contract(tmp_path / "vertrag.pdf"), monkeypatch, assistant_model)
    panel = view.side.assistant
    assert panel.chat.isVisibleTo(panel) and not panel.offer.isVisibleTo(panel)
    panel.field.setText("Wie lange ist die Kündigungsfrist?")
    panel.send.click()
    assert panel.stop.isVisibleTo(panel)
    qtbot.waitUntil(lambda: not panel.entries[-1].get("busy"), timeout=180000)
    entry = panel.entries[-1]
    assert "drei Monate" in entry["answer"], entry
    pages = [page for _i, page in entry["used"]]
    assert pages and pages[0] == 0, entry  # «2. Kündigung» is on the first page
    assert "src:0:" in panel.view.toHtml()
    i = entry["used"][0][0]
    panel.view.anchorClicked.emit(QUrl(f"src:0:{i}"))
    assert view.canvas.current_page == 0
    assert not panel.stop.isVisibleTo(panel)


def test_a_question_the_document_does_not_answer(qtbot, win, assistant_model, monkeypatch,  # noqa: F811
                                                 tmp_path):  # fmt: skip
    view = opened(qtbot, win, contract(tmp_path / "vertrag.pdf"), monkeypatch, assistant_model)
    panel = view.side.assistant
    panel.field.setText("Wann ist die nächste Eigentümerversammlung?")
    panel.send.click()
    qtbot.waitUntil(lambda: not panel.entries[-1].get("busy"), timeout=180000)
    assert "steht nicht im Dokument" in panel.entries[-1]["answer"], panel.entries[-1]


def test_summary_with_pages(qtbot, win, assistant_model, monkeypatch, tmp_path):  # noqa: F811
    view = opened(qtbot, win, contract(tmp_path / "vertrag.pdf"), monkeypatch, assistant_model)
    panel = view.side.assistant
    panel.summary.click()
    qtbot.waitUntil(lambda: not panel.entries[-1].get("busy"), timeout=300000)
    answer = panel.entries[-1]["answer"]
    assert "Mietzins" in answer or "1'850" in answer, answer
    assert 'href="page:' in panel.view.toHtml(), answer


def test_stopping_an_answer(qtbot, win, assistant_model, monkeypatch, tmp_path):  # noqa: F811
    view = opened(qtbot, win, contract(tmp_path / "vertrag.pdf"), monkeypatch, assistant_model)
    panel = view.side.assistant
    panel.summary.click()
    qtbot.waitUntil(lambda: bool(panel.entries[-1]["answer"]), timeout=300000)
    panel.stop.click()
    assert not panel.entries[-1]["busy"] and panel.entries[-1]["note"] == "Angehalten."
    shown = panel.entries[-1]["answer"]
    panel.field.setText("Darf ich eine Katze halten?")  # the process is free again at once
    panel.send.click()
    qtbot.waitUntil(lambda: not panel.entries[-1].get("busy"), timeout=180000)
    assert panel.entries[-2]["answer"] == shown  # nothing came in after stopping
    assert "[" not in panel.entries[-1]["answer"] or panel.entries[-1]["used"]


def test_without_the_model_the_panel_offers_it(qtbot, win, monkeypatch, tmp_path):  # noqa: F811
    view = opened(qtbot, win, contract(tmp_path / "vertrag.pdf"), monkeypatch,
                  tmp_path / "nothing")  # fmt: skip
    panel = view.side.assistant
    assert panel.offer.isVisibleTo(panel) and not panel.chat.isVisibleTo(panel)
    offered = []
    monkeypatch.setattr(local_ai.ModelDialog, "exec",
                        lambda d: offered.append([m.name for m in d.wanted]) or 0)  # fmt: skip
    panel.load.click()
    assert offered == [["meaning", "assistant"]]  # loaded together: answers need the search
    assert panel.offer.isVisibleTo(panel)


def test_switched_off_by_the_administrator(qtbot, win, monkeypatch, tmp_path):  # noqa: F811
    from pdfunleashed.infrastructure import setup

    monkeypatch.setattr(setup, "policy", lambda root=None: {"ai": False})
    view = opened(qtbot, win, contract(tmp_path / "vertrag.pdf"), monkeypatch)
    assert not view.side.assistant_tab.isVisibleTo(view.side)
    assert view.assistant is None
    win.actions_["find"].trigger()
    assert not view.search.meaning.isVisibleTo(view.search)
