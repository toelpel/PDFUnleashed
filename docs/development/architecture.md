# How it fits together

```
src/pdfunleashed/
  app.py            start, single instance, install and uninstall commands
  ui/               Qt Widgets; never touches a PDF directly
  infrastructure/
    worker/         process that owns all PDF documents, and the messages to it
    pdf/            PDF operations (PyMuPDF), run inside the worker
    ocr/            text recognition (RapidOCR on ONNX), in a process of its own
    storage/        settings and the working copies of open documents
    setup.py        installing for the current user
    update.py       newer versions from GitHub
packaging/          the two small C# programs: starter and setup
spikes/             measurements and the scripts that make the pictures
```

- **Two processes.** The window sends requests, the worker answers. A crash while reading a broken
  PDF takes the worker down, not the window, and no slow operation freezes it.
- **Helpers start from `app.py`.** The worker and text recognition are started with `spawn`, which
  runs `pdfunleashed.app` again in each of them. Import Qt and the interface there only inside
  functions, or every helper loads them too (`tests/unit/test_startup.py` checks this).
- **Text from a document is plain text.** Qt shows anything that looks like HTML as HTML, and
  loads `<img src="file://server/…">` from another computer, which makes Windows log on there.
  Show titles, bookmarks, comments, links and names with `label()` (plain text), the message bar
  or `plain()` for tooltips, never in a bare `QLabel` or `setToolTip`
  ([security report](../report-2026-12-13-security.md)).
- **Working copy.** Edits go to a copy with numbered revisions; that is what undo steps through and
  what is recovered after a crash. Saving writes a new file, opens it again to check it, and only then
  replaces the original ([ADR-0004](../adr/0004-working-copy.md)).
- **Editing text** rewrites the page's content stream ([ADR-0002](../adr/0002-text-editing.md), [ADR-0006](../adr/0006-paragraph-editing.md)). If the result differs anywhere it should
  not, the edit is refused.
- **Actions** (`ui/actions.py`) define every command once: text, icon, keys. Menus, ribbon and command
  search all use them.

The [requirements](../../PRD.md) and the [design system](../design/DESIGN-SYSTEM.md) are the background; `docs/phase-*-report.md` records
what was measured on the way.
