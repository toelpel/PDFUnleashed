"""Checking recognised text: the scan beside the result (reference: mockup 06).

Nothing is changed in the PDF until the user accepts the result.
"""

from __future__ import annotations

from math import atan2, degrees, dist

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.domain.geometry import zoom_to_scale
from pdfunleashed.domain.ocr import bounds, level
from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import theme
from .canvas import MAX_ZOOM, MIN_ZOOM, ZOOM_STEPS
from .components import label, primary_button
from .icons import icon
from .pages import PageModel
from .recognition import PageResult, Recognition

GAP, HEAD = theme.SPACE_L, 34
MAX_PIXELS = 16_000_000
_ROLE = Qt.ItemDataRole.UserRole


class ReviewCanvas(QAbstractScrollArea):
    """Original and result of one page, side by side; they scroll and zoom together."""

    zoom_changed = Signal(float)
    word_clicked = Signal(int)

    def __init__(self, worker: WorkerClient, session: str, recognition: Recognition):
        super().__init__()
        self._worker, self._session, self._recognition = worker, session, recognition
        self.page = 0
        self._info: dict | None = None  # the page
        self.current = -1  # word
        self.zoom = 1.0
        self._fit: str | None = "width"
        self._picture: QPixmap | None = None
        self._shown: tuple | None = None  # what the picture shows
        self._asked: tuple | None = None
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(self.tr("Original und erkannter Text"))
        self._timer = QTimer(self, singleShot=True, interval=60)
        self._timer.timeout.connect(self._request)
        self._wheel_rest = 0

    # ------------------------------------------------------------ content
    def show_page(self, number: int, info: dict) -> None:
        def key(page: dict) -> tuple:
            return page["id"], page["rotation"], page["rev"]

        fresh = self._info is None or key(info) != key(self._info)
        self.page, self._info = number, info
        if fresh:
            self.current = -1
            self._picture = self._shown = None
            self.verticalScrollBar().setValue(0)
        self._relayout()

    @property
    def result(self) -> PageResult | None:
        return self._recognition.result(self._info) if self._info else None

    def set_current(self, word: int) -> None:
        self.current = word
        result = self.result
        if result and 0 <= word < len(result.words):
            r, view = self._to_view(0, bounds(result.words[word]["q"])), self.viewport().rect()
            v, h = self.verticalScrollBar(), self.horizontalScrollBar()
            if r.top() < HEAD or r.bottom() > view.height():
                v.setValue(round(v.value() + r.center().y() - view.height() / 2))
            if r.left() < 0 or r.right() > view.width():
                h.setValue(round(h.value() + r.center().x() - view.width() / 4))
        self.viewport().update()

    def word_picture(self, word: int) -> QPixmap | None:
        """The word and a little around it, cut from the scan."""
        result = self.result
        if not result or self._picture is None or not 0 <= word < len(result.words):
            return None
        x0, y0, x1, y1 = bounds(result.words[word]["q"])
        s, pad = self._picture.width() / self._info["w"], 0.5 * min(y1 - y0, x1 - x0)
        box = QRectF(x0 - 2 * pad, y0 - pad, x1 - x0 + 4 * pad, y1 - y0 + 2 * pad)
        box = QRectF(box.x() * s, box.y() * s, box.width() * s, box.height() * s)
        return self._picture.copy(box.toAlignedRect() & self._picture.rect())

    # ------------------------------------------------------------ zoom
    def set_zoom(self, zoom: float, anchor: QPointF | None = None) -> None:
        self._fit = None
        self._set(zoom, anchor)

    def step_zoom(self, direction: int, anchor: QPointF | None = None) -> None:
        steps = ZOOM_STEPS if direction > 0 else ZOOM_STEPS[::-1]
        wanted = (s for s in steps if (s - self.zoom) * direction > 0.005)
        self.set_zoom(next(wanted, self.zoom), anchor)

    def set_fit(self, mode: str) -> None:
        self._fit = mode
        self._relayout()

    def _set(self, zoom: float, anchor: QPointF | None = None) -> None:
        zoom = max(MIN_ZOOM, min(MAX_ZOOM, zoom))
        if abs(zoom - self.zoom) < 1e-4:
            return
        anchor = anchor or QPointF(self.viewport().width() / 2, self.viewport().height() / 2)
        h, v = self.horizontalScrollBar(), self.verticalScrollBar()
        old = self._size()
        fx, fy = (h.value() + anchor.x()) / old.width(), (v.value() + anchor.y()) / old.height()
        self.zoom = zoom
        self._bars()
        new = self._size()
        h.setValue(round(fx * new.width() - anchor.x()))
        v.setValue(round(fy * new.height() - anchor.y()))
        self._timer.start()
        self.viewport().update()
        self.zoom_changed.emit(zoom)

    def _relayout(self) -> None:
        if self._info and self._fit:
            w = (self.viewport().width() - 3 * GAP) / 2 / self._info["w"]
            h = (self.viewport().height() - HEAD - GAP) / self._info["h"]
            self._set((min(w, h) if self._fit == "page" else w) / zoom_to_scale(1.0))
        self._bars()
        self._timer.start()
        self.viewport().update()

    def _size(self) -> QRectF:
        s = zoom_to_scale(self.zoom)
        w, h = (self._info["w"], self._info["h"]) if self._info else (1, 1)
        return QRectF(0, 0, 2 * w * s + 3 * GAP, h * s + HEAD + GAP)

    def _bars(self) -> None:
        size, view = self._size(), self.viewport().rect()
        for bar, whole, part in (
            (self.horizontalScrollBar(), size.width(), view.width()),
            (self.verticalScrollBar(), size.height(), view.height()),
        ):
            bar.setRange(0, max(0, round(whole - part)))
            bar.setPageStep(part)
            bar.setSingleStep(40)

    def _page_rect(self, side: int) -> QRectF:
        s, size, view = zoom_to_scale(self.zoom), self._size(), self.viewport().rect()
        left = max(0.0, (view.width() - size.width()) / 2) - self.horizontalScrollBar().value()
        w, h = self._info["w"] * s, self._info["h"] * s
        return QRectF(left + GAP + side * (w + GAP), HEAD - self.verticalScrollBar().value(), w, h)

    def _to_view(self, side: int, box) -> QRectF:
        s, page = zoom_to_scale(self.zoom), self._page_rect(side)
        x0, y0, x1, y1 = box
        return QRectF(page.x() + x0 * s, page.y() + y0 * s, (x1 - x0) * s, (y1 - y0) * s)

    # ------------------------------------------------------------ picture of the page
    def _request(self) -> None:
        if not self._info or not self.isVisible():
            return
        w, h = self._info["w"], self._info["h"]
        scale = zoom_to_scale(self.zoom) * self.devicePixelRatioF()
        scale = min(max(scale, 1.5), (MAX_PIXELS / (w * h)) ** 0.5)
        want = (self._info["id"], self._info["rotation"], self._info["rev"], round(scale, 3))
        if want in (self._shown, self._asked):
            return
        self._asked = want
        self._worker.cancel(self._group)

        def ready(info: dict, data) -> None:
            form = QImage.Format.Format_RGB888
            image = QImage(data, info["w"], info["h"], info["stride"], form)
            self._picture, self._shown, self._asked = QPixmap.fromImage(image), want, None
            self.viewport().update()
            self.zoom_changed.emit(self.zoom)

        def failed(*_args) -> None:
            self._asked = None

        args = {"session": self._session, "page": self.page, "scale": scale}
        self._worker.request("render", args, ready, failed, priority=1, group=self._group)

    @property
    def _group(self) -> str:
        return f"review:{self._session}"

    def release(self) -> None:
        self._timer.stop()
        self._worker.cancel(self._group)

    # ------------------------------------------------------------ painting
    def paintEvent(self, _event) -> None:
        t = theme.tokens()
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), QColor(t.canvas))
        if not self._info:
            return
        hints = QPainter.RenderHint
        p.setRenderHints(hints.Antialiasing | hints.SmoothPixmapTransform)
        result = self.result
        for side in (0, 1):
            page = self._page_rect(side)
            p.fillRect(page, QColor("#FFFFFF"))
            if side == 0 and self._picture is not None:
                p.drawPixmap(page, self._picture, QRectF(self._picture.rect()))
            p.setPen(QPen(QColor(t.border), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(page)
            if result:
                self._paint_words(p, side, result)
        if not result or not result.words:
            self._paint_note(p, self._page_rect(1), self._note(result))
        p.setPen(QColor(t.text_secondary))
        for side, text in ((0, self.tr("Original")), (1, self.tr("Erkannter Text"))):
            page = self._page_rect(side)
            head = QRectF(page.x(), 0, max(120.0, page.width()), HEAD)
            p.fillRect(head.adjusted(-GAP, 0, GAP, 0), QColor(t.canvas))
            p.drawText(head, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)

    def _note(self, result: PageResult | None) -> str:
        if self._recognition.problem:
            return self._recognition.problem
        if result is None:
            waiting = any(q["id"] == self._info["id"] for q in self._recognition.queue)
            return self.tr("Wird erkannt …") if waiting else self.tr("Noch nicht erkannt")
        if result.problem:
            return result.problem
        return {
            "text": self.tr(
                "Hier steht schon richtiger Text. Bilder mit Text gibt es auf dieser Seite nicht."
            ),
            "blank": self.tr("Diese Seite ist leer."),
        }.get(result.kind, self.tr("Auf dieser Seite wurde kein Text gefunden."))

    def _paint_note(self, p: QPainter, page: QRectF, text: str) -> None:
        p.setPen(QColor(theme.LIGHT.text_secondary))
        area = QRectF(page.x() + 12, max(page.y(), HEAD) + 40, page.width() - 24, 80)
        p.drawText(area, Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap, text)

    def _paint_words(self, p: QPainter, side: int, result: PageResult) -> None:
        s, page = zoom_to_scale(self.zoom), self._page_rect(side)
        visible, font = QRectF(self.viewport().rect()), QFont(theme.FONT_FAMILIES)
        for i, word in enumerate(result.words):
            box = self._to_view(side, bounds(word["q"]))
            if not box.intersects(visible):
                continue
            grade = level(word)
            fill, line = theme.OCR[grade]
            if side == 1:
                p.fillRect(box, QColor(fill))
                self._paint_text(p, page, s, word, font)
            if grade != "good":  # not by colour alone
                style = Qt.PenStyle.SolidLine if grade == "doubtful" else Qt.PenStyle.DashLine
                p.setPen(QPen(QColor(line), 2, style))
                p.drawLine(box.bottomLeft(), box.bottomRight())
            if i == self.current:
                p.setPen(QPen(QColor(theme.LIGHT.accent), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(box.adjusted(-2, -2, 2, 2), 3, 3)

    @staticmethod
    def _paint_text(p: QPainter, page: QRectF, s: float, word: dict, font: QFont) -> None:
        a, b, _, d = word["q"]
        width, height = dist(a, b) * s, dist(a, d) * s
        font.setPixelSize(max(2, round(height * 0.72)))
        advance = QFontMetricsF(font).horizontalAdvance(word["t"])
        if advance <= 0:
            return
        p.save()
        p.translate(page.x() + d[0] * s, page.y() + d[1] * s)
        p.rotate(degrees(atan2(b[1] - a[1], b[0] - a[0])))
        p.scale(width / advance, 1)
        p.setFont(font)
        p.setPen(QColor(theme.LIGHT.text))
        p.drawText(QPointF(0, -height * 0.24), word["t"])
        p.restore()

    # ------------------------------------------------------------ events
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._relayout()

    def scrollContentsBy(self, _dx: int, _dy: int) -> None:
        self.viewport().update()

    def mousePressEvent(self, event) -> None:
        result = self.result
        if event.button() != Qt.MouseButton.LeftButton or not result:
            return
        for i, word in enumerate(result.words):
            box = bounds(word["q"])
            if any(self._to_view(side, box).contains(event.position()) for side in (0, 1)):
                self.word_clicked.emit(i)
                return

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._wheel_rest += event.angleDelta().y()
            steps = int(self._wheel_rest / 120)
            self._wheel_rest -= steps * 120
            for _ in range(abs(steps)):
                self.step_zoom(1 if steps > 0 else -1, event.position())
        else:
            super().wheelEvent(event)


class Ring(QWidget):
    """The share of words that were read with certainty."""

    def __init__(self):
        super().__init__()
        self._share = 0.0
        self.setFixedSize(84, 84)

    def set_share(self, share: float) -> None:
        self._share = share
        self.setAccessibleName(self.tr("{0} % sicher erkannt").format(self.percent))
        self.update()

    @property
    def percent(self) -> int:
        # Never 100 % while something is left to check.
        return 100 if self._share >= 1 else min(99, round(100 * self._share))

    def paintEvent(self, _event) -> None:
        t = theme.tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(6, 6, -6, -6)
        p.setPen(QPen(QColor(t.border), 7))
        p.drawEllipse(r)
        pen = QPen(QColor(t.success if self._share > 0.97 else t.warning), 7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(r, 90 * 16, round(-360 * 16 * self._share))
        font = p.font()
        font.setPixelSize(theme.FONT_HEADING_PX + 2)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor(t.text))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, f"{self.percent} %")


class ReviewPanel(QWidget):
    """Leads through the words that may be wrong: Enter confirms and goes on."""

    chosen = Signal(int, int)  # page, word
    edited = Signal()
    upright_wanted = Signal()

    def __init__(self, recognition: Recognition, model: PageModel, canvas: ReviewCanvas):
        super().__init__()
        self.setObjectName("sidePanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._recognition, self._model, self._canvas = recognition, model, canvas
        self._at: tuple[int, int] | None = None
        self.ring = Ring()
        self.summary = label("")
        self.summary.setTextFormat(Qt.TextFormat.RichText)  # only numbers go in
        self.summary.setWordWrap(True)
        top = QHBoxLayout()
        top.setSpacing(theme.SPACE_M)
        top.addWidget(self.ring)
        top.addWidget(self.summary, 1)
        self.list = QListWidget(objectName="doubts")
        self.list.setAccessibleName(self.tr("Unsichere Wörter"))
        self.list.itemClicked.connect(lambda item: self.chosen.emit(*item.data(_ROLE)))
        self._list_head = label(self.tr("Zu prüfen"), "heading")
        inside = QWidget(objectName="sidePanel")
        scroll = QScrollArea(widgetResizable=True)  # for low windows
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inside)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        self.list.setMinimumHeight(120)
        box = QVBoxLayout(inside)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_M)
        box.addLayout(top)
        box.addWidget(self._build_turned())
        box.addWidget(self._build_card())
        box.addWidget(self._list_head)
        box.addWidget(self.list, 1)
        box.addStretch()
        self.setFixedWidth(290)

    def _build_card(self) -> QWidget:
        self._card = QFrame(objectName="card")
        self._picture = QLabel(objectName="paper", alignment=Qt.AlignmentFlag.AlignCenter)
        self._picture.setFixedHeight(64)
        self.field = QLineEdit()
        self.field.setAccessibleName(self.tr("Erkanntes Wort"))
        self.field.setMinimumHeight(32)
        self.field.returnPressed.connect(self.accept)
        right = QPushButton(icon("check"), self.tr("Stimmt"))
        right.setToolTip(self.tr("Bestätigen und weiter (Enter)"))
        right.clicked.connect(self.accept)
        drop = QPushButton(self.tr("Weglassen"))
        drop.setToolTip(self.tr("Das ist kein Text, zum Beispiel ein Fleck"))
        drop.clicked.connect(self._drop)
        buttons = QHBoxLayout()
        buttons.addWidget(right, 1)
        buttons.addWidget(drop, 1)
        self._card_head = label("", "heading")
        card = QVBoxLayout(self._card)
        card.setContentsMargins(*[theme.SPACE_M] * 4)
        card.setSpacing(theme.SPACE_S)
        for w in (self._card_head, self._picture, self.field):
            card.addWidget(w)
        card.addLayout(buttons)
        return self._card

    def _build_turned(self) -> QWidget:
        self._turned = QFrame(objectName="card")
        box = QVBoxLayout(self._turned)
        box.setContentsMargins(*[theme.SPACE_M] * 4)
        box.addWidget(label(self.tr("Diese Seite liegt nicht aufrecht.")))
        upright = QPushButton(icon("rotate-cw"), self.tr("Seite aufrichten"))
        upright.clicked.connect(self.upright_wanted)
        box.addWidget(upright)
        return self._turned

    # ------------------------------------------------------------ state
    def refresh(self) -> None:
        pages, words = self._model.pages, self._recognition.words()
        doubts = self._recognition.doubts(pages)
        self.ring.setVisible(bool(words))
        self.ring.set_share(1 - len(doubts) / len(words) if words else 0)
        if words:
            if len(doubts) > 1:
                more = self.tr("{0} unsichere").format(len(doubts))
            else:
                more = self.tr("1 unsicheres") if doubts else self.tr("nichts zu prüfen")
            text = self.tr("<b>sicher erkannt</b><br>{0} Wörter,<br>{1}")
            self.summary.setText(text.format(len(words), more))
        elif self._recognition.running:
            self.summary.setText(self.tr("Der Text wird erkannt …"))
        else:
            self.summary.setText(self.tr("Kein Text erkannt"))
        self._fill(pages, doubts)
        for w in (self._list_head, self.list):
            w.setVisible(bool(doubts))
        result = self._canvas.result
        self._turned.setVisible(bool(result and result.turn))
        if self._at and not self._word():
            self._at = None
        self._card.setVisible(self._at is not None)
        self._mark_list()

    def _fill(self, pages: list[dict], doubts: list[tuple[int, int]]) -> None:
        words = [self._recognition.result(pages[n]).words[i] for n, i in doubts[:500]]
        shown = [(*d, w["t"]) for d, w in zip(doubts, words, strict=False)]
        if shown == getattr(self, "_listed", None):
            return
        self._listed = shown
        at = self.list.verticalScrollBar().value()
        self.list.clear()
        for (n, i), word in zip(doubts, words, strict=False):
            bad = level(word) == "doubtful"
            sign = icon("circle-alert", "error") if bad else icon("triangle-alert", "warning")
            page = self.tr("Seite {0}").format(n + 1)
            item = QListWidgetItem(sign, f"{word['t']}   ·   {page}")
            item.setData(_ROLE, (n, i))
            self.list.addItem(item)
        self.list.verticalScrollBar().setValue(at)

    def _word(self) -> dict | None:
        if not self._at or not 0 <= self._at[0] < len(self._model.pages):
            return None
        result = self._recognition.result(self._model.pages[self._at[0]])
        here = result and 0 <= self._at[1] < len(result.words)
        return result.words[self._at[1]] if here else None

    def show_word(self, page: int, word: int) -> None:
        self._at = (page, word)
        entry = self._word()
        if not entry:
            return
        heads = {
            "good": self.tr("Wort ändern"),
            "unsure": self.tr("Stimmt das?"),
            "doubtful": self.tr("Wahrscheinlich falsch"),
        }
        self._card_head.setText(heads[level(entry)])
        self.field.setText(entry["t"])
        self._card.show()
        self.show_picture()
        self.field.setFocus()
        self.field.selectAll()
        self._mark_list()

    def _mark_list(self) -> None:
        for i in range(self.list.count()):
            if tuple(self.list.item(i).data(_ROLE)) == self._at:
                self.list.setCurrentRow(i)
                return
        self.list.setCurrentRow(-1)

    def show_picture(self) -> None:
        if not self._at or self._at[0] != self._canvas.page:
            return
        picture = self._canvas.word_picture(self._at[1])
        if picture is None or picture.isNull():
            self._picture.clear()
            return
        ratio = self.devicePixelRatioF()
        size = QSize(round(226 * ratio), round(56 * ratio))
        keep, smooth = Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode
        picture = picture.scaled(size, keep, smooth.SmoothTransformation)
        picture.setDevicePixelRatio(ratio)
        self._picture.setPixmap(picture)

    # ------------------------------------------------------------ deciding
    def accept(self) -> None:
        if not (entry := self._word()):
            return
        text = " ".join(self.field.text().split())
        if text:
            entry["t"], entry["ok"] = text, True
            self._go_on()
        else:
            self._drop()

    def _drop(self) -> None:
        if entry := self._word():
            self._recognition.result(self._model.pages[self._at[0]]).words.remove(entry)
            self._at = (self._at[0], self._at[1] - 1)
            self._go_on()

    def _go_on(self) -> None:
        here, self._at = self._at, None
        doubts = self._recognition.doubts(self._model.pages)
        following = next((d for d in doubts if d > here), doubts[0] if doubts else None)
        self.edited.emit()
        if following:
            self.chosen.emit(*following)
        else:
            self._canvas.set_current(-1)
            self._canvas.setFocus()


class OcrReview(QWidget):
    accepted = Signal()
    discarded = Signal()
    upright_wanted = Signal(int, int)  # page, degrees
    page_changed = Signal(int)

    def __init__(
        self, worker: WorkerClient, session: str, recognition: Recognition, model: PageModel
    ):
        super().__init__()
        self._recognition, self._model = recognition, model
        self.canvas = ReviewCanvas(worker, session, recognition)
        self.panel = ReviewPanel(recognition, model, self.canvas)
        self._started = False  # the first doubtful word has been shown

        self._bar = QProgressBar()
        self._bar.setTextVisible(False)
        self._bar.setFixedSize(160, 6)
        self._status = label("", "secondary")
        self._stop = QPushButton(self.tr("Abbrechen"))
        self._stop.clicked.connect(recognition.cancel)
        self._discard = QPushButton(self.tr("Verwerfen"))
        self._discard.clicked.connect(self.discarded)
        self.apply = primary_button(self.tr("Durchsuchbar machen"), "check")
        self.apply.clicked.connect(self.accepted)
        foot = QWidget(objectName="statusBar")
        foot.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        row = QHBoxLayout(foot)
        row.setContentsMargins(theme.SPACE_L, theme.SPACE_S, theme.SPACE_L, theme.SPACE_S)
        row.setSpacing(theme.SPACE_M)
        for w in (self._bar, self._status, self._stop):
            row.addWidget(w)
        row.addStretch()
        row.addWidget(self._discard)
        row.addWidget(self.apply)

        middle = QHBoxLayout()
        middle.setSpacing(0)
        middle.addWidget(self.canvas, 1)
        middle.addWidget(self.panel)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addLayout(middle, 1)
        box.addWidget(foot)

        recognition.changed.connect(self.refresh)
        self.panel.chosen.connect(self.choose)
        self.panel.edited.connect(self.refresh)
        self.panel.upright_wanted.connect(self._upright)
        self.canvas.word_clicked.connect(lambda i: self.choose(self.canvas.page, i))
        self.canvas.zoom_changed.connect(lambda _z: self.panel.show_picture())

    @property
    def page(self) -> int:
        return self.canvas.page

    def show_page(self, page: int) -> None:
        if not self._model.pages:
            return
        page = max(0, min(page, len(self._model.pages) - 1))
        before = self.canvas.page
        self.canvas.show_page(page, self._model.pages[page])
        self.panel.refresh()
        if page != before:
            self.page_changed.emit(page)

    def choose(self, page: int, word: int) -> None:
        self.show_page(page)
        self.canvas.set_current(word)
        self.panel.show_word(page, word)

    def refresh(self) -> None:
        r, pages = self._recognition, self._model.pages
        if not r.active:
            self._started = False
        self._bar.setVisible(r.running)
        self._stop.setVisible(r.running)
        self._bar.setRange(0, max(1, r.total))
        self._bar.setValue(r.total - len(r.queue))
        found = len(r.found(pages))
        if r.running:
            text = self.tr("Seite {0} von {1} wird erkannt …")
            self._status.setText(text.format(r.total - len(r.queue) + 1, r.total))
        elif found > 1:
            self._status.setText(self.tr("Text auf {0} Seiten erkannt").format(found))
        else:
            self._status.setText(self.tr("Text auf 1 Seite erkannt") if found else "")
        self.apply.setEnabled(not r.running and found > 0)
        self._discard.setEnabled(r.active)
        self.canvas.viewport().update()
        self.panel.refresh()
        if not r.running and not self._started and r.results:
            self._started = True
            if doubts := r.doubts(pages):
                self.choose(*doubts[0])

    def _upright(self) -> None:
        result = self.canvas.result
        if result and result.turn:
            self.upright_wanted.emit(self.page, result.turn)

    def release(self) -> None:
        self._recognition.clear()
        self.canvas.release()
