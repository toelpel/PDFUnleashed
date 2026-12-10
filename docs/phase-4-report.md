# Phase 4 report: Smart Edit

2026-12-10 · Verdict: **passed on Windows 11. Windows 10 and a clean PC NOT RUN.**

## Functions
| ID | Function | Status |
|---|---|---|
| E07 | Edit a paragraph: double click or ¶, line breaks, styles inside, live result on the page | PASS |
| E07 | Warn when text does not fit; optionally move the text below | PASS; pictures, lines and tables do not move |
| E08 | Replace one hit after the other or all at once, with a preview; each hit can be left out | PASS |

Replacing works in ordinary text, across line ends, in the app's own text boxes and in recognised scans.
All replacements are one Undo step.

## Exit gate
| Check | Result |
|---|---|
| Reflow: left, centred, right, justified; only changed lines are redrawn | PASS |
| Collisions: tables, pictures, neighbouring text | PASS: refused, with a reason |
| Font fallback, only with consent | PASS |
| Undo, redo, save, reopen | PASS |
| Nothing else on the page changes, on every test file | PASS |
| Real files from Word and Edge | PASS: 17 of 26 blocks take more text; 9 are refused (7 without room, next to lines, 2 with a missing letter) |

## Speed
Typing in a paragraph: 40 to 70 ms until the page shows the result. Replacing all: 4 hits 0.3 s;
153 hits on one page 4 to 6 s, with progress. Fast PC (i9-13900K), not the PRD reference system.

## Serious errors found and fixed
- **Invisible letters.** Files list letters they do not contain. Typing one of them drew nothing. The app now
  recognises such letters and checks that each new one is visible. The check also covers phase 2.
- Text lying on top of other text was read as one mixed-up paragraph. It is now refused.
- Text added at the end of a paragraph always started a new line.
- Replacing a frequent letter took minutes.

## Known limits
- Text under a link, a comment or an underline cannot be changed as a paragraph.
- A paragraph does not continue in the next column or on the next page.
- Right-to-left text, Type 3 fonts and text inside form objects are refused.
- Underlining, bold or a new colour cannot be given to existing text.
