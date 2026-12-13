"""Where a link leads, shown while the mouse rests on it."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import QLabel, QToolTip

from . import theme
from .components import plain

WIDTH, HEIGHT = 460, 220
DELAY_MS = 450


class LinkPeek(QLabel):
    def __init__(self, canvas, worker, session: str):
        super().__init__(canvas, Qt.WindowType.ToolTip)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAccessibleName(self.tr("Vorschau des Linkziels"))
        self._canvas, self._worker, self._session = canvas, worker, session
        self._group = f"peek:{session}"
        self._link: dict | None = None
        self._timer = QTimer(self, singleShot=True, interval=DELAY_MS)
        self._timer.timeout.connect(self._look)

    def point_at(self, link: dict | None) -> None:
        if link is not self._link:
            self.forget()
            self._link = link
            if link:
                self._timer.start()

    def forget(self) -> None:
        if self._link is not None:
            self._link = None
            self._timer.stop()
            self._worker.cancel(self._group)
            self.hide()

    def _look(self) -> None:
        link = self._link
        if link is None:
            return
        if "page" not in link:
            if uri := link.get("uri"):
                QToolTip.showText(QCursor.pos(), plain(uri), self._canvas)
            return
        page = link["page"]
        if not 0 <= page < self._canvas.page_count:
            return
        w, h = self._canvas.page_size(page)
        dpr = self._canvas.devicePixelRatioF()
        scale = WIDTH * dpr / w
        high = min(h * scale, HEIGHT * dpr)
        top = max(0.0, min(link.get("y", 0.0) * scale - 12 * dpr, h * scale - high))
        clip = [0, int(top), int(w * scale), int(top + high)]

        def ready(info: dict, data) -> None:
            if self._link is link:
                img = QImage(
                    data, info["w"], info["h"], info["stride"], QImage.Format.Format_RGB888
                )
                pixmap = QPixmap.fromImage(img)
                pixmap.setDevicePixelRatio(dpr)
                self._show(pixmap)

        self._worker.request(
            "render",
            {"session": self._session, "page": page, "scale": scale, "clip": clip, "once": True},
            ready,
            lambda *_: None,
            priority=2,
            group=self._group,
        )

    def _show(self, pixmap: QPixmap) -> None:
        self.setPixmap(pixmap)
        self.setStyleSheet(f"border: 1px solid {theme.tokens().border_control};")
        self.adjustSize()
        mouse = QCursor.pos()
        place = mouse + QPoint(12, 20)
        screen = QGuiApplication.screenAt(mouse) or self._canvas.screen()
        area = screen.availableGeometry()
        if place.x() + self.width() > area.right():
            place.setX(area.right() - self.width())
        if place.y() + self.height() > area.bottom():
            place.setY(mouse.y() - self.height() - 12)
        self.move(place)
        self.show()
