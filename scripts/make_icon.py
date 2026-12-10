"""Render the program icon as a Windows .ico: ``make_icon.py OUT``."""

import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

SIZES = (16, 24, 32, 48, 64, 256)
SVG = Path(__file__).parents[1] / "src" / "pdfunleashed" / "resources" / "icons" / "app.svg"


def png(renderer: QSvgRenderer, size: int) -> bytes:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return buffer.data().data()


def main(out: Path) -> None:
    app = QGuiApplication([])
    pictures = [png(QSvgRenderer(str(SVG)), s) for s in SIZES]
    head = b"\0\0\1\0" + len(SIZES).to_bytes(2, "little")
    at, entries = 6 + 16 * len(SIZES), b""
    for size, data in zip(SIZES, pictures, strict=True):
        side = size % 256
        entries += bytes([side, side, 0, 0, 1, 0, 32, 0])
        entries += len(data).to_bytes(4, "little") + at.to_bytes(4, "little")
        at += len(data)
    out.write_bytes(head + entries + b"".join(pictures))
    app.quit()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
