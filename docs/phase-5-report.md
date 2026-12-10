# Phase 5 report: advanced functions

2026-12-10 · Verdict: **functions complete, tests passed on Windows 11. Windows 10 and a clean PC NOT RUN.**

## Functions
| ID | Function | Status |
|---|---|---|
| A02 | Redact: mark areas, text or search hits; write a new file that no longer contains them | PASS, see limits |
| A03 | Fill in and flatten forms | PASS, see limits |
| S03 | Set, change and remove passwords; edit properties | PASS |
| E06 | Cut out an area of a page | PASS |
| X02 | Smaller files: lossless, 200 dpi or 120 dpi, with sizes and preview | PASS |
| X03 | Compare two documents, text and appearance, side by side | PASS |
| X04 | Many files at once: shrink, recognise, rotate, split, export; dry run and report | PASS |
| E10 | Take a table out of a page: correct the grid, copy or save as CSV | PASS |
| E10 | Add or remove rows and columns in the PDF itself | NOT BUILT: would mean moving content that the file does not describe as a table |
| O05 | Set a document anew in one column, also with larger letters | PASS, approximation |

All outputs are new files; none of these functions overwrites the original.

## Exit gate
| Check | Result |
|---|---|
| Redacted text, pictures and hidden data are gone from the written file, checked after reopening | PASS |
| Redacted places are black in a second renderer (Windows.Data.Pdf) | PASS |
| Redacted text is gone for a second, independent text extractor | NOT RUN |
| Redaction that cannot be done reliably is refused | PASS |
| Form values can be read and seen after reopening | PASS |
| Lossless shrinking looks the same | PASS; pages compared, at most about 60 per file |
| Rebuild: every letter arrives, else the dialog says how many are missing | PASS |
| Protected files are not circumvented | PASS |

Details on redaction: `adr/0007-redaction.md`. It must not be advertised as guaranteed safe.

## Serious errors found and fixed
- MuPDF drew some form entries (for example "Ł") invisibly. They are now visible, or refused.
- Saving while typing lost the last input.
- A disabled main button looked enabled.
- Recognised text in short columns was read across the columns.

## Known limits
- **Forms:** scripts do not run, so calculated fields stay as they are. Password fields are locked.
  A list with several choices accepts one.
- **Signed files** cannot be shrunk or changed.
- **Cut:** the app's own objects on the page become ordinary content.
- **Shrink:** pictures only slightly above the target resolution stay as they are.
- **Rebuild:** other fonts, one column, links only to web and e-mail. Ornaments and list bullets that are drawn rather than
  written are left out. Reading order and paragraphs are guesses. Scans need text recognition first.
  The new file has no password, and form fields become text.
- **Tables:** only what is written; merged cells are not detected.
- **OCR** misses a single short line on an otherwise empty page.

## Not run
Windows 10; a clean PC; a real installation of the setup; printing on paper; Narrator; usability test by both users.
