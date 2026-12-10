"""OCR baseline (PRD 7): CER/WER per language and quality class, latency, RAM, network-free.

The pages are SYNTHETIC (rendered text with scan artefacts), so the transcription is exact, but
the result says nothing certain about real scans. Run: ``uv run python spikes/ocr_benchmark.py``
"""

from __future__ import annotations

import ctypes
import difflib
import io
import json
import random
import statistics
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NETWORK: list[str] = []


def _audit(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        NETWORK.append(f"{event} {args[-2:]}")
        raise PermissionError("network blocked by the benchmark")


sys.addaudithook(_audit)

import pymupdf  # noqa: E402
from PIL import Image, ImageFilter  # noqa: E402

from pdfunleashed.domain.ocr import level  # noqa: E402
from pdfunleashed.infrastructure.ocr.provider import RapidOcrProvider  # noqa: E402

TEXTS = {
    "de": [
        "Rechnung Nr. 2025-0417\nZürich, 15. März 2025\nSehr geehrte Frau Müller\nFür die geleisteten Arbeiten erlauben wir uns, folgende Beträge in Rechnung zu stellen:\nBeratung 12.5 Stunden zu CHF 185.00, total CHF 2'312.50\nÜbersetzung und Prüfung der Verträge, pauschal CHF 1'040.00\nZahlbar innert 30 Tagen auf IBAN CH93 0076 2011 6238 5295 7.\nBei verspäteter Zahlung wird ein Verzugszins von 5.0 % erhoben.\nFreundliche Grüsse, Muster Treuhand AG",
        "Protokoll der Gemeindeversammlung\nDie Präsidentin eröffnet die Sitzung um 19.30 Uhr und begrüsst 48 Stimmberechtigte.\nDas Geschäft über die Sanierung des Schulhauses wird ausführlich erläutert.\nMehrere Bürger äussern Bedenken wegen der höheren Kosten für die Wärmedämmung.\nDer Antrag wird mit 31 zu 14 Stimmen bei 3 Enthaltungen angenommen.\nNächste Versammlung: Dienstag, 9. September 2025, Mehrzweckhalle.",
    ],
    "en": [
        "Invoice No. 2025-0417\nLondon, 15 March 2025\nDear Mr. Thompson\nPlease find below the charges for services rendered during the first quarter:\nConsulting 12.5 hours at GBP 145.00, total GBP 1,812.50\nTravel expenses (receipts attached) GBP 236.40\nPayment is due within 30 days to account GB29 NWBK 6016 1331 9268 19.\nLate payments are subject to interest of 4.5% per annum.\nKind regards, Example Services Ltd.",
        "Minutes of the quarterly meeting\nThe chair opened the meeting at 9:15 am and welcomed all 23 participants.\nRevenue increased by 8.7% compared with the previous year, reaching $4,316,000.\nSeveral members questioned whether the proposed timeline was realistic.\nThe motion was carried with 17 votes in favour, 4 against and 2 abstentions.\nThe next meeting will be held on Thursday, 12 June 2025.",
    ],
    "fr": [
        "Facture n° 2025-0417\nGenève, le 15 mars 2025\nChère Madame Lefèvre\nNous vous prions de trouver ci-après le détail des prestations effectuées :\nConseil 12.5 heures à CHF 185.00, total CHF 2'312.50\nFrais de déplacement reçus et contrôlés CHF 236.40\nPayable à 30 jours sur le compte CH93 0076 2011 6238 5295 7.\nTout retard entraîne un intérêt moratoire de 5.0 %.\nAvec nos salutations distinguées, Fiduciaire Exemple SA",
        "Procès-verbal de l'assemblée générale\nLa présidente ouvre la séance à 19 h 30 et salue les 48 membres présents.\nLe projet de rénovation du bâtiment scolaire a été longuement débattu.\nPlusieurs citoyens s'inquiètent du coût élevé de l'isolation thermique.\nLa proposition est acceptée par 31 voix contre 14, avec 3 abstentions.\nProchaine réunion : mardi 9 septembre 2025, à l'hôtel de ville.",
    ],
    "it": [
        "Fattura n. 2025-0417\nLugano, 15 marzo 2025\nGentile Signora Bianchi\nCi permettiamo di fatturare le seguenti prestazioni per il primo trimestre:\nConsulenza 12.5 ore a CHF 185.00, totale CHF 2'312.50\nSpese di viaggio (ricevute allegate) CHF 236.40\nPagabile entro 30 giorni sul conto CH93 0076 2011 6238 5295 7.\nIn caso di ritardo verrà applicato un interesse del 5.0 %.\nCordiali saluti, Fiduciaria Esempio SA",
        "Verbale dell'assemblea comunale\nLa presidente apre la seduta alle 19.30 e saluta i 48 aventi diritto di voto.\nIl progetto di ristrutturazione della scuola è stato discusso a lungo.\nDiversi cittadini esprimono perplessità per l'elevato costo dell'isolamento.\nLa proposta è accettata con 31 voti contro 14 e 3 astensioni.\nProssima riunione: martedì 9 settembre 2025, presso la città vecchia.",
    ],
}
# name: (dpi, font size, skew degrees, blur px, noise sigma, jpeg quality, contrast)
QUALITY = {
    "sauber_300dpi": (300, 11, 0.0, 0.0, 0, 92, 1.0),
    "klein_7pt_300dpi": (300, 7, 0.0, 0.0, 0, 92, 1.0),
    "scan_200dpi": (200, 11, 0.8, 0.6, 12, 60, 0.85),
    "schlecht_150dpi": (150, 11, 2.0, 0.9, 22, 35, 0.6),
    "schief_200dpi": (200, 10, 5.0, 0.6, 12, 60, 0.85),
    "sehr_blass_150dpi": (150, 10, 0.5, 0.9, 14, 50, 0.3),
}
FONTS = ["figo", "helv", "tiro", "cour"]


def make_page(text: str, font: str, quality: str, seed: int) -> Image.Image:
    dpi, size, skew, blur, noise, jpeg, contrast = QUALITY[quality]
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    tw, y = pymupdf.TextWriter(page.rect), 90.0
    f = pymupdf.Font(font)
    for i, line in enumerate(text.split("\n")):
        fs = size * 1.6 if i == 0 else size
        fs = min(fs, 475 / f.text_length(line, 1))
        tw.append((60, y), line, font=f, fontsize=fs)
        y += size * 2.0 + (size if i == 0 else 0)
    tw.write_text(page)
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    im = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    if skew:
        im = im.rotate(skew, Image.Resampling.BICUBIC, fillcolor=255)
    if blur:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    if contrast < 1:
        im = im.point(lambda v: int(245 - (255 - v) * contrast) if v < 255 else 245)
    if noise:
        rnd = random.Random(seed)
        raw = bytearray(im.tobytes())
        table = [int(rnd.gauss(0, noise)) for _ in range(65521)]
        for i in range(len(raw)):
            v = raw[i] + table[(i * 7919) % 65521]
            raw[i] = 0 if v < 0 else 255 if v > 255 else v
        im = Image.frombytes("L", im.size, bytes(raw))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=jpeg)
    return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")


