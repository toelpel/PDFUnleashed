# Phase 0 report

2026-12-10 · Verdict: **all technical gates passed except packaging, which failed.** Phase 1 has not been started.

## Decisions of the owner, 2026-12-10
1. AGPL-3.0 accepted.
2. Portable folder with signed Python instead of PyInstaller accepted. Since built and passed on this
   PC ([ADR-0003](adr/0003-packaging.md)).
3. Phase 1 approved ([Phase 1 report](phase-1-report.md)).

The rest of this report describes the state at the end of Phase 0.

## Results
| Area | Status | Evidence |
|---|---|---|
| Reproducible setup | PASS | Bootstrap and gates run from a clean copy in a path with spaces and umlauts |
| Lint, format, 151 tests | PASS | `scripts/test.ps1` |
| Native text editing | PASS | 27 of 28 everyday edits safe (gate: 80 %), 13 of 13 dangerous edits refused, no damage |
| Searchable OCR layer | PASS | Page image unchanged, text found by two PDF engines at all four rotations |
| OCR quality, synthetic pages | PASS as baseline | 32 generated pages, DE/EN/FR/IT |
| OCR quality, 30 hand-transcribed real pages | **NOT RUN** | Needs real scans |
| Viewer and worker process | PASS | Smoke test 11 of 11 checks, recovers from worker crashes |
| Scaling 100/150/200 %, light and dark | PASS (viewed) | [Mockup comparison](design/COMPARISON.md) |
| PyInstaller build | Builds, 323 MB | |
| Packaged app and portable ZIP | **FAIL** | Defender blocks the executable |
| Windows 10 22H2, clean Windows | **NOT RUN** | No such machine or sandbox here |
| Adobe Acrobat, Narrator, mixed-scaling monitors, usability test | **NOT RUN** | |
| Licence inventory | PASS | [Inventory](licenses/README.md); full texts and source bundle still to collect |

Test machine: Windows 11 Pro 10.0.26300, i9-13900K, 64 GB, 150 % scaling. It is **much faster than the
PRD reference system**, so the timings below do not show that PRD targets are met there.

## Packaging failure
Microsoft Defender identified the new `PDFUnleashed.exe` as `Trojan:Win32/Bearfoos.A!ml` and blocked it.
A false positive is likely (unsigned new PyInstaller program, machine-learning verdict) but not proven.
Before the cause was known, the program was launched a few times. No exclusion was added and no
bypass attempted. The blocked executable no longer exists; it was presumably quarantined.

## Text editing
Method: change only the original text operand in the page, verify the result, otherwise refuse
([ADR-0002](adr/0002-text-editing.md)). Median about 147 ms per edit.

- The redact-and-reinsert approach from the PRD reached only 5 of 28 (minimal prototype).
- The case list was fixed before the first run. The verifier was corrected afterwards, which moved the result from 25 to 27.
- A hole was found and closed: flattened bold text was once accepted as safe. Style is now checked per glyph.
- Files from real programs, one each: Word 10 of 12 edits safe, Edge 5 of 10. The rest were refused with a reason; no damage. **Edge output is clearly below the gate figure**; expect similar refusals with web-generated PDFs.
- Known refusal among the gate cases: text inside form XObjects.

## OCR
PP-OCRv6 small on CPU. Models ship in the package with pinned hashes; no network attempts observed.

| Synthetic page type | Character errors | Seconds per page (median) |
|---|---|---|
| Clean, 300 dpi | 0.13 % | 2.6 |
| 7 pt text, 300 dpi | 0.00 % | 2.6 |
| Scan, 200 dpi | 0.12 % | 1.8 |
| Poor, 150 dpi | 0.64 % | 1.6 |

- 5 of 360 numbers were wrong, mostly a lost space (`InvoiceNo.2025-0417`). The benchmark does not fully separate lost spaces from wrong digits.
- The alternative Latin v5 recogniser is equivalent (also 5 of 360).
- Peak memory 1.3 GB; 536 MB with images limited to 2000 px, at similar accuracy (9 of 360 numbers wrong).

## Viewer
| | 50 pages, 10 MB | 1000 pages, 194 MB |
|---|---|---|
| First page | 0.06 s | 0.09 s |
| UI blocked, p95 / max | 2.0 / 9.3 ms | 2.6 / 10.4 ms |

Sending a 13 MB image from the worker takes about 12 ms.

## Reproduce
```powershell
scripts\bootstrap.ps1
scripts\test.ps1                                                  # lint, tests, edit gate
uv run --locked --all-extras python spikes\ocr_benchmark.py
uv run --locked --all-extras python spikes\viewer_benchmark.py
uv run --locked --all-extras python -m pdfunleashed.app --smoke-test artifacts\smoke_dev
```
For Windows 10 and clean machines, run the bootstrap, test and smoke commands there.
`scripts\build.ps1` (expected to stop at the Defender block) and `scripts\update-deps.ps1` have **not been run**.
