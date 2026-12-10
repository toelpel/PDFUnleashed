# ADR-0001: Technology stack

Status: **accepted by the owner**, including AGPL-3.0 · 2026-12-10

## Decision
The PRD stack holds, with the versions below pinned in `pyproject.toml` and `uv.lock`.

| Component | Version | Licence | Note |
|---|---|---|---|
| Python (uv-managed) | 3.13 | PSF-2.0 | not the Microsoft Store build |
| PySide6-Essentials | 6.12.1 | LGPL-3.0 | Essentials only: smaller, no GPL-only modules |
| PyMuPDF | **1.28.2** | AGPL-3.0 | deliberately not 2.x, see below |
| RapidOCR | 3.10.1 | Apache-2.0 | optional extra `ocr` |
| ONNX Runtime (CPU) | 1.32.0 | MIT | optional extra `ocr` |
| OCR models PP-OCRv6 small | hashes in `infrastructure/ocr/models.json` | Apache-2.0 | shipped inside the RapidOCR wheel |
| Lucide icons | 1.89.0 | ISC | 25 SVG files, `docs/licenses/` |

Test and build only: pytest, pytest-qt, Ruff, pypdfium2 (independent PDF engine),
pymupdf-fonts (OFL). Shapely ships GEOS (LGPL-2.1) as a DLL. No paid or trial components.

## Why PyMuPDF 1.28.2 and not 2.2
Measured: 2.x makes `pymupdf-layout`, `pymupdf4llm`, ONNX Runtime and networkx mandatory, doubles
the install (99 MB against 49 MB), and adds 13 ONNX models with no licence statement of their own.
The PRD keeps AI layout models out until evaluated. **Risk:** 1.x may stop receiving security
fixes, and PDFs are untrusted input. Review monthly; move to 2.x if a fix appears only there.

## Process model
UI process plus one worker started with `multiprocessing` spawn. JSON header plus raw bytes over a
pipe; nothing from a PDF is ever unpickled. The pipe costs about 12 ms for a 13 MB bitmap, so
shared memory is not worth its complexity. This is crash isolation, **not** a security sandbox.

## Licence
PyMuPDF is AGPL-3.0, so the combined app must be AGPL-3.0 when passed to anyone, including one
colleague: complete corresponding source, licence texts and build instructions go with it. If that
is not acceptable, the PDF engine must change (candidate: PDFium) before any distribution.

## Alternatives considered
- **PDFium as engine:** permissive licence, but a lower-level editing API. Kept as test-only
  cross-check; the fallback if AGPL is rejected.
- **Packaging:** see ADR-0003.
