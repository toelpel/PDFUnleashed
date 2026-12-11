# ADR-0008: Executable and setup program

Status: **accepted** (requested by the owner) · 2026-12-11 · extends ADR-0003

## Decision
- `PDF Unleashed.exe` in the portable folder replaces the `.cmd`. It only starts `runtime\pythonw.exe`.
- `PDF-Unleashed-Setup.exe` carries the ZIP, unpacks it to a temporary folder and calls
  `pdfunleashed.app --install`, which is the self-installation that existed already. For the
  current user, without administrator rights; removed in the Windows settings under "Apps".
- Both are C#, about 250 lines in `packaging/`, compiled by the `csc.exe` that is part of Windows.
- Default program: we register as a candidate and open the right settings page. Windows protects
  the choice itself; programs that force it work around that protection, so we do not.

## Why not
- **PyInstaller:** Defender blocked it (ADR-0003). **Inno Setup, WiX:** another tool to install and
  keep up to date, for something 250 lines do.

## Consequences
- Both executables are unsigned: SmartScreen may warn after a download. Signing costs money.
- Shortcuts and file associations start `pythonw.exe` directly, so they work even if a virus
  scanner removes our executables.
