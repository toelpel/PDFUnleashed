"""What a signed document says when it is opened, and the window with the details."""

from test_editing import data, open_copy, win  # noqa: F401

from pdfunleashed.ui import signatures_dialog
from pdfunleashed.ui.signatures_dialog import BAD, OK, SignaturesDialog, lines, summary


def item(**changes):
    base = {
        "field": "Unterschrift", "page": 0, "signer": "Anna Muster", "organisation": "",
        "issuer": "Test-CA", "when": "2026-12-01T09:30:00+00:00", "stamped": False,
        "intact": True, "whole": True, "changed": False, "cert_valid": True,
        "self_signed": False, "problem": "", "reason": "", "place": "",
    }  # fmt: skip
    return base | changes


def test_summaries():
    assert summary([item()])[0] == "success"
    assert "Anna Muster am 01.12.2026" in summary([item()])[1]
    assert summary([item(problem="digest", intact=False)])[0] == "error"
    assert summary([item(whole=False, changed=True)])[0] == "warning"
    assert summary([item(problem="unknown_kind")])[0] == "warning"
    two = summary([item(whole=False), item(signer="Beat Beispiel")])
    assert two[0] == "success" and "2 digitale Signaturen" in two[1] and "Beat" in two[1]


def test_lines_never_call_a_broken_signature_good():
    marks = [m for m, _ in lines(item(problem="digest", intact=False))]
    assert marks[0] == BAD and OK not in marks[:1]
    assert any("selbst" in t for _, t in lines(item(self_signed=True)))
    assert any(m == BAD for m, _ in lines(item(cert_valid=False)))


def wait_message(qtbot, win, text):  # noqa: F811
    qtbot.waitUntil(lambda: text in win.message.text(), timeout=15000)


def test_an_intact_signature_is_named_on_opening(qtbot, win, open_copy):  # noqa: F811
    open_copy("signed")
    wait_message(qtbot, win, "Digital signiert von Anna Muster")
    assert "unverändert" in win.message.text()


def test_a_tampered_signature_is_an_error(qtbot, win, open_copy):  # noqa: F811
    open_copy("signed_tampered")
    wait_message(qtbot, win, "ungültig")
    assert win.message._severity == "error"


def test_the_details(qtbot, win, open_copy, monkeypatch):  # noqa: F811
    shown = []
    monkeypatch.setattr(SignaturesDialog, "exec", lambda d: shown.append(d) or 0)
    open_copy("signed_twice")
    assert win.actions_["signatures"].isEnabled()
    win.actions_["signatures"].trigger()
    qtbot.waitUntil(lambda: bool(shown), timeout=15000)
    texts = [
        w.text() for w in shown[0].findChildren(signatures_dialog.QWidget) if hasattr(w, "text")
    ]
    joined = " ".join(t for t in texts if isinstance(t, str))
    assert "Anna Muster" in joined and "Beat Beispiel" in joined and "nur Ergänzungen" in joined
    assert "Validator des Bundes" in joined


def test_unsigned_documents_have_nothing_to_check(qtbot, win, open_copy):  # noqa: F811
    open_copy("base14_text")
    assert not win.actions_["signatures"].isEnabled()
