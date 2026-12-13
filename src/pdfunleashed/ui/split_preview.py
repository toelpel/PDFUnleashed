"""Shows which pages end up in which file, before a document is split."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QScrollArea, QSizePolicy, QWidget

from pdfunleashed.domain import page_range
from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import theme
from .dialogs import tr

CELL_W, CELL_H, PICTURE = 68, 98, 74  # a page with its number; the longest side of its picture
PAD, HEAD = theme.SPACE_M, 44
SHOWN = 24  # pages of one file that are shown; the rest is a number


class SplitPreview(QScrollArea):
    def __init__(self, worker: WorkerClient, session: str, pages: list[dict]):
        super().__init__()
        self.body = _Cards(worker, session, pages)
        self.setWidget(self.body)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumSize(560, 340)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName(tr("Vorschau der neuen Dateien"))

    def show_parts(self, parts: list[tuple[str, list[int]]], left_out: list[int]) -> None:
        self.body.show_parts(parts, left_out)

    def release(self) -> None:
        self.body.release()


class _Cards(QWidget):
    """One card for each file, with small pictures of its pages."""

    def __init__(self, worker: WorkerClient, session: str, pages: list[dict]):
        super().__init__()
        self._worker, self._session, self._pages = worker, session, pages
        self._cards: list[tuple[str, str, list[int], bool]] = []  # title, detail, pages, left out
        self._pictures: dict[int, QPixmap] = {}
        self._asked: set[int] = set()
        self._group = f"split:{id(self)}"
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def release(self) -> None:
        self._worker.cancel(self._group)
        self._asked -= self._asked - set(self._pictures)

    def show_parts(self, parts: list[tuple[str, list[int]]], left_out: list[int]) -> None:
        self._cards = [(f"{name}.pdf", self._detail(pages), pages, False) for name, pages in parts]
        if left_out and parts:
            self._cards.append((tr("In keiner Datei"), self._detail(left_out), left_out, True))
        self.setAccessibleDescription("; ".join(f"{c[0]}: {c[1]}" for c in self._cards))
        self.setMinimumHeight(self.heightForWidth(max(1, self.width())))
        self.updateGeometry()
        self.update()

    @staticmethod
    def _detail(pages: list[int]) -> str:
        one = len(pages) == 1
        text = page_range.describe(pages).replace("-", "–")
        if len(text) > 40:
            text = text[:38] + " …"
        if one:
            return tr("Seite {0}").format(text)
        return tr("{0} Seiten: {1}").format(len(pages), text)

    # ------------------------------------------------------------ geometry
    def _columns(self, width: int) -> int:
        return max(1, (width - 2 * PAD) // CELL_W)

    @staticmethod
    def _cells(pages: list[int]) -> int:
        return len(pages) if len(pages) <= SHOWN else SHOWN + 1

    def _height(self, pages: list[int], columns: int) -> int:
        return HEAD + -(-self._cells(pages) // columns) * CELL_H + theme.SPACE_S

    def heightForWidth(self, width: int) -> int:
        n = self._columns(width)
        return sum(self._height(c[2], n) + theme.SPACE_S for c in self._cards) + theme.SPACE_S

    def sizeHint(self) -> QSize:
        return QSize(560, max(1, self.heightForWidth(max(560, self.width()))))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.setMinimumHeight(self.heightForWidth(self.width()))

    # ------------------------------------------------------------ pictures
    def _want(self, n: int) -> None:
        if n in self._asked:
            return
        self._asked.add(n)
        page = self._pages[n]
        scale = PICTURE * self.devicePixelRatioF() / max(page["w"], page["h"])

        def ready(info: dict, data) -> None:
            img = QImage(data, info["w"], info["h"], info["stride"], QImage.Format.Format_RGB888)
            picture = QPixmap.fromImage(img)
            picture.setDevicePixelRatio(self.devicePixelRatioF())
            self._pictures[n] = picture
            self.update()

        self._worker.request(
            "render", {"session": self._session, "page": n, "scale": scale, "once": True}, ready,
            lambda _code, _message: None, priority=3, group=self._group,
        )  # fmt: skip

    # ------------------------------------------------------------ painting
    def paintEvent(self, event) -> None:
        t, p = theme.tokens(), QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        columns, y, seen = self._columns(self.width()), theme.SPACE_S, event.rect()
        for title, detail, pages, out in self._cards:
            tall = self._height(pages, columns)
            if y < seen.bottom() and y + tall > seen.top():
                card = QRectF(0.5, y + 0.5, self.width() - 1, tall - 1)
                self._paint_card(p, t, card, title, detail, pages, out, columns, seen)
            y += tall + theme.SPACE_S

    def _paint_card(self, p, t, card, title, detail, pages, out, columns, seen) -> None:
        p.setPen(QPen(QColor(t.warning if out else t.border), 1,
                      Qt.PenStyle.DashLine if out else Qt.PenStyle.SolidLine))  # fmt: skip
        p.setBrush(QColor(t.app_bg if out else t.panel))
        p.drawRoundedRect(card, theme.RADIUS, theme.RADIUS)
        head = QRectF(card.x() + PAD, card.y(), card.width() - 2 * PAD, HEAD)
        font = p.font()
        small = QFontMetrics(font).horizontalAdvance(detail) + theme.SPACE_M
        p.setPen(QColor(t.text_secondary))
        p.drawText(head, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, detail)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(t.warning if out else t.text))
        room = head.adjusted(0, 0, -small, 0)
        name = QFontMetrics(font).elidedText(title, Qt.TextElideMode.ElideMiddle, int(room.width()))
        p.drawText(room, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)
        font.setBold(False)
        p.setFont(font)
        for i in range(self._cells(pages)):
            x = card.x() + PAD + (i % columns) * CELL_W
            cell = QRectF(x, card.y() + HEAD + (i // columns) * CELL_H, CELL_W, CELL_H)
            if cell.bottom() < seen.top() or cell.top() > seen.bottom():
                continue
            if i == SHOWN:
                p.setPen(QColor(t.text_secondary))
                p.drawText(cell, Qt.AlignmentFlag.AlignCenter, f"+{len(pages) - SHOWN}")
            else:
                self._paint_page(p, t, cell, pages[i], out)

    def _paint_page(self, p, t, cell: QRectF, n: int, out: bool) -> None:
        page = self._pages[n]
        s = min((CELL_W - 10) / page["w"], PICTURE / page["h"])
        w, h = page["w"] * s, page["h"] * s
        sheet = QRectF(cell.center().x() - w / 2, cell.y() + PICTURE - h, w, h)
        p.setOpacity(0.45 if out else 1)
        p.fillRect(sheet, Qt.GlobalColor.white)
        if picture := self._pictures.get(n):
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(sheet, picture, QRectF(picture.rect()))
        else:
            self._want(n)
        p.setPen(QPen(QColor(t.border_control), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(sheet)
        p.setOpacity(1)
        p.setPen(QColor(t.text_secondary))
        below = QRectF(cell.x(), cell.y() + PICTURE + 2, cell.width(), CELL_H - PICTURE - 4)
        p.drawText(below, Qt.AlignmentFlag.AlignCenter, str(n + 1))
