"""«QR-Rechnung lesen» through the real window, worker and recogniser."""

import sys
from pathlib import Path

import pymupdf
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QLabel
from test_editing import data, win  # noqa: F401
from test_reading import opened

from pdfunleashed.ui.codes_dialog import CodesDialog

cv2 = pytest.importorskip("cv2")
sys.path.insert(0, str(Path(__file__).parents[1] / "unit"))
from test_qr_bill import payload  # noqa: E402


def code(text: str) -> bytes:
    """As on a bill: medium correction, Swiss cross in the middle."""
    how = cv2.QRCodeEncoder_Params()
    how.correction_level = cv2.QRCODE_ENCODER_CORRECT_LEVEL_M
    picture = cv2.QRCodeEncoder_create(how).encode(text)
    picture = cv2.resize(picture, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST)
    mid, size = picture.shape[0] // 2, picture.shape[0] * 7 // 46
    for reach, tone in ((size // 2, 255), (size * 3 // 7, 0)):
        picture[mid - reach : mid + reach, mid - reach : mid + reach] = tone
    arm = size // 14
    picture[mid - 4 * arm : mid + 4 * arm, mid - arm : mid + arm] = 255
    picture[mid - arm : mid + arm, mid - 4 * arm : mid + 4 * arm] = 255
    return cv2.imencode(".png", picture)[1].tobytes()


def bill(path: Path, *codes: str, text: str = "") -> Path:
    doc = pymupdf.open()
    doc.new_page().insert_text((60, 60), "Begleitbrief")
    page = doc.new_page()
    page.insert_text((60, 60), text or "Rechnung")
    for n, words in enumerate(codes):  # 46 mm, as the standard asks for
        page.insert_image(pymupdf.Rect(190, 600 - 200 * n, 320, 730 - 200 * n), stream=code(words))
    doc.save(path)
    return path


def look(qtbot, win, use):  # noqa: F811
    def now():
        d = QApplication.activeModalWidget()
        if isinstance(d, CodesDialog):
            use(d)
            d.reject()
        else:
            QTimer.singleShot(50, now)

    QTimer.singleShot(50, now)
    win.actions_["codes"].trigger()


def words(d):
    return "\n".join(x.text() for x in d.findChildren(QLabel))


def test_bill(qtbot, win, tmp_path):  # noqa: F811
    path = bill(tmp_path / "R.pdf", payload(), text="Konto CH93 0076 2011 6238 5295 7")
    opened(qtbot, win, path)
    seen = []
    look(qtbot, win, lambda d: seen.append((dict(d.values), words(d), d._copy("IBAN", "x"))))
    qtbot.waitUntil(lambda: bool(seen), timeout=60000)
    values, text, _ = seen[0]
    assert values["IBAN"] == "CH4431999123000889012" and values["Betrag"] == "1949.75"
    assert values["Empfänger"].startswith("Muster & Söhne")
    assert "Seite 2" in text and "CHF 1'949.75" in text
    assert "eine andere IBAN" in text  # the page shows another account
    assert QGuiApplication.clipboard().text() == "x"


def test_other_codes(qtbot, win, tmp_path):  # noqa: F811
    opened(qtbot, win, bill(tmp_path / "R.pdf", "https://example.com/a", "Ein Text"))
    seen = []
    look(qtbot, win, lambda d: seen.append([v for _, v in d.values]))
    qtbot.waitUntil(lambda: bool(seen), timeout=60000)
    assert sorted(seen[0]) == ["Ein Text", "https://example.com/a"]


def test_none(qtbot, win, tmp_path):  # noqa: F811
    opened(qtbot, win, bill(tmp_path / "R.pdf"))
    win.actions_["codes"].trigger()
    qtbot.waitUntil(lambda: "kein lesbarer" in win.message.text(), timeout=60000)
