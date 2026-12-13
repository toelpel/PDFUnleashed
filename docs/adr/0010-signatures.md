# ADR-0010: Checking digital signatures offline

Status: **accepted** (feature asked for by the owner) · 2026-12-13

## Context
Many PDFs from authorities, banks and employers are digitally signed. Until now the program only
warned that editing would break a signature. To see who signed and whether the document is still
as signed, people had to open it in Acrobat Reader as well.

## Decision
- The worker checks each signature when a signed document is opened and on request
  (Schützen › Signaturen):
  - whether the signed bytes are unchanged: the digest in the signature against the byte range;
  - whether the signature belongs to the certificate it carries;
  - whether the certificate was valid at the time of signing;
  - whether the file was changed after signing, and if so, whether only additions were made.
    Additions are more signatures, filled-in fields, comments and validation data (DSS); they are
    found by comparing the objects of the signed revision with the file as it is now.
- **New dependency `cryptography`** (Apache-2.0 or BSD-3-Clause, with cffi and pycparser, about
  4 MB): RSA, RSA-PSS, ECDSA and Ed25519 verification. The CMS structure is read by about 100 lines
  of our own, because `cryptography` has no public API for verifying CMS.
- **Not checked:** whether the certificate's issuer is trusted, and whether the certificate was
  revoked. Both need lists or OCSP answers from the internet, and the program stays offline
  (ADR-0009 names the only network access). The details window says so in plain words and names
  the Federal validator for a binding check of qualified signatures.

## Measured
Five generated fixtures (intact RSA, intact ECDSA, a byte changed in place, a page changed in a
later revision, a second signature in a later revision), and a comment added after signing. On all
five files the results match pyHanko 0.38.2 (intact, whole file, change level), run once by hand
outside the program.

## Why not
- **pyHanko:** the most complete validator in Python, but 21 packages, including aiohttp and
  lxml, for a feature that must not use the network.
- **MuPDF's own check** (`pdf_check_digest`): this build of PyMuPDF has no crypto backend.
  `pdf_validate_signature` crashed the process (segmentation fault) on a countersigned file,
  and `pdf_signature_incremental_change_since_signing` calls every later revision a change,
  also a second signature.
- **Windows CryptoAPI for trust:** would answer «trusted» from the local store, but builds chains
  with network retrieval unless told otherwise; worth a later, separate decision.
