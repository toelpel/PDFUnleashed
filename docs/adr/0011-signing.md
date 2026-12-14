# ADR-0011: Signing PDFs with a certificate

Status: **accepted** (feature asked for by the owner) · 2026-12-14

## Context
People sign contracts, offers and confirmations. Until now the program could put a picture of a
handwritten signature on the page, and check digital signatures (ADR-0010), but not sign digitally.
Qualified electronic signatures (ZertES) are only offered as paid cloud services with an account and
identification, which the program rules out (local, no accounts, no paid services).

## Decision
- **Schützen › Signatur › Digital unterschreiben …** signs the saved file and writes a new one; the
  document that is open stays as it is. Unsaved changes are saved first, after asking.
- **Certificate:** one per Windows user. Either made by the program from a name (RSA 3072, self-signed,
  five years, key usage digital signature and non-repudiation), or taken from a PKCS#12 file (.pfx,
  .p12; RSA or elliptic-curve keys). The certificate is kept as PEM beside the settings, the private
  key encrypted by Windows for the user account (DPAPI, `CryptProtectData`). No password to remember;
  another account or another computer cannot use the key.
- **Signature:** PAdES baseline B-B (ETSI EN 319 142-1): `ETSI.CAdES.detached`, SHA-256, CMS with the
  content type, the message digest and signing-certificate-v2 as signed attributes; the time is in the
  signature dictionary (`/M`). The CMS is built by about 60 lines of our own DER writing, signed by
  `cryptography`, which has no public API for CMS with these attributes.
- **Writing:** MuPDF adds the signature field, its widget and appearance as an incremental update with
  placeholders for the byte range and the signature; the program fills them in. The bytes before the
  update stay exactly as they were, so earlier signatures stay valid. A file that cannot be updated
  incrementally is rewritten first, unless it is already signed (then: refused).
- **Checks before the file is put in place:** the earlier bytes unchanged, then the checker of ADR-0010
  on the written file: the new signature intact and covering the whole file, the earlier signatures
  still intact.
- **Refused:** documents with a password (MuPDF would encrypt the signature placeholder), XFA forms,
  documents certified with "no changes allowed" (DocMDP P=1), and restricted documents without the
  owner password.
- **Visible note:** optional. The person clicks or drags a box on the page; the note shows the name,
  «Digital unterschrieben», the time and the reason, in Helvetica (WinAnsi), upright also on turned
  pages.
- **Honest wording:** the dialog says that this is not a qualified electronic signature and when the
  law asks for one.

## Measured (2026-12-14, Windows 11)
- OpenSSL 3.5.5 `cms -verify` accepts the signature over the byte range.
- The checker of ADR-0010 reads intact, whole file, unchanged; with a second signature on a signed test
  file, both intact and the first one reported as followed by an addition only.
- Visible note on an upright and on a turned page rendered and looked at.

## Not done
- Windows certificate store and smart cards: the key would stay in Windows (CNG) or on the card; worth
  a separate decision. A certificate can be exported as .pfx meanwhile.
- Time stamps (PAdES B-T) and validation data (B-LT): they need a time-stamp server on the internet.
- Signing documents with a password.

## Why not
- **pyHanko:** complete, but 21 packages including aiohttp and lxml (see ADR-0010), and a second PDF
  writer beside MuPDF.
- **MuPDF's own signing** (`pdf_sign_signature`): this PyMuPDF build has no crypto backend.
