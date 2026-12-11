# Code signing policy

**Status: being applied for, not active yet.** Releases up to now are not signed. Once the project is accepted:
free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).

## What is signed
Only programs built from this repository by [GitHub Actions](.github/workflows/release.yml): `PDF-Unleashed-Setup.exe` and
`PDF Unleashed.exe`. Libraries and the Python runtime come unchanged from their own projects and are
not signed by us.

## Who is responsible
| Role | Members |
|---|---|
| Authors, reviewers | [toelpel](https://github.com/toelpel) |
| Approvers: each signing is released by hand | [toelpel](https://github.com/toelpel) |

Contributions by others are reviewed before they are merged. All members use multi-factor
authentication.

## Privacy
This program will not transfer any information to other networked systems unless specifically
requested by the user or the person installing or operating it, with one exception: it asks GitHub once
a day for a newer version, which can be switched off. See the [privacy policy](PRIVACY.md).

## Something wrong?
Please [report it in private](https://github.com/toelpel/PDFUnleashed/security/advisories/new), or to support@signpath.io if a signed file seems to be malicious.
