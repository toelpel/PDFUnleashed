"""Text out of a document is shown as it is and loads nothing (docs/report-2026-12-13-security.md)."""

from pathlib import Path

import pymupdf
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QImage, QTextDocument
from PySide6.QtWidgets import QLabel, QMessageBox

from pdfunleashed.infrastructure.pdf.document import PdfDocument, _visible
from pdfunleashed.ui import dialogs
from pdfunleashed.ui.components import MessageBar, label, plain
from pdfunleashed.ui.page_dialogs import safe_name

TURNED = "rechnung\u202efdp.exe"  # shows as «rechnungexe.pdf»


def _picture(folder: Path) -> str:
    """A tall picture on this computer, standing in for one on another (file://server/a.png)."""
    picture = folder / "tall.png"
    QImage(20, 300, QImage.Format.Format_RGB32).save(str(picture))
    return picture.as_uri()


def test_qt_would_fetch_pictures_named_in_text(qapp, tmp_path):
    # Why the rest matters: a label of its own accord takes this for HTML and loads the picture.
    assert QLabel(f'Titel <img src="{_picture(tmp_path)}">').sizeHint().height() > 250


def test_labels_and_messages_show_text_as_it_is(qapp, tmp_path):
    text = f'Titel <img src="{_picture(tmp_path)}">'
    shown = label(text)
    assert shown.sizeHint().height() < 100
    assert shown.text() == text
    bar = MessageBar()
    bar.show_message("error", text)
    assert bar._text.sizeHint().height() < 100


def test_tooltips_show_the_text_as_it_is(qapp, tmp_path):
    tip = plain(f'Titel <img src="{_picture(tmp_path)}">')
    assert QLabel(tip).sizeHint().height() < 100
    for text in ("<b>fett</b>", "a & b", "eins\nzwei"):
        doc = QTextDocument()
        doc.setHtml(plain(text))
        assert doc.toPlainText().replace(" ", "\n") == text
    assert plain("") == ""


def test_link_question_names_the_real_server(qapp, monkeypatch):
    seen = []

    def answer(box):
        seen.append((box.textFormat(), box.informativeText()))
        box.escapeButton().click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", answer)
    for url, server in (
        ("https://www.bank.ch@evil.example/login", "evil.example"),
        ("https://аpple.com/", "xn--pple-43d.com"),  # Cyrillic «а»
    ):
        assert not dialogs.confirm_link(None, QUrl(url))
        form, detail = seen.pop()
        assert form == Qt.TextFormat.PlainText
        assert detail.endswith(f"Server: {server}")
    assert not dialogs.confirm_link(None, QUrl("mailto:a@b.ch"))
    assert "Server" not in seen.pop()[1]


def test_attachments_keep_their_origin(tmp_path):
    source = tmp_path / "aus dem Netz.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.embfile_add("x", b"MZ", filename="rechnung.exe")
    doc.save(source)
    note = b"[ZoneTransfer]\r\nZoneId=3\r\nHostUrl=https://example.org/a.pdf\r\n"
    (tmp_path / f"{source.name}:Zone.Identifier").write_bytes(note)
    opened = PdfDocument.open(source, tmp_path / "work", None)
    try:
        target = tmp_path / "out.exe"
        opened.save_attachment("x", target)
    finally:
        opened.close()
    assert target.read_bytes() == b"MZ"
    # The note goes with the file, so Windows asks before it runs.
    assert (tmp_path / "out.exe:Zone.Identifier").read_bytes() == note


def test_names_lose_marks_that_turn_the_text():
    # PyMuPDF 1.28 happens to garble these marks already; that is not to be relied upon.
    assert _visible(TURNED) == "rechnungfdp.exe"
    assert safe_name(TURNED) == "rechnung fdp.exe"


def test_attachments_from_local_files_get_no_note(tmp_path):
    source = tmp_path / "lokal.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.embfile_add("a.txt", b"hallo")
    doc.save(source)
    opened = PdfDocument.open(source, tmp_path / "work", None)
    try:
        opened.save_attachment("a.txt", tmp_path / "a.txt")
    finally:
        opened.close()
    assert not (tmp_path / "a.txt:Zone.Identifier").exists()
