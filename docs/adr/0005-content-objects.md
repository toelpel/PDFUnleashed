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
