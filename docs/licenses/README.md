# Third-party licences

Runtime inventory, generated from the lockfile (`uv run pip-licenses`), checked 2026-12-10.

| Licence | Packages |
|---|---|
| AGPL-3.0 | pymupdf |
| LGPL-3.0 | PySide6-Essentials, shiboken6 (dynamic DLLs, replaceable) |
| Apache-2.0 | rapidocr and its PP-OCR models, opencv-python-headless, flatbuffers, requests, packaging |
| MPL-2.0 | certifi, tqdm |
| MIT / BSD / PSF / MIT-CMU | onnxruntime, numpy, shapely (bundles GEOS, LGPL-2.1), pyclipper, pillow, protobuf, PyYAML, omegaconf, colorlog, colorama, six, typing_extensions, idna, urllib3, charset-normalizer |
| OFL-1.1 / AGPL-3.0 with font exception | fonts inside MuPDF, embedded by "Neu aufbauen" and new text: Charis SIL, Noto, Nimbus; Droid Sans Fallback is Apache-2.0 |
| ISC | Lucide icons 1.89.0 (`lucide-LICENSE.txt`) |

The project itself is AGPL-3.0 (`LICENSE`). The portable build also contains Python (PSF-2.0).
Full licence texts and corresponding sources must be collected per release; that is not done yet.
