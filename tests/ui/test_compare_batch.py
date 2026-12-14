"""Comparing documents and working on many files, through the real window and worker."""

import pymupdf
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QFileDialog
from test_editing import data, win  # noqa: F401

from pdfunleashed.infrastructure.pdf import pdfa
from pdfunleashed.ui.batch import DONE, FAILED, READY, REFUSED, Batch
from pdfunleashed.ui.batch_dialog import BatchDialog
from pdfunleashed.ui.compare_dialog import ChooseDialog, CompareDialog


def pdf(path, *pages, **save):
    doc = pymupdf.open()
    for text in pages:
        doc.new_page(width=595, height=842).insert_text((72, 100), text)
    doc.save(path, **save)
    return path


def when(kind, ready, act):
    def look():
        d = QApplication.activeModalWidget()
        if isinstance(d, kind) and ready(d):
            act(d)
        else:
            QTimer.singleShot(50, look)

    QTimer.singleShot(50, look)


# ------------------------------------------------------------------ comparing
def test_compare_with_a_file(qtbot, win, tmp_path, monkeypatch):  # noqa: F811
    old = pdf(tmp_path / "alt.pdf", "Frist zehn Tage", "Seite zwei", "Schluss der Sache")
    new = pdf(tmp_path / "neu.pdf", "Frist dreissig Tage", "Schluss der Sache")
    win.open_path(new)
    qtbot.waitUntil(lambda: len(win.views()) == 1, timeout=15000)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a: (str(old), ""))
    seen = []

    def choose(d):
        assert not d.ok.isEnabled()
        d.old.setCurrentIndex(d.old.count() - 1)
        d.old.activated.emit(d.old.currentIndex())
        assert d.paths() == (old, new)
        d._swap()
        assert d.paths() == (new, old)
        d._swap()
        d.ok.click()

    def check(d):
        seen.extend(d.list.item(i).text() for i in range(d.list.count()))
        assert d.list.currentRow() == 0 and d.sides[0].sheet.current["old"] == "zehn"
        d.step(1)
        assert d.sides[1].stack.currentIndex() == 1  # no such page there
        d.zoom(1)
        seen.append(d.state.text())
        d.accept()

    when(ChooseDialog, lambda _d: True, choose)
    when(CompareDialog, lambda d: "Untersch" in d.state.text(), check)
    win.actions_["compare"].trigger()
    qtbot.waitUntil(lambda: bool(seen) and "2 Unterschiede" in seen[-1], timeout=20000)
    assert seen[0] == "Seite 1: «zehn» wurde zu «dreissig»"
    assert "(alt) wurde entfernt" in seen[1]


def test_equal_documents(qtbot, win, tmp_path):  # noqa: F811
    for name in ("a", "b"):
        win.open_path(pdf(tmp_path / f"{name}.pdf", "Gleich"))
        qtbot.waitUntil(
            lambda n=name: f"{n}.pdf" in [v.path.name for v in win.views()], timeout=15000
        )
    a, b = win.views()
    dialog = CompareDialog(win, a, b)
    qtbot.waitUntil(lambda: "Keine Unterschiede" in dialog.state.text(), timeout=15000)
    dialog.reject()


