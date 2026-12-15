# ADR-0005: How added content stays editable

Status: **accepted** · 2026-12-10 · Evidence: `tests/integration/test_page_edit.py`, `test_page_layout.py`

## Decision
Every added text, picture, shape, page number or watermark is ordinary PDF content in **a content
stream of its own**. A JSON description next to it, in the private page key `/PDFStudioObjects`, lets
the app move, restyle and remove it later, also after saving and reopening. The key keeps the
program's working title so that files stay compatible.

Other viewers see normal page content and ignore the description. If another program rewrites the
stream, its checksum no longer matches and the app treats it as ordinary content: no second copy,
nothing lost.

## Alternatives
| Alternative | Why not |
|---|---|
| FreeText, Square and stamp annotations | Viewers draw them differently, hide them or omit them when printing |
| Flattening straight into the page content | Cannot be moved or corrected after it was added |
| Sidecar file or database | Gets separated from the PDF |

Comments, highlights and stamps *are* native annotations (A01), because other programs should list them.

## Safety
After each edit the page is rendered before and after. A pixel that changed outside the areas the
edit reported cancels the edit, and the document stays as it was.

## Exact places (2026-12-15)
The properties panel sends one `place` edit with the new page-space rectangle of each selected
object; pictures of the page are adopted first, as when they are dragged. A rectangle of the same
size only moves the object, so an object turned at an angle keeps its size instead of growing to
its outline; the panel does not offer width and height for such objects. Aligning and spreading are
computed in the panel from the rectangles as seen and arrive as the same single edit, one undo step.

## More fonts for new text (2026-12-15)
New text could use only the three families MuPDF carries (Nimbus Sans, Roman, Mono). Four more of the
URW base 35 now ship as OpenType files in `resources/fonts`: P052, C059, URW Bookman, URW Gothic,
each in four styles (about 1.6 MB). Their licence is the one of the Nimbus fonts already embedded
(AGPL-3.0 with the URW font exception), so documents that use them carry no new obligation. They are
embedded like the others, once per document, as an Identity-H OpenType font. pymupdf-fonts was not
taken: it has no further serif and is only a test dependency. `fonts.similar()`, which picks a
stand-in for an existing font when text is rewritten, still chooses among the first three only;
using the new families there would change existing results and needs its own evidence.
