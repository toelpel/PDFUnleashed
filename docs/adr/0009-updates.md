# ADR-0009: Automatic updates from GitHub releases

Status: **accepted** (requested by the owner) · 2026-12-11 · replaces "manual updates" in PRD §11

## Decision
- An **installed** copy asks for `update.json` of the latest release 10 seconds after the start and
  then once a day. If it is newer, the ZIP of that release is loaded in the background, unpacked to
  `%LOCALAPPDATA%\PDFUnleashed\updates` and installed once the program has been closed, by the same
  code the setup program uses (ADR-0008). A quiet "Update bereit" at the top right offers to do it now.
- A **portable** copy only says that there is a newer version. From **source** nothing happens.
- On by default, because that was asked for; a switch in the file menu turns it off.

## What goes over the network
Two kinds of HTTPS GET to `github.com` and `*.githubusercontent.com`, through WinHTTP: no cookies, no
identifiers, `User-Agent: PDFUnleashed`. GitHub sees the IP address. Nothing about documents, the
user or the installed version is sent. Apart from this, the program goes online only to download an
AI model the user asked for (ADR-0012).

## Safety
- Every redirect is checked against the list of hosts; size and SHA-256 have to match; only the next
  higher version is accepted; paths in the archive are checked.
- The checksum comes from the same release, so it detects damage, not a takeover of the repository.
  A signing key would have to live in the same GitHub account and would add little.
- The running program is never replaced: the installer waits for it to end and gives up, until the
  next time, if a copy is running again. It does not start while Windows shuts down.

## Why not
- **WinSparkle, Squirrel, Velopack:** another binary to trust and pack, for about 200 lines.
- **GitHub API:** limited to 60 requests per hour and address; a file next to the release is not.
- **Python's own HTTPS:** does not know roots Windows has not fetched yet, nor automatic proxies.
- **A service or scheduled task:** something running all the time, for no benefit to the user.

## Consequences
- Each update loads about 150 MB. There are no partial updates.
- Versions from before 0.9.0 have no updater and need the setup program once more.

## Tested on 2026-12-11, Windows 11
- PASS: a copy in a sandbox folder, marked 0.8.9, found release 0.9.0 on GitHub, loaded and checked it, and
  installed it after its window was closed; with restart, the new version came up and tidied up.
- PASS: refusing damaged, incomplete, wrong and unsafe downloads; waiting for a running copy.
- NOT RUN: behind a company proxy; Windows 10; Windows shutting down during the swap.
