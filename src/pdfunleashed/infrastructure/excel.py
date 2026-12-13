"""A table as an Excel file. Numbers become numbers, everything else stays as it is written."""

from __future__ import annotations

import re
import zipfile
from collections.abc import Sequence
from pathlib import Path

_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006"
_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_GROUPS = re.compile(r"(?<=[0-9])['\u2019\u00a0\u202f ](?=[0-9]{3})")
_PLAIN = re.compile(r"[-+\u2212]?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")
_COMMA = re.compile(r"[-+\u2212]?[1-9][0-9]{0,2}(?:\.[0-9]{3})*,[0-9]{1,2}")


def number(text: str) -> tuple[float, int] | None:
    """The number a cell shows and its decimals; None if it is not clearly one."""
    plain = _GROUPS.sub("", text.strip())
    if _COMMA.fullmatch(plain):
        plain = plain.replace(".", "").replace(",", ".")
    if not _PLAIN.fullmatch(plain) or sum(c.isdigit() for c in plain) > 15:
        return None
    decimals = len(plain.partition(".")[2])
    if decimals == 3:  # 1.234 may be one or a thousand
        return None
    return float(plain.replace("\u2212", "-")), decimals


def column(n: int) -> str:
    name = ""
    n += 1
    while n:
        n, rest = divmod(n - 1, 26)
        name = chr(65 + rest) + name
    return name


def write(path: Path, rows: Sequence[Sequence[str]], sheet: str = "Tabelle") -> None:
    body = []
    widths: list[int] = []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, text in enumerate(row):
            if c == len(widths):
                widths.append(8)
            widths[c] = min(60, max(widths[c], len(text) + 2))
            at = f"{column(c)}{r}"
            if not text:
                continue
            if found := number(text):
                value, decimals = found
                style = 1 if "'" in text or "\u2019" in text else 0
                style = 2 * style + (decimals > 0) + 1 if decimals <= 2 else 0
                cells.append(f'<c r="{at}" s="{style}"><v>{value!r}</v></c>')
            else:
                clean = "".join(x if x >= " " or x == "\n" else " " for x in text)
                cells.append(f'<c r="{at}" t="inlineStr"><is><t xml:space="preserve">'
                             f"{_escape(clean)}</t></is></c>")  # fmt: skip
        body.append(f'<row r="{r}">{"".join(cells)}</row>')
    cols = "".join(
        f'<col min="{n}" max="{n}" width="{w}" customWidth="1"/>' for n, w in enumerate(widths, 1)
    )
    name = re.sub(r"[\[\]:*?/\\\\]", " ", sheet)[:31].strip() or "Tabelle"
    files = {
        "[Content_Types].xml": (
            f'<Types xmlns="{_PKG}/content-types"><Default Extension="rels" ContentType='
            '"application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{_TYPE}.sheet.main+xml"/>'
            f'<Override PartName="/xl/styles.xml" ContentType="{_TYPE}.styles+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            f'ContentType="{_TYPE}.worksheet+xml"/></Types>'
        ),
        "_rels/.rels": (
            f'<Relationships xmlns="{_PKG}/relationships"><Relationship Id="r1" '
            f'Type="{_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>'
        ),
        "xl/workbook.xml": (
            f'<workbook xmlns="{_MAIN}" xmlns:r="{_REL}"><sheets>'
            f'<sheet name="{_escape(name, quote=True)}" sheetId="1" r:id="r1"/>'
            "</sheets></workbook>"
        ),
        "xl/_rels/workbook.xml.rels": (
            f'<Relationships xmlns="{_PKG}/relationships"><Relationship Id="r1" '
            f'Type="{_REL}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="r2" '
            f'Type="{_REL}/styles" Target="styles.xml"/></Relationships>'
        ),
        "xl/styles.xml": (
            f'<styleSheet xmlns="{_MAIN}"><fonts count="1"><font><sz val="11"/>'
            '<name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill '
            'patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border>'
            '</borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" '
            'borderId="0"/></cellStyleXfs><cellXfs count="5">'
            + "".join(
                f'<xf numFmtId="{f}" fontId="0" fillId="0" borderId="0" xfId="0" '
                'applyNumberFormat="1"/>'
                for f in (0, 0, 2, 3, 4)  # as it is, 1, 1.00, 1'000, 1'000.00
            )
            + "</cellXfs></styleSheet>"
        ),
        "xl/worksheets/sheet1.xml": (
            f'<worksheet xmlns="{_MAIN}">{f"<cols>{cols}</cols>" if cols else ""}'
            f"<sheetData>{''.join(body)}</sheetData></worksheet>"
        ),
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, _HEAD + text)


def _escape(text: str, quote: bool = False) -> str:
    """As ``xml.sax.saxutils.escape``, which would bring urllib and http into every start."""
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return text.replace('"', "&quot;") if quote else text
