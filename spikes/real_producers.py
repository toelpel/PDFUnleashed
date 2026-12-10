"""Try native edits on PDFs from real producers, if present in artifacts/producers.

Not part of the automated gate: Word and Edge are not redistributable test dependencies.
"""

import sys

import pymupdf

import edit_gate as eg
from pdfunleashed.infrastructure.pdf import text_edit as te

EDITS = [
    ("24 Monate", "12 Monate"),
    ("1480.50", "1480.12"),
    ("Offerte", "Offertest"),
    ("Artikel", "Artikeln"),
    ("Menge", "Mengen"),
    ("Betrieb", "Vertrieb"),
    ("Wartung", "Wartungen"),
    ("2025-17", "2025-12"),
    ("Blocksatz", "Blocksalz"),
    ("Server", "Serverin"),
    ("Absatz", "Absatzt"),
    ("Herren", "Damen"),
]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for pdf in sorted((eg.ROOT / "artifacts" / "producers").glob("*.pdf")):
        data = pdf.read_bytes()
        doc = pymupdf.open("pdf", data)
        print(
            f"\n{pdf.name}: {doc.metadata['producer']} | {[(f[2], f[3], f[5]) for f in doc[0].get_fonts()]}"
        )
        for old, new in EDITS:
            try:
                te.locate(doc[0], old)
            except te.EditRefused:
                continue
            eg.build_fixtures.OUT = pdf.parent
            status, reason, dt, _ = eg.run(te.replace_text, pdf.stem, old, new, 0)
            print(f"  {status:8} {old!r}->{new!r} {dt * 1000:.0f} ms {reason}")


main()
