# Phase 3 report: text recognition

2026-12-10 · Verdict: **passed on Windows 11 with synthetic pages. Real scans, Windows 10 and a
clean PC NOT RUN.**

## Functions
| ID | Function | Status |
|---|---|---|
| O01 | Offline recognition, searchable PDF, the picture stays untouched | PASS |
| O02 | Review: original beside result, uncertain words one by one, nothing changes before confirming | PASS |
| O03 | Copy the text of an area, also from pictures | PASS |
| O04 | Change a line of a scan: old letters removed from the picture, paper rebuilt, new real text | PASS on calm paper; anything else is refused with a reason |

Recognition runs in a process of its own; it can be cancelled and the document stays usable.

## Accuracy
48 generated pages in German, English, French and Italian, 3026 words:

| Quality | Wrong characters | Seconds per page |
|---|---|---|
| Clean, 300 dpi | 0.03 % | 2.4 |
| 7 pt print, 300 dpi | 0.06 % | 2.3 |
| Scan, 200 dpi | 0.15 % | 1.75 |
| Skewed 5° | 0.21 % | 1.7 |
| Poor, 150 dpi | 0.50 % | 1.5 |
| Very faint, 150 dpi | 2.59 % | 1.5 |

Fast PC (i9-13900K), not the PRD reference system.

**Uncertain words.** The scores are not probabilities, so the app never shows them as percentages.
About 200 of 3026 words are flagged; they contain about 70 of the 89 wrong ones. Roughly
20 errors therefore stay unflagged, mostly lost spaces.

## Changing scans
0.15 to 0.45 s per line. The font is chosen by comparing the letters with the bundled fonts; other
typefaces are only approximated. Tested on JPEG, grey and black-and-white pictures: outside the line no
pixel changes by more than the JPEG rounding, other pages sharing the picture keep theirs, Undo
restores it exactly. A line through the text or a busy background is refused.

## Exit gate
| Check | Result |
|---|---|
| Error rates measured | PASS, **on generated pages only**; hand-transcribed real scans NOT RUN |
| Works offline | PASS: no connection attempt during the benchmark |
| Original picture unchanged by recognition | PASS |
| UI stays responsive | PASS: longest pause 19 ms |

## Known limits
- A word the recogniser missed completely cannot be added in the review.
- Handwriting is not supported. Changing very faint scans is mostly refused.
- No choice of language or quality, on purpose: one model covers all, and no preprocessing
  (blur, contrast, enlarging) improved the result reliably.

## Reproduce
```powershell
scripts\test.ps1
uv run --all-extras python spikes\ocr_benchmark.py
```
