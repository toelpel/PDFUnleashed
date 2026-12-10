# Phase 1 report: viewer, page organiser, saving, undo

2026-12-10 · Verdict: **exit gate passed on Windows 11. Not tested on Windows 10 or a clean PC.**

## Functions
| ID | Function | Status |
|---|---|---|
| V01 | Open, tabs, recent files, drag and drop, passwords | PASS |
| V02 | Zoom, fit, continuous and single page, full screen, links (web links ask first) | PASS |
| V03 | Select, copy, search (ignores case, finds across line breaks) | PASS |
| V04 | Thumbnails, bookmarks | PASS |
| V05 | Save, save as, unsaved marker, question on closing | PASS |
| P01 | Rotate, delete, move, duplicate | PASS |
| P02 | Insert blank pages, PDF pages, images; copy between tabs | PASS |
| S01 | Undo, redo, crash recovery | PASS |
| S02 | No network, scripts or automatic external actions | PASS, see limits |

## Exit gate
| Check | Result |
|---|---|
| 30 fixtures | PASS: 43 go through six changes, full undo, redo, save and reopening |
| Crash recovery of app and worker | PASS |
| Original unharmed when saving fails (locked, read-only, invalid, write error, changed elsewhere) | PASS |
| Saved files open in a second PDF engine (PDFium) | PASS |
| Portable build | PASS on this PC ([ADR-0003](adr/0003-packaging.md)) |
| Windows 10 22H2, clean Windows, Acrobat, Narrator, usability test | **NOT RUN** |
| Real drag and drop by hand | **NOT RUN**, only simulated events |

269 automated tests pass. They found real faults that are now fixed, for example pages losing their
size or rotation when moved within certain PDFs, and copied form fields sharing one name.

## Speed, 1000 pages, 194 MB
First page 0.3 s; page operations under 1 s; saving including the check 2 to 4 s; longest UI pause
about 30 ms. Measured on a fast PC (i9-13900K), not on the PRD reference system.

## Refused on purpose
Changes to PDFs with XFA forms, with restrictions set by their owner, with pages that share one page
object, or with page labels that cannot be read reliably. Signed PDFs ask first, because a change
invalidates the signature.

## Known limits
- Deleting pages is not redaction. Text elsewhere, such as bookmarks, can still mention them.
- Bookmarks of deleted pages stay visible but lead nowhere. Imported pages bring no bookmarks.
- Saving reports no progress, and a running change cannot be cancelled.
- S02: the network check works inside Python; a blocked-network test of the whole process is NOT RUN.
- The interface is German only; English is still to come.

## Reproduce
```powershell
scripts\test.ps1      # lint, tests, edit gate
scripts\build.ps1     # portable folder, smoke test, ZIP
```
