# ADR-0004: Working copy, undo and recovery

Status: accepted · 2026-12-10

## Decision
Each open PDF gets a private working copy under `%LOCALAPPDATA%\PDFUnleashed\sessions`. Every change is
appended to it as an incremental PDF update. Undo cuts the file back to its earlier length, redo
appends the kept bytes again. `state.json`, replaced atomically, records which length is valid.

## Why
One mechanism covers undo, redo, a crash of the PDF worker and a crash of the app, for every kind
of change, including the text edits of Phase 2. Undo restores the earlier bytes exactly. Measured on
43 fixtures: every step undone and redone with identical rendering, 0.3 to 3.5 KB per step.

Alternatives: full snapshots (a 200 MB file would cost 200 MB per step); MuPDF's journal (in memory,
lost in a crash); inverse operations (one more error source per feature).

## Consequences
- The original is neither locked nor touched until saving.
- Saving writes a complete new file next to the target, reopens and checks it, then replaces the
  target in one step. Deleted pages are removed for real, not left in the file's history.
- At most 50 steps or 512 MB of history. Undo still works after saving.
- Unencrypted documents lie unencrypted in the user's profile while open. They are deleted on close;
  after a crash they stay until the user decides about recovery.
- Replacing a file resets its special access rights (ACL) to those of the folder.
