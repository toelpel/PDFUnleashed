# PDF Unleashed

Local, offline PDF editor for Windows. Phase 1: viewing, searching, organising pages, saving, undo.
Requirements: `PRD.md`. Status: `docs/phase-1-report.md`.

```powershell
.\scripts\bootstrap.ps1                 # install locked environment
uv run pdfunleashed [file.pdf]             # start the app
.\scripts\test.ps1                      # lint, tests, native edit gate
.\scripts\build.ps1                     # portable folder and ZIP in dist\
```

Licence: AGPL-3.0-only (`LICENSE`).
