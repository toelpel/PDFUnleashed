# ADR-0014: Options of the setup program for unattended installation

Status: **accepted** (asked for by the owner) · 2026-12-14 · extends ADR-0008

## Decision
- `PDF-Unleashed-Setup.exe` reads the usual spellings of setup options (MSI, Inno Setup, NSIS): see
  [installation.md](../installation.md). It translates them into the options of
  `pdfunleashed.app --install`, which does the work as before; `/dryrun` writes that translation to
  the log without installing, which the build and the tests use.
- **Exit codes** as MSI has them (0, 87, 740, 1602, 1603) and 32 for "running"; the winget manifest
  maps them.
- **All users** (`/allusers`): `%ProgramFiles%`, `HKLM`, the common start menu and desktop. It needs an
  administrator; the window asks Windows for it, `/quiet` returns 740. Such a copy does not update
  itself (normal users cannot write there); it says there is a newer version.
- **Record** `install.json` in the program folder: scope and the chosen shortcuts and association.
  An update passes `--same-as` the folder it replaces and keeps all of it. Uninstalling reads it to
  find what to remove, also in a folder of the user's choice.
- **Policy** `policy.json` in the program folder, written by `/noupdates`, `/noai`, `/lang`: what an
  administrator decides for everybody. The program reads it at start. It stays through updates.
- **Models** (`/models`, `/modelsource`) go to `models\` in the program folder and are used by every
  user who has none of their own; they are checked against the manifest as every download is, also
  when copied from a share. They stay through updates (renamed, not copied).
- **Safety:** a chosen folder that holds other files is never replaced (87); the window then puts
  the program into a folder `PDF Unleashed` inside it. Only a folder with our record or our name is
  ever deleted on removal.

## Not run
- `/allusers` was not run: the tests here have no administrator rights. Covered: the places it uses,
  the record, and the refusal without rights.
