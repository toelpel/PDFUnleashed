# Third-party licences

Runtime inventory, generated from the lockfile (`uv run pip-licenses`), checked 2026-12-14.

| Licence | Packages |
|---|---|
| AGPL-3.0 | pymupdf |
| LGPL-3.0 | PySide6-Essentials, shiboken6 (dynamic DLLs, replaceable) |
| Apache-2.0 | rapidocr and its PP-OCR models, opencv-python-headless, flatbuffers, requests, packaging |
| MPL-2.0 | certifi, tqdm |
| Apache-2.0 or BSD-3-Clause | cryptography (bundles OpenSSL, Apache-2.0), for checking digital signatures; with it cffi (MIT) and pycparser (BSD-3-Clause) |
| BSD-3-Clause | segno, for the QR code of new QR bills |
| MIT / BSD / PSF / MIT-CMU | onnxruntime, numpy, shapely (bundles GEOS, LGPL-2.1), pyclipper, pillow, protobuf, PyYAML, omegaconf, colorlog, colorama, six, typing_extensions, idna, urllib3, charset-normalizer |
| OFL-1.1 / AGPL-3.0 with font exception | fonts inside MuPDF, embedded by "Neu aufbauen" and new text: Charis SIL, Noto, Nimbus; Droid Sans Fallback is Apache-2.0 |
| AGPL-3.0 with font exception | URW base 35 fonts P052, C059, URW Bookman, URW Gothic for new text, bundled as OpenType from [ArtifexSoftware/urw-base35-fonts](https://github.com/ArtifexSoftware/urw-base35-fonts) at commit 3c0ba3b (exception in `urw-base35-LICENSE.txt`; the AGPL-3.0 text is `LICENSE`) |
| ISC | Lucide icons 1.89.0 (`lucide-LICENSE.txt`) |

**AI models** (ADR-0012) are not shipped; the program downloads them from Hugging Face when asked:

| Licence | Model |
|---|---|
| MIT | BAAI/bge-m3, as ONNX int8 by Xenova (`Xenova/bge-m3`), for the search by meaning |
| Apache-2.0 | Qwen/Qwen3.5-2B, as ONNX with 4-bit weights by onnx-community (`onnx-community/Qwen3.5-2B-ONNX`), for questions and summaries (ADR-0013) |
| Apache-2.0 | urchade/gliner_multi_pii-v1, as ONNX fp16 by onnx-community (`onnx-community/gliner_multi_pii-v1`), for names, companies and addresses; built on microsoft/mdeberta-v3-base (MIT) |

The project itself is AGPL-3.0 (`LICENSE`). The portable build also contains Python (PSF-2.0).
Licence texts are in `app\*.dist-info` and here. Sources: this project at the tag of the release on
[GitHub](https://github.com/toelpel/PDFUnleashed); the packages, in the exact versions of `uv.lock`, on
[PyPI](https://pypi.org); Qt for Python on [code.qt.io](https://code.qt.io/cgit/pyside/pyside-setup.git/); MuPDF on
[GitHub](https://github.com/ArtifexSoftware/mupdf).
