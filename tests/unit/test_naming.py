from datetime import date

from pdfunleashed.domain import naming

TODAY = date(2026, 12, 11)


def test_bill():
    lines = [("Muster Elektro AG", 11), ("Bahnhofstrasse 1", 11), ("Kundennummer 4711", 11),
             ("Datum", 11), ("12. Juni 2026", 11), ("Rechnung 2026-17", 11), ("Total", 11)]  # fmt: skip
    assert naming.suggest(lines, "", TODAY, "scan0001") == [
        "2026-06-12 Rechnung Muster Elektro AG", "Rechnung Muster Elektro AG 2026-06-12",
        "2026-06-12 scan0001",
    ]  # fmt: skip


def test_title():
    lines = [("Jahresplanung", 24), ("der Gemeinde", 24), *[("Text", 11)] * 6]
    assert naming.suggest(lines, "Plan.docx", TODAY, "a") == ["Jahresplanung der Gemeinde"]
    assert naming.suggest(lines, "Plan 27", TODAY, "a")[-1] == "Plan 27"


def test_dates():
    assert naming.find_date(["Geburtsdatum 01.02.1980", "Ort, 3.4.2025"], TODAY) == date(2025, 4, 3)
    assert naming.find_date(["31.02.2025", "Stand 2025-03-04"], TODAY) == date(2025, 3, 4)
    assert naming.find_date(["a 1.1.2020", "Rechnungsdatum: 5.5.24"], TODAY) == date(2024, 5, 5)
    assert naming.find_date(["bis 1.1.2090", "Preis 12.50"], TODAY) is None


def test_nothing():
    assert naming.suggest([], "", TODAY, "a") == []
    assert naming.suggest([("Text", 11)] * 4, "Microsoft Word - x", TODAY, "a") == []
