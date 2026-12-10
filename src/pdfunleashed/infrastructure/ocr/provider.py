"""RapidOCR adapter: pinned models, explicit paths, no downloads."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from pdfunleashed.domain.ocr import bounds, reading_order, split_line

MAX_SIDE_PX = 8000  # RapidOCR's default of 2000 would silently halve a 300 dpi A4 page
WEAK = 0.85  # mean score below which the page may be lying on its side or upside down


class OcrUnavailable(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Recognised:
    words: list[dict]  # in reading order, image pixels; see domain.ocr
    turn: int  # degrees clockwise that would make the picture upright
    model: str

    @property
    def text(self) -> str:
        lines: dict[int, list[str]] = {}
        for w in self.words:
            lines.setdefault(w["l"], []).append(w["t"])
        return "\n".join(" ".join(line) for line in lines.values())


def verified_models() -> dict[str, Path]:
    manifest = json.loads(resources.files(__package__).joinpath("models.json").read_text("utf-8"))
    try:
        root = Path(str(resources.files("rapidocr"))) / "models"
    except ModuleNotFoundError as exc:
        raise OcrUnavailable("Die Texterkennung ist nicht installiert.") from exc
    paths = {}
    for role, spec in manifest["models"].items():
        path = root / spec["file"]
        if not path.is_file():
            raise OcrUnavailable(f"Ein Modell der Texterkennung fehlt: {spec['file']}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != spec["sha256"]:
            raise OcrUnavailable(
                f"Ein Modell der Texterkennung ist verändert oder beschädigt: {spec['file']}"
            )
        paths[role] = path
    return paths


class RapidOcrProvider:
    def __init__(self, *, max_side: int = MAX_SIDE_PX, rec_model: Path | None = None):
        paths = verified_models()
        from rapidocr import RapidOCR

        rec = rec_model or paths["rec"]
        self.model = f"{paths['det'].stem}+{rec.stem}"
        self._engine = RapidOCR(
            params={
                "Global.log_level": "error",
                "Global.max_side_len": max_side,
                "Global.use_cls": False,
                "Det.model_path": str(paths["det"]),
                "Cls.model_path": str(paths["cls"]),
                "Rec.model_path": str(rec),
            }
        )

    def recognize(self, image) -> Recognised:
        """``image``: a BGR array."""
        import numpy as np

        lines = self._lines(image)
        turn = 0
        if _weak(lines):
            # Lying lines are read too, but their words would be placed across.
            best = 0.5 * _merit(lines) if _tall(lines) else _merit(lines)
            for k in (1, 2, 3):  # quarter turns clockwise
                turned = self._lines(np.ascontiguousarray(np.rot90(image, -k)))
                # Clearly better, or it stays as it is.
                if not _tall(turned) and _merit(turned) > best * 1.1:
                    lines, turn, best = turned, 90 * k, _merit(turned)
        order = reading_order([bounds(quad) for _, quad, _, _ in lines])
        words = []
        for n, i in enumerate(order):
            text, quad, score, found = lines[i]
            for word in split_line(text, quad, score, found):
                word["l"] = n
                word["q"] = [_back(p, turn, image.shape) for p in word["q"]]
                word["c"] = round(word["c"], 4)
                words.append(word)
        return Recognised(words, turn, self.model)

    def _lines(self, image) -> list[tuple]:
        """(text, corners, score, words) as the recogniser finds them."""
        out = self._engine(image, return_word_box=True)
        if not out.txts:
            return []
        lines = []
        parts = out.word_results or [()] * len(out.txts)
        for text, quad, score, found in zip(
            out.txts, out.boxes.tolist(), out.scores, parts, strict=True
        ):
            # Full-width forms and the like; never a guess about the content.
            text = unicodedata.normalize("NFC", text).strip()
            if text:
                found = [
                    (unicodedata.normalize("NFC", w[0]), float(w[1]), w[2])
                    for w in found
                    if w and w[2] is not None
                ]
                lines.append((text, quad, float(score), found))
        return lines


def _weak(lines: list[tuple]) -> bool:
    if not lines:
        return False
    letters = sum(len(t) for t, *_ in lines)
    return _tall(lines) or sum(len(t) * s for t, _, s, _ in lines) / letters < WEAK


def _tall(lines: list[tuple]) -> bool:
    """Most text runs up or down the picture."""
    tall = 0
    for text, quad, *_ in lines:
        x0, y0, x1, y1 = bounds(quad)
        tall += len(text) > 2 and y1 - y0 > 1.5 * (x1 - x0)
    return tall * 2 > len(lines)


def _merit(lines: list[tuple]) -> float:
    return sum(len(t) * max(0.0, s - 0.5) for t, _, s, _ in lines if len(t) > 1)


def _back(point, turn: int, shape) -> list[float]:
    """From a picture turned clockwise to the original one."""
    (x, y), (h, w) = point, shape[:2]
    x, y = {0: (x, y), 90: (y, h - x), 180: (w - x, h - y), 270: (w - y, x)}[turn]
    return [round(float(x), 1), round(float(y), 1)]
