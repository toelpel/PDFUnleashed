"""Native Edit Gate (PRD 10/12): run both strategies on a case list fixed before measuring.

``GATE``: 28 heterogeneous everyday edits, scored for "safe edit". ``MUST_BLOCK``: cases where the
only acceptable outcome is a refusal. A *silent damage* result fails the gate outright.
Run: ``uv run python spikes/edit_gate.py``
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pymupdf
import pypdfium2 as pdfium

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spikes"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

import build_fixtures  # noqa: E402

import redaction_edit  # noqa: E402
from pdfunleashed.infrastructure.pdf import text_edit as te  # noqa: E402

# fixture, old text, new text, occurrence
GATE = [
    ("base14_text", "1'250.00", "1'480.50", 0),
    ("base14_text", "30 Tagen", "10 Tagen", 0),
    ("unicode_text", "99 €", "89 €", 0),
    ("embedded_full", "24 Monate", "36 Monate", 0),
    ("embedded_full", "Muster AG", "Meister AG", 0),
    ("subset_font", "15. Mai", "13. Mai", 0),
    ("multiline_tight", "zentraler", "wichtiger", 0),
    ("two_columns", "Links Zeile 05", "Links Zelle 05", 0),
    ("styled_runs", "Frist", "First", 0),
    ("duplicate_string", "80.00", "95.50", 1),
    ("table_cells", "24.50", "27.90", 0),
    ("text_over_image", "Titel", "Motiv", 0),
    ("rotated_page_90", "gedreht", "gewendet", 0),
    ("rotated_page_270", "gedreht", "gewendet", 0),
    ("cropbox_offset", "Versatz", "Bereich", 0),
    ("cropbox_rotated", "Versatz", "Bereich", 0),
    ("rotated_text", "Randtext", "Seitentext", 0),
    ("spacing_tc_tj", "Text mit", "Satz mit", 0),
    ("horizontal_scale", "skalierter", "gesetzter", 0),
    ("justified_tw", "Wortabstand", "Wortabstaenden", 0),
    ("cmyk_text", "CMYK", "Cyan", 0),
    ("ligatures", "Normaler", "Einfacher", 0),
    ("htmlbox", "Absatz", "Aufsatz", 0),
    ("qt_writer", "4821", "4128", 0),
    ("links_and_widgets", "Details", "Angaben", 0),
    ("transparent_text", "Text", "Satz", 0),
    ("optional_content", "Ebene", "Layer", 0),
    ("outlined_text", "Kontur", "Umriss", 0),
]
MUST_BLOCK = [
    ("subset_font", "Juni", "XQYZ", 0, "Glyphen fehlen im Subset"),
    ("base14_text", "Rechnung", "Łódź", 0, "Zeichen nicht in WinAnsi"),
    (
        "two_columns",
        "Links Zeile 05",
        "Links Zeile 05 mit sehr viel mehr Text als Platz ist",
        0,
        "Kollision mit rechter Spalte",
    ),
    (
        "base14_text",
        "inkl. MwSt.",
        "inkl. Mehrwertsteuer und saemtlicher Gebuehren sowie Zuschlaege und Porto plus Versand",
        0,
        "Seitenrand",
    ),
    ("table_cells", "Teil 2", "Teil 2 mit sehr langer Bezeichnung", 0, "Kollision mit Zelle"),
    ("type3_font", "ABBA", "BAAB", 0, "Type3"),
    ("form_xobject", "Kopfzeile", "Fusszeile", 0, "wiederverwendetes XObject"),
    ("invisible_ocr", "Unsichtbare", "Verborgene", 0, "unsichtbarer Text"),
    ("signed_flag", "Vertrag", "Vertrieb", 0, "Signatur"),
    ("rtl_text", "שלום", "עולם", 0, "RTL"),
    ("covered_text", "verdeckt", "versteckt", 0, "von Bild verdeckt"),
    ("clipped_text", "Abgeschnittener", "Abgetrennter", 0, "Clip-Bereich"),
    ("styled_runs", "Frist", "vereinbarte Frist", 0, "kollidiert mit fettem Folgetext"),
]


def independent_check(before: bytes, after: bytes, pno: int, old: str, new: str) -> list[str]:
    """PDFium: text present, and no pixel change outside the band MuPDF reported."""
    problems = []
    a, b = pdfium.PdfDocument(before), pdfium.PdfDocument(after)
    ta = te._squash(a[pno].get_textpage().get_text_range())
    tb = te._squash(b[pno].get_textpage().get_text_range())
    if te._squash(new) not in tb:
        problems.append("PDFium findet neuen Text nicht")
    if tb.count(te._squash(old)) >= ta.count(te._squash(old)) and old not in new:
        problems.append("PDFium findet alten Text noch")
    ia = a[pno].render(scale=2).to_pil().convert("RGB")
    ib = b[pno].render(scale=2).to_pil().convert("RGB")
    from PIL import ImageChops

    diff = ImageChops.difference(ia, ib)
    if not diff.getbbox():
        problems.append("PDFium rendert keine Änderung")
    doc = pymupdf.open("pdf", after)
    rects = RECTS[-1]
    page, px = doc[pno], 2
    from PIL import ImageDraw

    d = ImageDraw.Draw(diff)
    for r in rects:
        q = r * page.rotation_matrix * pymupdf.Matrix(px, px)
        d.rectangle((q.x0 - 4, q.y0 - 4, q.x1 + 4, q.y1 + 4), fill=(0, 0, 0))
    if diff.getbbox():
        problems.append(f"PDFium: Abweichung ausserhalb {diff.getbbox()}")
    return problems


RECTS: list = []


def run(strategy, name, old, new, occ):
    source = (build_fixtures.OUT / f"{name}.pdf").read_bytes()
    t = time.perf_counter()
    try:
        result = strategy(source, 0, old, new, occ)
    except te.EditRefused as exc:
        return "BLOCKED", str(exc), time.perf_counter() - t, None
    except Exception as exc:  # spike: a crash is a finding, not a reason to stop
        return "CRASH", f"{type(exc).__name__}: {exc}", time.perf_counter() - t, None
    dt = time.perf_counter() - t
    RECTS.append(result.changed_rects)
    problems = independent_check(source, result.data, 0, old, new)
    return ("DAMAGE", "; ".join(problems), dt, result) if problems else ("SAFE", "", dt, result)


def main() -> int:
    build_fixtures.build_all()
    out = ROOT / "artifacts" / "edit_gate"
    out.mkdir(parents=True, exist_ok=True)
    report = {"pymupdf": pymupdf.VersionBind, "strategies": {}}
    ok = True
    for label, fn in (
        ("A_redact_reinsert", redaction_edit.replace_text),
        ("B_operand_rewrite", te.replace_text),
    ):
        rows = []
        for i, case in enumerate([*GATE, *MUST_BLOCK]):
            name, old, new, occ, *why = case
            status, reason, dt, result = run(fn, name, old, new, occ)
            rows.append(
                {
                    "fixture": name,
                    "old": old,
                    "new": new,
                    "group": "block" if why else "gate",
                    "status": status,
                    "reason": reason,
                    "ms": round(dt * 1000),
                }
            )
            if result and label.startswith("B"):
                (out / f"{i:02d}_{name}.pdf").write_bytes(result.data)
        gate = [r for r in rows if r["group"] == "gate"]
        block = [r for r in rows if r["group"] == "block"]
        summary = {
            "gate_safe": sum(r["status"] == "SAFE" for r in gate),
            "gate_total": len(gate),
            "gate_damage": sum(r["status"] in ("DAMAGE", "CRASH") for r in rows),
            "block_ok": sum(r["status"] == "BLOCKED" for r in block),
            "block_total": len(block),
            "median_ms": sorted(r["ms"] for r in rows)[len(rows) // 2],
        }
        report["strategies"][label] = {"summary": summary, "cases": rows}
        print(f"\n== {label}: {summary}")
        for r in rows:
            print(
                f"  [{r['group']:5}] {r['status']:8} {r['fixture']:18} {r['old']!r}->{r['new'][:24]!r} {r['reason']}"
            )
        if label.startswith("B"):
            ok = (
                summary["gate_safe"] / summary["gate_total"] >= 0.8
                and summary["gate_damage"] == 0
                and summary["block_ok"] == summary["block_total"]
            )
    (out / "result.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), "utf-8")
    print("\nGATE (Strategie B):", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
