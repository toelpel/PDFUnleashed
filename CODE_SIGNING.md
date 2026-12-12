# Code signing policy

**Status: not signed.** Releases carry no Authenticode signature yet, so Windows SmartScreen may warn.
An application to the SignPath Foundation was declined in December 2026 because the project is still
new; it may be made again once the project is better known.

Until then, every release can be checked another way:
- Each file comes with a `.sha256` file holding its SHA-256 hash.
- GitHub attests that each file was built by the [release workflow](.github/workflows/release.yml) from
  this repository: `gh attestation verify PDF-Unleashed-Setup.exe --repo toelpel/PDFUnleashed`

## What will be signed
Only programs built from this repository by [GitHub Actions](.github/workflows/release.yml): `PDF-Unleashed-Setup.exe` and
`PDF Unleashed.exe`. Libraries and the Python runtime come unchanged from their own projects and are
not signed by us.

## Who is responsible
| Role | Members |
|---|---|
| Authors, reviewers | [toelpel](https://github.com/toelpel) |
| Approvers: each release is started by hand | [toelpel](https://github.com/toelpel) |

Contributions by others are reviewed before they are merged. All members use multi-factor
authentication.

## Privacy
This program will not transfer any information to other networked systems unless specifically
requested by the user or the person installing or operating it, with one exception: it asks GitHub once
a day for a newer version, which can be switched off. See the [privacy policy](PRIVACY.md).

## Something wrong?
Please [report it in private](https://github.com/toelpel/PDFUnleashed/security/advisories/new).
