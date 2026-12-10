"""Lucide icons (ISC), tinted from the theme tokens and rendered crisply at any DPI."""

from __future__ import annotations

from importlib import resources

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QIconEngine, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .theme import tokens


class _SvgEngine(QIconEngine):
    def __init__(self, name: str, role: str):
        super().__init__()
        self._name, self._role = name, role

    def _svg(self, mode, state) -> QByteArray:
        t = tokens()
        if mode == QIcon.Mode.Disabled:
            colour = t.text_disabled
        elif self._role == "on_accent":
            colour = t.on_accent
        elif self._role != "text":
            colour = getattr(t, self._role)
        else:
            colour = t.accent_hover if state == QIcon.State.On else t.text
        src = _source(self._name).replace("currentColor", colour)
        return QByteArray(src.replace('stroke-width="2"', 'stroke-width="1.75"').encode())

    def paint(self, painter: QPainter, rect, mode, state) -> None:
        QSvgRenderer(self._svg(mode, state)).render(painter, rect.toRectF())

    def pixmap(self, size: QSize, mode, state) -> QPixmap:
        pm = QPixmap(size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        self.paint(p, pm.rect(), mode, state)
        p.end()
        return pm

    def clone(self) -> QIconEngine:
        return _SvgEngine(self._name, self._role)


_cache: dict[str, str] = {}


def _source(name: str) -> str:
    if name not in _cache:
        path = resources.files("pdfunleashed") / "resources" / "icons" / f"{name}.svg"
        _cache[name] = path.read_text("utf-8")
    return _cache[name]


def icon(name: str, role: str = "text") -> QIcon:
    _source(name)  # fail early on a typo
    return QIcon(_SvgEngine(name, role))
