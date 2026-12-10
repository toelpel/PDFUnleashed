"""Names for a document, from what stands on its first page.

Suggestions only: somebody picks one, or none.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date

KINDS = (
    "Rechnung", "Schlussrechnung", "Offerte", "Angebot", "Auftragsbestätigung", "Lieferschein",
    "Mahnung", "Zahlungserinnerung", "Gutschrift", "Quittung", "Bestellung", "Kündigung",
    "Mietvertrag", "Arbeitsvertrag", "Kaufvertrag", "Vertrag", "Lohnabrechnung", "Lohnausweis",
    "Kontoauszug", "Steuererklärung", "Steuerrechnung", "Veranlagungsverfügung", "Police",
    "Versicherungspolice", "Arbeitszeugnis", "Zeugnis", "Protokoll", "Bericht", "Jahresbericht",
    "Lebenslauf", "Vollmacht", "Einladung", "Arztzeugnis", "Leistungsabrechnung",
)  # fmt: skip
_MONTHS = ("januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september",
           "oktober", "november", "dezember")  # fmt: skip
_NUMBERS = re.compile(r"\b(\d{1,2})\.\s?(\d{1,2})\.\s?((?:19|20)\d\d|\d\d)\b")
_ISO = re.compile(r"\b((?:19|20)\d\d)-(\d\d)-(\d\d)\b")
_WORDS = re.compile(r"\b(\d{1,2})\.?\s+(" + "|".join(_MONTHS) + r")\s+((?:19|20)\d\d)\b", re.I)
_FIRM = re.compile(
    r"(?:[A-ZÄÖÜ0-9][\w&.'-]*\s+(?:(?:und|&|\+|de|der|für)\s+)?){1,4}"
    r"(?:AG|GmbH|SA|Sàrl|KG|SE|Ltd\.?|Inc\.?|LLC|Genossenschaft|Stiftung)\b"
)
_SKIP = re.compile(r"geburt|geboren|geb\.|gültig|valid|birth", re.I)


def _days(text: str) -> list[date]:
    found = []
    for pattern, order in ((_NUMBERS, (3, 2, 1)), (_ISO, (1, 2, 3)), (_WORDS, (3, 2, 1))):
        for m in pattern.finditer(text):
            y, mth, d = (m.group(i) for i in order)
            month = int(mth) if mth.isdigit() else _MONTHS.index(mth.lower()) + 1
            year = int(y) + 2000 if len(y) == 2 else int(y)
            try:
                found.append((m.start(), date(year, month, int(d))))
            except ValueError:
                continue
    return [d for _, d in sorted(found)]


def find_date(lines: Sequence[str], today: date) -> date | None:
    """The date of the letter: one that is named as such, else the first one."""
    first = None
    for n, line in enumerate(lines):
        if _SKIP.search(line):
            continue
        days = [d for d in _days(line) if d.year >= 1990 and d <= today.replace(
            year=today.year + 1, day=min(today.day, 28))]  # fmt: skip
        if not days:
            continue
        if "datum" in line.lower() or (n and "datum" in lines[n - 1].lower()):
            return days[0]
        first = first or days[0]
    return first


def find_kind(lines: Sequence[str]) -> str:
    """«Rechnung», «Vertrag» … if a line starts with it."""
    for line in lines:
        head = re.split(r"[\s:,.]", line.strip(), maxsplit=1)[0].lower()
        for kind in KINDS:
            if head == kind.lower():
                return kind
    return ""


def find_firm(lines: Sequence[str]) -> str:
    for line in lines:
        if m := _FIRM.search(line):
            return " ".join(m.group().split())
    return ""


def find_title(sized: Sequence[tuple[str, float]]) -> str:
    """The largest text, if something is larger than the rest."""
    good = [(t, s) for t, s in sized if sum(c.isalpha() for c in t) >= 4]
    if len(good) < 2:
        return ""
    big = max(s for _, s in good)
    usual = sorted(s for _, s in good)[len(good) // 2]
    if big < 1.15 * usual:
        return ""
    run: list[str] = []
    for text, size in good:
        if size >= big - 0.5:
            run.append(" ".join(text.split()))
        elif run:
            break
    return " ".join(run)[:80].strip()


def suggest(
    sized: Sequence[tuple[str, float]], stated: str, today: date, current: str = ""
) -> list[str]:
    """``sized``: lines of page one from top to bottom with their size."""
    lines = [t for t, _ in sized]
    day = find_date(lines, today)
    firm, title = find_firm(lines), find_title(sized)
    kind = find_kind([title, *lines])
    stamp = f"{day:%Y-%m-%d}" if day else ""
    what = kind or title
    names = [
        [stamp, what, "" if firm in what else firm],
        [what, "" if firm in what else firm, stamp],
        [title],
        [stamp, current if not (stamp and current.startswith(stamp)) else ""],
        [stated if not re.search(r"\.(docx?|xlsx?|pdf|indd)$|^Microsoft|^Untitled|^Unbenannt",
                                 stated, re.I) else ""],
    ]  # fmt: skip
    out: list[str] = []
    for parts in names:
        name = " ".join(p for p in parts if p)
        if name and name not in (stamp, firm, current) and name not in out:
            out.append(name)
    return out[:4]
