# Contributing

Bug reports and ideas are welcome as [issues](https://github.com/toelpel/PDFUnleashed/issues/new/choose), in German or
English. Please never upload private PDFs: everything there is public.

## Set up
You need Windows 11 and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```powershell
.\scripts\bootstrap.ps1            # locked environment in .venv
uv run pdfunleashed [file.pdf]     # start the app
.\scripts\test.ps1                 # lint, tests, native edit gate (about 10 minutes)
.\scripts\build.ps1                # setup program and ZIP in dist\
```

## Before you write code
- [docs/development/architecture.md](docs/development/architecture.md) explains how it fits together; decisions are in [docs/adr](docs/adr).
- The document comes first: never overwrite an original before the new file is validated, never
  cover up text and call it removed, refuse what cannot be done safely.
- Local only: no telemetry, no accounts, no network beyond the [update check](docs/adr/0009-updates.md).
- Text for users is German (Swiss spelling, no «ß») and passes through `tr()`.
- Tests open the saved PDF again and look at what is in it. Test files are generated, never real documents.

By contributing you agree that your work is published under the [AGPL-3.0](LICENSE).
