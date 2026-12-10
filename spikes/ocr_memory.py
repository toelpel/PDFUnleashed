"""Peak memory of one process doing OCR on a single 300 dpi A4 page."""

import sys

import numpy as np

from ocr_benchmark import TEXTS, make_page, peak_rss_mb
from pdfunleashed.infrastructure.ocr.provider import RapidOcrProvider

kw = {"max_side": int(sys.argv[1])} if len(sys.argv) > 1 else {}
image = np.asarray(make_page(TEXTS["de"][0], "figo", "sauber_300dpi", 0))[:, :, ::-1]
before = peak_rss_mb()
ocr = RapidOcrProvider(**kw)
ocr.recognize(image)
print(f"{kw or 'max_side 8000'}: vorher {before:.0f} MB, Spitze {peak_rss_mb():.0f} MB")
