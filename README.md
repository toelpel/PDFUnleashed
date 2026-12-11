# PDF Unleashed

Local, offline PDF editor for Windows: view, edit, comment, organise, recognise, redact,
compare and print PDFs.
No account, no cloud, no telemetry. Requirements: `PRD.md`. Status: `docs/report-2026-12-11.md`.

## Use
Run `PDF-Unleashed-Setup.exe`: start menu, optional desktop icon, no administrator. It then opens
the Windows settings where PDF Unleashed can be chosen as the program for PDFs. Without installing:
unzip `PDFUnleashed-win-x64.zip` and start **PDF Unleashed.exe**.

## Develop
```powershell
.\scripts\bootstrap.ps1                  # install locked environment
uv run pdfunleashed [file.pdf]           # start the app
.\scripts\test.ps1                       # lint, tests, native edit gate
.\scripts\build.ps1                      # setup program, portable folder and ZIP in dist\
```

Licence: AGPL-3.0-only (`LICENSE`).
