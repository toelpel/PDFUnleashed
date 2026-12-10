# ADR-0003: Packaging

Status: **accepted by the owner** · 2026-12-10 · replaces PyInstaller (PRD 2, 11)

## Decision
Ship a portable folder: python.org's embeddable Python, whose `python.exe` is signed by the Python
Software Foundation, plus our locked packages. `scripts/build.ps1` builds it. PyInstaller is removed.

## Why
Microsoft Defender blocked the fresh PyInstaller `PDFStudio.exe` as `Trojan:Win32/Bearfoos.A!ml`.
A false positive is likely but not proven. No exclusion was added and nothing was altered to
get past it. The executable no longer exists; it was presumably quarantined.

## Measured with the new build
| Check | Result |
|---|---|
| Smoke test from a path with spaces and umlauts, without the developer's `PATH` | PASS |
| Defender: real-time protection during the run, and a targeted scan | no threat found |
| Executables and DLLs loaded from outside the folder and Windows itself | none |
| Size | 355 MB folder, 147 MB ZIP |

## Consequences
- Start with `PDF Studio.cmd`; a console window may flash briefly. Task Manager shows Python.
- Python is **3.13.17** here and 3.13.18 in development. python.org publishes no Windows binaries
  for 3.13.18, so the 3.13 package gets **no further security fixes**. Moving to 3.14, which still
  gets binaries, should happen before the first release.
- The archive's SHA256 is pinned and the signature is checked on every build.
- Still NOT RUN: a clean Windows 11 and Windows 10 22H2.