def distance(a, b) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def peak_rss_mb() -> float:  # used by spikes/ocr_memory.py
    class Pmc(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (n, ctypes.c_size_t) for n in ("Peak", "WS", "a", "b", "c", "d", "e", "f")
        ]

    c = Pmc()
    c.cb = ctypes.sizeof(c)
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.Peak / 2**20


def main() -> int:
    import numpy as np

    out = ROOT / "artifacts" / "ocr"
    out.mkdir(parents=True, exist_ok=True)
    pages, n = [], 0
    for lang, texts in TEXTS.items():
        for text in texts:
            for q in QUALITY:
                font = FONTS[(n + n // 4) % 4]  # decouple font from quality class
                pages.append((lang, q, font, text, make_page(text, font, q, n)))
                n += 1
    configs = {"v6_small": {}}
    report = {"pages": len(pages), "synthetic": True, "engines": {}}
    for name, kw in configs.items():
        ocr = RapidOcrProvider(**kw)
        ocr.recognize(np.asarray(pages[0][4])[:, :, ::-1])  # warm-up, not measured
        rows = []
        for lang, q, font, text, im in pages:
            t = time.perf_counter()
            tokens = ocr.recognize(np.asarray(im)[:, :, ::-1])
            dt = time.perf_counter() - t
            ref, hyp = " ".join(text.split()), " ".join(tokens.text.split())
            nums = [w for w in ref.split() if any(c.isdigit() for c in w)]
            hyp_words = hyp.split()
            missed = [w for w in nums if w not in hyp_words]
            spans = difflib.SequenceMatcher(None, ref.split(), hyp_words, autojunk=False)
            right = {
                b + k for _, b, size in spans.get_matching_blocks() for k in range(size)
            }  # fmt: skip
            rows.append(
                {
                    "scored": [
                        (w["t"], w["c"], i in right, level(w)) for i, w in enumerate(tokens.words)
                    ],
                    "lang": lang,
                    "quality": q,
                    "font": font,
                    "sec": round(dt, 3),
                    "cer": distance(ref, hyp) / len(ref),
                    "cer_nospace": distance(ref.replace(" ", ""), hyp.replace(" ", ""))
                    / len(ref.replace(" ", "")),
                    "wer": distance(ref.split(), hyp_words) / len(ref.split()),
                    "numbers": len(nums),
                    "numbers_wrong": missed,
                    "hyp": hyp,
                }
            )

        def agg(key, value, rows=rows):
            sel = [r for r in rows if r[key] == value]
            return {
                "cer": round(100 * statistics.mean(r["cer"] for r in sel), 2),
                "cer_nospace": round(100 * statistics.mean(r["cer_nospace"] for r in sel), 2),
                "wer": round(100 * statistics.mean(r["wer"] for r in sel), 2),
                "numbers_wrong": f"{sum(len(r['numbers_wrong']) for r in sel)}/{sum(r['numbers'] for r in sel)}",
                "sec": round(statistics.median(r["sec"] for r in sel), 2),
            }

        summary = {q: agg("quality", q) for q in QUALITY} | {x: agg("lang", x) for x in TEXTS}
        summary |= {f: agg("font", f) for f in FONTS}
        report["engines"][name] = {"model": ocr.model, "summary": summary, "pages": rows}
        print(f"\n== {name} ({ocr.model})")
        for k, v in summary.items():
            print(f"  {k:18} {v}")
        scored = [x for r in rows for x in r["scored"]]
        wrong = [x for x in scored if not x[2]]
        print(f"  Wörter {len(scored)}, falsch {len(wrong)}")
        for limit in (0.5, 0.7, 0.8, 0.9, 0.95, 0.98, 0.99, 0.995):
            low = [x for x in scored if x[1] < limit]
            caught = sum(not x[2] for x in low)
            print(f"  Wert < {limit:5}: {len(low):4} gemeldet, davon falsch {caught}")
        flagged = [x for x in scored if x[3] != "good"]
        print(f"  Regeln der App: {len(flagged)} gemeldet, davon falsch "
              f"{sum(not x[2] for x in flagged)} von {len(wrong)}")  # fmt: skip
        print("  übersehen:", [x[:2] for x in wrong if x[3] == "good"])
        for r in rows:
            if r["numbers_wrong"]:
                print(
                    "   Zahlenfehler:", r["lang"], r["quality"], r["font"], r["numbers_wrong"][:6]
                )
    report["network_attempts"] = NETWORK
    print("Netzwerkversuche:", NETWORK)
    (out / "result.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), "utf-8")
    pages[2][4].save(out / "sample_scan.png")
    pages[3][4].save(out / "sample_schlecht.png")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
