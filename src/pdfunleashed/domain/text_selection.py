"""Text hit-testing and range selection on one page, independent of Qt and PyMuPDF."""

from __future__ import annotations

from dataclasses import dataclass

Rect = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class Char:
    text: str
    rect: Rect
    line: int


class PageText:
    def __init__(self, lines: list[dict]):
        """``lines``: ``[{"t": "abc", "r": [[x0, y0, x1, y1], ...]}, ...]`` in reading order."""
        self.chars: list[Char] = []
        self._lines: list[tuple[int, int, Rect]] = []  # first, last + 1, bounds
        for n, line in enumerate(lines):
            first = len(self.chars)
            self.chars += [Char(c, tuple(r), n) for c, r in zip(line["t"], line["r"], strict=True)]
            rects = [c.rect for c in self.chars[first:]]
            if rects:
                bounds = (min(r[0] for r in rects), min(r[1] for r in rects),
                          max(r[2] for r in rects), max(r[3] for r in rects))  # fmt: skip
                self._lines.append((first, len(self.chars), bounds))

    @property
    def lines(self) -> list[tuple[int, int, Rect]]:
        """Each line that has characters: first, last + 1, bounds."""
        return self._lines

    def caret_at(self, x: float, y: float) -> int:
        """Caret position (0..len) nearest to a point in page space."""
        if not self._lines:
            return 0

        def gap(b: Rect) -> tuple[float, float]:
            return max(b[1] - y, 0, y - b[3]), max(b[0] - x, 0, x - b[2])

        first, last, _ = min(self._lines, key=lambda ln: gap(ln[2]))
        for i in range(first, last):
            r = self.chars[i].rect
            if x < (r[0] + r[2]) / 2:
                return i
        return last

    def hits_text(self, x: float, y: float) -> bool:
        return any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for _, _, b in self._lines)

    def word_at(self, x: float, y: float) -> tuple[int, int] | None:
        for i, c in enumerate(self.chars):
            r = c.rect
            if r[0] <= x <= r[2] and r[1] <= y <= r[3] and not c.text.isspace():
                lo, hi = i, i + 1
                while lo > 0 and self._same_word(lo - 1, i):
                    lo -= 1
                while hi < len(self.chars) and self._same_word(hi, i):
                    hi += 1
                return lo, hi
        return None

    def _same_word(self, j: int, i: int) -> bool:
        return self.chars[j].line == self.chars[i].line and not self.chars[j].text.isspace()

    def text(self, start: int, end: int) -> str:
        out: list[str] = []
        for i in range(max(0, start), min(end, len(self.chars))):
            if out and self.chars[i].line != self.chars[i - 1].line:
                out.append("\n")
            out.append(self.chars[i].text)
        return "".join(out)

    def rects(self, start: int, end: int) -> list[Rect]:
        """One highlight rectangle per selected line."""
        out: list[Rect] = []
        for first, last, _ in self._lines:
            part = [c.rect for c in self.chars[max(first, start) : min(last, end)]]
            if part:
                out.append((min(r[0] for r in part), min(r[1] for r in part),
                            max(r[2] for r in part), max(r[3] for r in part)))  # fmt: skip
        return out
