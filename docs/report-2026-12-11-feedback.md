# 11 December 2026: answers to the first user feedback

| Feedback | Change | Status |
|---|---|---|
| Reordering pages was hard to find | Pages are dragged visibly on the page list and in the overview; buttons and Ctrl+Shift+Up/Down | PASS |
| Wrong mouse pointer over floating panels | Panels use the arrow | PASS |
| Only single lines could be edited | One click opens the paragraph; "Frei umschreiben" or a frame over several paragraphs rewrites a section | PASS |
| No side panel on the "Seiten" tab | It stays visible there | PASS |
| Every file started another program | One window, one tab for each file | PASS |
| Text in photos was not recognised on pages with real text | Pictures of a page are read on their own | PASS |
| "Bereich" was unclear | "Bereich erkennen" reads only what is framed or the picture clicked | PASS |
| Pages turned only by 90 degrees | "Frei drehen" by any angle, with automatic straightening | PASS |
| Tooltips said little | Each command on the ribbon explains what it does | PASS |

## How a section is rewritten
The real lines are taken out of the page (nothing is covered up), from its content stream or, where
that cannot be read with certainty, by MuPDF itself. The page is checked:
all other glyphs and pixels must stay the same. The new text is an object of our own in a similar
bundled font. This needs a click on "Frei umschreiben", or a frame drawn around the text, and the
editor says so. It is one step to undo.

## Known limits
- A rewritten section has one style; bold words, links and underlines do not move with the text.
- Side-by-side columns and tables have to be rewritten one column at a time.
- Scans are still edited line by line.
- Text inside form XObjects or Type 3 fonts can be rewritten, but not moved in its own font.
- Pages with form fields cannot be turned freely.

NOT RUN: Windows 10, a clean PC, dragging with a physical mouse.
