# 13 December 2026: security audit

Verdict: **PASS on Windows 11**: lint, format, 1356 tests, native edit gate. Everything was checked on Windows 11 on one development machine. Windows
10, a clean PC and a release build with these changes NOT RUN.

## What was looked at
The attacker is someone who sends a PDF. The question is what that PDF can make the program do
beyond showing itself. Also checked: the path from GitHub to an installed copy (update, build, CI),
and what stays on disk.

| Area | Result |
|---|---|
| Links in documents | Only `http`, `https` and `mailto` open, each after a question. Launch, GoToR, JavaScript and `file:` are never followed (`engine.links`, `MainWindow._follow`, `test_links`) |
| JavaScript, form actions, embedded files | Never run. Attachments are only written to disk, through a save dialog; the name is cut to its last part |
| Worker protocol | JSON plus binary, no pickle. A crash while reading a PDF ends the worker, not the window |
| Single instance | Named pipe with the default security of Windows: only the same user (and administrators) may write; all that can be asked for is to open files |
| Updates | Only `https` to `github.com` and `*.githubusercontent.com`, at every redirect. Size and SHA-256 from `update.json` are checked, the ZIP is checked for paths outside its folder (zip slip) and size, and no version older than the running one is ever installed |
| Build | Python archive pinned by SHA-256, Authenticode of `python.exe` checked, wheels with `--require-hashes`. The `._pth` file keeps the working folder out of `sys.path`: tried with a `probe_mod.py` in the working folder, `-m probe_mod` is not found |
| CI | Actions pinned to commits, `contents: read` except the release job, `persist-credentials: false`, the inputs reach scripts through `env`, not `${{ }}` in the script |
| Exports | Word and Excel escape all text; Excel writes only text cells, never formulas. Links in exported HTML only `http`, `https`, `mailto` |
| Passwords | Kept in memory only. Working copies of encrypted PDFs stay encrypted (`PDF_ENCRYPT_KEEP` on every save) |

## What was found
| # | Finding | Severity | Done |
|---|---|---|---|
| 1 | Qt shows any text that looks like HTML as HTML, in labels, tooltips and message boxes. A bookmark, comment, form field, link or QR code reading `x <img src="file://server/share/a.png">` made Qt open that file, and Windows logs on to `server` with the user's NTLM hash. The same works for spoofed link text in tooltips. Shown: a label loaded such a picture through `file://localhost/C$/…` | High | Fixed |
| 2 | A file saved out of a PDF from the internet lost the internet mark (Zone.Identifier). A program inside a downloaded PDF then ran without the warning Windows gives for downloads | Medium | Fixed |
| 3 | «Link öffnen?» showed the address only. `https://www.bank.ch@evil.example/` reads like the bank but leads to `evil.example`; a Cyrillic «а» passes for a Latin one | Medium | Fixed |
| 4 | Attachment names could hide their real ending with marks that turn the text («rechnung», U+202E, «fdp.exe» shows as «rechnungexe.pdf»). PyMuPDF 1.28 happens to garble these marks, so it did not work; that is not to be relied upon | Low | Fixed |
| 5 | Updates install themselves and are checked against a hash that comes from the same GitHub release. Whoever can publish a release (a stolen GitHub login or token) reaches every installed copy | Medium | Left: needs a signing key kept outside GitHub; see below |
| 6 | The single-instance pipe is not reserved before another user on the same computer could create it (Terminal Server). That user would learn which files are opened | Low | Left |

### How 1 works now
- `label()` (`ui/components.py`) and the message bar show plain text. Of 75 labels, only one wants
  HTML (the summary in text recognition, numbers only); it says so.
- Tooltips with text from a document go through `plain()`: bookmarks, comments, attachments, form
  fields, link addresses, hits of the folder search.
- Question boxes (`dialogs._choose`) are plain text.
- First tried: a resource provider for all rich text (`QTextDocument.setDefaultResourceProvider`).
  It does not help: Qt 6 opens local and `file:` paths itself before it asks the provider. A test
  (`test_qt_would_fetch_pictures_named_in_text`) records that a plain `QLabel` would still load it.

### What 5 would need
A key pair: the private key on a token or offline, never in GitHub. The release workflow would need
`update.json` signed by hand, and the program would check that signature (Windows CNG can check
ECDSA without a new dependency). Until then: two-factor login for the account, the `v*` tags
protected by a ruleset, and the release job behind an environment with a required reviewer. These
settings are made on GitHub, not in the code.

## Tests
`tests/ui/test_untrusted_text.py`: labels, the message bar and tooltips load no picture named in the
text and show it unchanged; the link question names the real server, in ASCII; a saved attachment
keeps the Zone.Identifier of its PDF and gets none from a local one; marks that turn the text are
removed. `test_links` now passes the address as `QUrl`.

## Gates
`scripts/test.ps1`: Ruff PASS, format PASS, 1356 passed, native edit gate PASS. NOT RUN: Windows 10, a clean PC, the portable build with these
changes. No attack was tried against a real SMB server; the UNC path was the computer's own
administrative share.
