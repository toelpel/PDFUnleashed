# ADR-0007: How content is blacked out

Status: **accepted** · 2026-12-10 · Evidence: `tests/integration/test_redaction.py` (39 tests)

## Decision
Marking and removing are two steps. Marking adds standard redaction annotations and can be undone.
Removing always writes **a new file**; the original is never a possible target.

1. **Remove.** MuPDF removes letters, picture pixels and drawings under the marks. The app removes what
   MuPDF leaves: the outline in transparency masks, the text meant for screen readers, hidden layers of
   history, metadata, comments, form data, attachments, scripts, and bookmark titles that name a removed word.
   Named destinations go too: links and bookmarks point at their page directly, because programs
   (web browsers above all) name places after headings, and a heading may name a removed person.
2. **Fill.** A black box is drawn over the now empty place.
3. **Examine the written file.** It is opened again. No letter may lie under a mark, every pixel there
   must be black, and every stream and string is searched for the removed words. Words that are
   still readable elsewhere are reported instead. If anything fails, no file is created; a word found
   hidden is reported with the kind of place (link target, bookmark, form field, font, …).
4. **Keep, word by word.** The message offers to keep that one word. The user decides with the word
   and the place in front of them, at the moment it matters; the word is still removed under the
   marks, and the gate stays strict for every other word. The success message names what was kept.
   There is no switch that turns the gate off, and no list of all marked words up front: which
   word hides somewhere is only known after removing, and a list of every marked word would be
   long reading for a rare decision. Links whose address names a removed word (mailto, web, file)
   are removed rather than asked about.

A page is never turned into a picture.

## What is refused
Documents with hidden layers, password fields, pictures with a fixed mask under a mark, and files whose
result does not pass step 3.

## Known limits
- A straight line or box that only passes under a mark stays, so that tables do not break.
- A word that is drawn as a picture elsewhere in the document is not found by the search.
- Words of fewer than four letters are not searched for in step 3; their letters are still removed.
- The width of a black box shows about how long the removed text was.
- The dialog asks the user to check the result. The app does not promise certainty.

## Alternatives
| Alternative | Why not |
|---|---|
| Draw a black box over the text | The text stays in the file; forbidden by the PRD |
| Turn the page into a picture | Forbidden by the PRD; loses search and accessibility |
| MuPDF redaction without our own checks | Tests found five leaks, for instance in masks and screen reader text |
| Change the open document | One click on «Speichern» would destroy the original |

## Independent check
A redacted Word file was drawn with the PDF engine of Windows 11 (`Windows.Data.Pdf`): all four marked
places were completely black. A second program for extracting text was NOT RUN.
