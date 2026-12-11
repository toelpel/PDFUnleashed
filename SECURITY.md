# Sicherheit / Security

**Bitte melden Sie Sicherheitslücken vertraulich** über
[Security › Report a vulnerability](https://github.com/toelpel/PDFUnleashed/security/advisories/new), nicht als Issue.
Hängen Sie keine vertraulichen Dokumente an.

Please report vulnerabilities privately through the link above. Only the latest release is
supported; installed copies update themselves.

## What to know
- The program opens files from anyone. PDF JavaScript is never run, attached files are never opened.
  The PDF engine runs in a process of its own, which is not a full sandbox.
- Releases are built by [GitHub Actions](.github/workflows/release.yml) from this repository and carry a provenance attestation:
  `gh attestation verify PDF-Unleashed-Setup.exe --repo toelpel/PDFUnleashed`
- They are not signed with a Windows certificate yet: [code signing policy](CODE_SIGNING.md).
- Updates come over HTTPS from GitHub only and are checked against the SHA-256 in the release
  ([ADR-0009](docs/adr/0009-updates.md)). This does not protect against a takeover of the repository itself.
