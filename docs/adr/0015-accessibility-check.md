# ADR-0015: Checking accessibility

Status: accepted, 2026-12-14

## Context

Public bodies in Switzerland must offer accessible documents (BehiG, eCH-0059, WCAG 2.1 AA). The
relevant standard for PDF is PDF/UA (ISO 14289-1). Users want to know whether a PDF can be read aloud,
and to fix what can be fixed without the program the PDF came from.

## Decision

`infrastructure/pdf/accessibility.py` checks what a machine can check reliably:

| Check | Fix here |
|---|---|
| Structure tree present, `MarkInfo/Marked` | Marking only, if a structure tree exists |
| Title in the document information, `DisplayDocTitle` | Yes, the largest line of page 1 is suggested |
| `Lang` in the catalog | Yes, guessed from common words of the first 5 pages (de/fr/it/en) |
| Pages that are only pictures | Leads to text recognition |
| Text without a character mapping (replacement or private-use characters) | No |
| Figures (through the role map) without `Alt` or `ActualText` | Yes; each figure is shown, found through its marked content |
| Form fields without a description (`TU`) | Leads to the form editor |
| Pages with annotations and `Tabs` other than `/S` | Yes, only in tagged documents |
| Encryption without the permission for assistive technology | Leads to «Mit Passwort schützen» |

The fixes are one undoable change ("Barrierefreiheit verbessern"), saved with the next normal save.

Where a figure is drawn comes from the page's content stream: the operators between `BDC` with its
`MCID` and `EMC`, transformed by the current matrix. Content inside nested form XObjects is not
followed; such a figure is listed without a picture.

## Not done

- **Making tags.** A structure guessed from the look of the page would claim a reading order and
  headings nobody checked; that is worse than none, because the document then passes simple checks.
- **Full PDF/UA validation** (Matterhorn protocol, about 100 failure conditions, many needing human
  judgement). The dialog says which tool does that.
- **Contrast of text and background**, reading order of the tags, table headers: need human judgement
  or a renderer-based analysis that would give false alarms.

## Consequences

The check is fast (no rendering) and has no new dependency. It reports honestly what it cannot fix.