def test_scrolling_together(qtbot, win, tmp_path):  # noqa: F811
    for name in ("a", "b"):
        win.open_path(pdf(tmp_path / f"{name}.pdf", f"Text {name}"))
        qtbot.waitUntil(
            lambda n=name: f"{n}.pdf" in [v.path.name for v in win.views()], timeout=15000
        )
    dialog = CompareDialog(win, *win.views())
    dialog.show()
    for _ in range(4):
        dialog.zoom(1)
    a, b = (s.scroll.verticalScrollBar() for s in dialog.sides)
    assert a.maximum() > 0
    a.setValue(a.maximum() // 2)
    assert abs(b.value() - a.value()) < 5
    dialog.reject()


# ------------------------------------------------------------------ many files
@pytest.fixture
def batch(qtbot, win):  # noqa: F811
    b = Batch(win._worker, win._recogniser, win.store)
    yield b
    b.release()


def checked(qtbot, b):
    qtbot.waitUntil(lambda: all(i.state in (READY, REFUSED) for i in b.items), timeout=15000)


def run(qtbot, b, folder=None):
    b.start(folder)
    qtbot.waitUntil(lambda: not b.running, timeout=60000)


def files(tmp_path):
    (tmp_path / "bad.pdf").write_bytes(b"kein PDF")
    return [
        pdf(tmp_path / "eins.pdf", "Erste", "Zweite", "Dritte"),
        tmp_path / "bad.pdf",
        pdf(tmp_path / "geheim.pdf", "x", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw1234"),
    ]  # fmt: skip


def test_dry_run_tells_what_would_happen(qtbot, batch, tmp_path):
    paths = files(tmp_path)
    batch.add(paths)
    checked(qtbot, batch)
    assert [i.state for i in batch.items] == [READY, REFUSED, REFUSED]
    assert "3 Seiten" in batch.items[0].text and "Passwort" in batch.items[2].text
    assert sorted(p.name for p in tmp_path.glob("*.pdf")) == ["bad.pdf", "eins.pdf", "geheim.pdf"]
    batch.set_kind("split", {"every": 2})
    assert "2 neue Dateien" in batch.items[0].text
    batch.add(paths)  # nothing twice
    assert len(batch.items) == 3


def test_split_and_report(qtbot, batch, tmp_path):
    batch.add(files(tmp_path))
    batch.set_kind("split", {"every": 2})
    checked(qtbot, batch)
    out = tmp_path / "neu"
    out.mkdir()
    run(qtbot, batch, out)
    assert batch.items[0].state == DONE
    assert sorted(p.name for p in out.iterdir()) == ["eins 1-2.pdf", "eins 3.pdf"]
    assert pymupdf.open(out / "eins 3.pdf")[0].get_text().strip() == "Dritte"
    report = batch.report()
    assert "eins 1-2.pdf" in report and "Nicht möglich" in report and "Passwort" in report


@pytest.mark.parametrize(("kind", "options", "names"), [
    ("rotate", {"degrees": 90}, ["eins gedreht.pdf"]),
    ("pdfa", {}, ["eins PDF-A.pdf"]),
    ("text", {}, ["eins.txt"]),
    ("word", {}, ["eins.docx"]),
    ("images", {"format": "png", "dpi": 96}, ["eins 1.png", "eins 2.png", "eins 3.png"]),
])  # fmt: skip
def test_kinds(qtbot, batch, tmp_path, kind, options, names):
    source = files(tmp_path)[0]
    before = source.read_bytes()
    batch.add([source])
    batch.set_kind(kind, options)
    checked(qtbot, batch)
    out = tmp_path / "neu"
    out.mkdir()
    run(qtbot, batch, out)
    assert sorted(p.name for p in out.iterdir()) == names
    assert source.read_bytes() == before
    if kind == "rotate":
        assert [p.rotation for p in pymupdf.open(out / names[0])] == [90, 90, 90]
    if kind == "pdfa":
        assert pdfa.claim(pymupdf.open(out / names[0])) == "2B"
        assert batch.items[0].text.endswith("PDF/A-2b")


def test_bates_numbers_go_on_from_file_to_file(qtbot, batch, tmp_path):
    first = pdf(tmp_path / "a.pdf", "Eins", "Zwei", "Drei")
    second = pdf(tmp_path / "b.pdf", "Vier", "Fünf")
    (tmp_path / "bad.pdf").write_bytes(b"kein PDF")
    batch.add([first, tmp_path / "bad.pdf", second])
    batch.set_kind("bates", {"prefix": "AKTE-", "start": 7, "digits": 4})
    checked(qtbot, batch)
    # A file that cannot be opened takes no numbers.
    assert "AKTE-0007 – AKTE-0009" in batch.items[0].text
    assert "AKTE-0010 – AKTE-0011" in batch.items[2].text
    batch.remove([batch.items[0]])
    assert "AKTE-0007 – AKTE-0008" in batch.items[1].text
    batch.add([first])  # now at the end
    checked(qtbot, batch)
    out = tmp_path / "neu"
    out.mkdir()
    run(qtbot, batch, out)
    assert sorted(p.name for p in out.iterdir()) == ["a AKTE-0009.pdf", "b AKTE-0007.pdf"]
    texts = [p.get_text() for p in pymupdf.open(out / "a AKTE-0009.pdf")]
    assert "AKTE-0009" in texts[0] and "AKTE-0011" in texts[2] and "Eins" in texts[0]
    assert "AKTE-0008" in pymupdf.open(out / "b AKTE-0007.pdf")[1].get_text()


def test_naming_after_the_content(qtbot, batch, tmp_path):
    letter = pdf(tmp_path / "scan001.pdf", "Rechnung 17")
    with pymupdf.open(letter) as doc:
        doc[0].insert_text((60, 120), "Muster AG")
        doc[0].insert_text((60, 160), "12.06.2026")
        doc.save(tmp_path / "scan002.pdf")
    blank = pdf(tmp_path / "leer.pdf", "")
    before = (tmp_path / "scan002.pdf").read_bytes()
    batch.add([tmp_path / "scan002.pdf", blank])
    batch.set_kind("names", {})
    checked(qtbot, batch)
    assert "2026-06-12 Rechnung Muster AG.pdf" in batch.items[0].text
    assert batch.items[1].state == REFUSED
    out = tmp_path / "neu"
    out.mkdir()
    run(qtbot, batch, out)
    made = out / "2026-06-12 Rechnung Muster AG.pdf"
    assert list(out.iterdir()) == [made] and made.read_bytes() == before


def test_existing_files_are_kept(qtbot, batch, tmp_path):
    source = files(tmp_path)[0]
    (tmp_path / "eins.txt").write_text("wichtig")
    batch.add([source])
    batch.set_kind("text", {})
    checked(qtbot, batch)
    run(qtbot, batch)
    assert (tmp_path / "eins.txt").read_text() == "wichtig"
    assert "Erste" in (tmp_path / "eins (2).txt").read_text()


def test_one_failure_does_not_stop_the_rest(qtbot, batch, tmp_path):
    a = pdf(tmp_path / "a.pdf", "A")
    b = pdf(tmp_path / "b.pdf", "B")
    batch.add([a, b])
    batch.set_kind("text", {})
    checked(qtbot, batch)
    a.unlink()  # gone in the meantime
    run(qtbot, batch)
    assert [i.state for i in batch.items] == [FAILED, DONE]


def test_recognising(qtbot, batch, tmp_path):
    pytest.importorskip("rapidocr")
    pix = pymupdf.open(
        pdf(tmp_path / "t.pdf", "Rechnung Nummer 4821 an Frau Beispiel, zahlbar bis Ende Mai")
    )[0].get_pixmap(dpi=200)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, pixmap=pix)
    doc.save(tmp_path / "scan.pdf")
    batch.add([tmp_path / "scan.pdf", tmp_path / "t.pdf"])
    batch.set_kind("ocr", {})
    checked(qtbot, batch)
    run(qtbot, batch)
    assert [i.state for i in batch.items] == [DONE, DONE]
    assert batch.items[0].made, batch.items[0].text
    assert "4821" in pymupdf.open(tmp_path / "scan durchsuchbar.pdf")[0].get_text()
    assert "keine neue Datei" in batch.items[1].text


def test_dialog(qtbot, win, batch, tmp_path):  # noqa: F811
    dialog = BatchDialog(win, batch, files(tmp_path))
    dialog.show()
    qtbot.waitUntil(dialog.go.isEnabled, timeout=15000)
    assert dialog.list.topLevelItemCount() == 3
    qtbot.waitUntil(lambda: "2 nicht möglich" in dialog.state.text(), timeout=15000)
    assert "1 bereit" in dialog.state.text()
    dialog.what.setCurrentIndex(dialog.what.findData("text"))
    dialog.go.click()
    qtbot.waitUntil(lambda: "1 fertig" in dialog.state.text(), timeout=15000)
    assert (tmp_path / "eins.txt").exists()
    assert dialog.report_button.isVisible() and dialog.open_button.isVisible()
    dialog.list.topLevelItem(1).setSelected(True)
    dialog.remove_button.click()
    assert len(batch.items) == 2
    dialog.reject()
