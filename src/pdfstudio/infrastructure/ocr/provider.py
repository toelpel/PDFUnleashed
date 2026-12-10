"""RapidOCR adapter: pinned models, explicit paths, no downloads."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

MAX_SIDE_PX = 8000  # RapidOCR's default of 2000 would silently halve a 300 dpi A4 page


class OcrUnavailable(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class OcrToken:
    text: str
    polygon: tuple[tuple[float, float], ...]  # image pixels, clockwise from top-left
    confidence: float  # raw model score, not a calibrated probability
    order: int
    model: str


def verified_models() -> dict[str, Path]:
    manifest = json.loads(resources.files(__package__).joinpath("models.json").read_text("utf-8"))
    root = Path(str(resources.files("rapidocr"))) / "models"
    paths = {}
    for role, spec in manifest["models"].items():
        path = root / spec["file"]
        if not path.is_file():
            raise OcrUnavailable(f"OCR-Modell fehlt: {spec['file']}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != spec["sha256"]:
            raise OcrUnavailable(f"OCR-Modell ist verändert oder beschädigt: {spec['file']}")
        paths[role] = path
    return paths


class RapidOcrProvider:
    def __init__(self, *, max_side: int = MAX_SIDE_PX, rec_model: Path | None = None):
        try:
            from rapidocr import RapidOCR
        except ImportError as exc:
            raise OcrUnavailable("OCR-Komponente ist nicht installiert.") from exc
        paths = verified_models()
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

    def recognize(self, image) -> list[OcrToken]:
        """``image``: encoded bytes or a BGR array. Tokens are text lines in reading order."""
        out = self._engine(image)
        if not out.txts:
            return []
        rows = list(zip(out.txts, out.boxes.tolist(), out.scores, strict=True))
        rows = _reading_order(rows)
        return [
            OcrToken(text, tuple(map(tuple, box)), float(score), i, self.model)
            for i, (text, box, score) in enumerate(rows)
        ]


def _reading_order(rows):
    """Group boxes into visual lines, then left to right. Column detection is Phase 3."""
    rows = sorted(rows, key=lambda r: sum(p[1] for p in r[1]))
    lines: list[list] = []
    for row in rows:
        cy = sum(p[1] for p in row[1]) / 4
        height = max(p[1] for p in row[1]) - min(p[1] for p in row[1])
        if lines:
            ref = lines[-1][0]
            if abs(cy - sum(p[1] for p in ref[1]) / 4) < 0.5 * height:
                lines[-1].append(row)
                continue
        lines.append([row])
    return [r for line in lines for r in sorted(line, key=lambda r: r[1][0][0])]
