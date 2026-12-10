# Phase 2 report: everyday editor

2026-12-10 · Verdict: **exit gate passed on Windows 11, with two items open (E06 cutting, A02).**
**Not tested on Windows 10 or a clean PC.**

## Functions
| ID | Function | Status |
|---|---|---|
| E01 | Add text: font, size, colour, alignment, Unicode, embedded fonts | PASS |
| E02 | Replace existing text: live preview, refuses what it cannot do safely, offers a substitute font | PASS |
| E03 | Add, replace, crop and resize pictures | PASS |
| E04 | Select, move, copy, delete objects; multi-selection, arrow keys, snapping | PASS |
| E05 | Lines, arrows, rectangles, ellipses, freehand | PASS |
| E06 | Copy an area as text or picture | PASS |
| E06 | **Cut** an area (real removal) | **OPEN**, needs the redaction gate (A02) |
| A01 | Highlight, underline, strike out, note, stamp | PASS |
| P03 | Grid, merge, split, export pages | PASS |
| P04 | Crop and page size, with preview | PASS |
| P05 | Page numbers, header and footer, watermark | PASS |
| V06 | Print: range, scaling, preview | PASS to a PDF printer; **paper NOT RUN** |
| X01 | Export PNG, JPEG, text | PASS |
| – | Start page, command search, signature as ink, per-user setup without administrator | PASS (setup: automated, in a temporary profile; a real installation NOT RUN) |

## Exit gate
| Check | Result |
|---|---|
| No silent layout damage | PASS: every edit is compared pixel by pixel; native edit gate passes |
| Unsupported edits are refused with a reason | PASS |
| Portable build and its smoke test | PASS on this PC |
| Windows 10 22H2, clean Windows, Acrobat, Narrator, usability test | **NOT RUN** |

## Speed, 1000 pages, 194 MB
The Phase 1 benchmark pages contained no text because of an overflow. Corrected and measured again:

| | Time |
|---|---|
| First page | 0.6 s |
| Add or change text | 0.7 to 1.0 s |
| Live preview | 0.03 s |
| Undo | 0.1 s |
| Page numbers on all 1000 pages | 11 s |
| Save, including the check | 7 to 8 s (Phase 1 reported 2 to 4 s) |
| Longest UI pause | 32 ms |

Fast PC (i9-13900K), not the PRD reference system.

## Known limits
- Cropping hides content, it does not remove it. The dialog says so.
- Text in form XObjects, right-to-left and Type 3 fonts cannot be changed.
- Changing text works on one line at a time; paragraphs come in Phase 4.
- Printing sends pages as pictures.

## Reproduce
```powershell
scripts\test.ps1
scripts\build.ps1
uv run python spikes\viewer_benchmark.py
uv run python spikes\edit_benchmark.py artifacts\bench_1000.pdf
```
