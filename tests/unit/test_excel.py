import zipfile
from xml.etree import ElementTree

import pytest

from pdfunleashed.infrastructure import excel


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("12", 12), ("3.20", 3.2), ("1'949.75", 1949.75), ("1 000", 1000), ("-5", -5),
        ("1.234,50", 1234.5), ("12,5", 12.5), ("0", 0), ("\u22127.5", -7.5),
        ("1.234", None), ("007", None), ("12.06.2026", None), ("CHF 5", None), ("", None),
        ("1234567890123456", None), ("044 123 45 67", None), ("12'34", None), ("5 %", None),
    ],
)  # fmt: skip
def test_numbers(text, value):
    found = excel.number(text)
    assert (found[0] if found else None) == value


def test_columns():
    assert [excel.column(n) for n in (0, 25, 26, 701, 702)] == ["A", "Z", "AA", "ZZ", "AAA"]


def test_file(tmp_path):
    excel.write(tmp_path / "a.xlsx", [["Art & <b>", "Preis"], ["Brot", "1'003.20"], ["", "=1+1"]])
    with zipfile.ZipFile(tmp_path / "a.xlsx") as z:
        for name in z.namelist():
            ElementTree.fromstring(z.read(name))
        root = ElementTree.fromstring(z.read("xl/worksheets/sheet1.xml"))
    ns = f"{{{excel._MAIN}}}"
    cells = {c.get("r"): c for c in root.iter(f"{ns}c")}
    assert cells["A1"].find(f"{ns}is/{ns}t").text == "Art & <b>"
    assert cells["B2"].find(f"{ns}v").text == "1003.2" and cells["B2"].get("s") == "4"
    assert cells["B3"].get("t") == "inlineStr"  # never a formula
    assert "A3" not in cells
