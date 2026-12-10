"""Replace many hits at once: every one is listed, can be looked at, and can be left out."""

from __future__ import annotations

import html

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QTextDocument
from PySide6.QtWidgets import (
    QCheckBox,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from . import theme
from .components import label
from .dialogs import _Form, tr
from .document_view import DocumentView

CHUNK = 16  # pages per request
ROLE = Qt.ItemDataRole.UserRole
MAX_HITS = 5000


def _tail(text: str, room: int = 30) -> str:
    """The last words of a text."""
    return text if len(text) <= room else "… " + text[-room:].partition(" ")[2]


def _head(text: str, room: int = 30) -> str:
    return text if len(text) <= room else text[:room].rpartition(" ")[0] + " …"


class _Rich(QStyledItemDelegate):
    """Draws HTML beside the check box."""

    def _document(self, index, width: float) -> QTextDocument:
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setDefaultFont(self.parent().font())
        doc.setHtml(index.data(ROLE + 1))
        doc.setTextWidth(width)
        return doc

    def paint(self, painter, option, index) -> None:
        option = QStyleOptionViewItem(option)
        self.initStyleOption(option, index)
        option.text = ""
        style = option.widget.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
        area = style.subElementRect(
            QStyle.SubElement.SE_ItemViewItemText, option, option.widget
        ).adjusted(6, 0, 0, 0)
        doc = self._document(index, area.width())
        painter.save()
        painter.setClipRect(area)
        painter.translate(area.x(), area.y() + max(0, (area.height() - doc.size().height()) / 2))
        doc.drawContents(painter)
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        width = max(200, self.parent().viewport().width() - 44)
        return QSize(width, round(self._document(index, width).size().height()) + 14)


class HitView(QWidget):
    """The line of a hit on its page, as it would look afterwards."""

    def __init__(self, view: DocumentView):
        super().__init__()
        self._view = view
        self._group = f"hit:{id(self)}"
        self._picture: QPixmap | None = None
        self._text = ""
        self.setMinimumHeight(130)
        self.setAccessibleName(tr("Vorschau"))

    def release(self) -> None:
        self._view._worker.cancel(self._group)

    def show_hit(self, page: int, hit: dict, args: dict | None) -> None:
        """``args`` of a replacement to preview; None shows the page as it is."""
        worker, canvas = self._view._worker, self._view.canvas
        worker.cancel(self._group)
        m = canvas.to_display(page)
        x0, y0, x1, y1 = m.apply_rect(tuple(hit["rects"][0]))
        info = self._view.model.pages[page]
        dpr = self.devicePixelRatioF()
        # Large enough to read, with the whole width of the page if that fits.
        scale = max(self.width() / info["w"], 1.15) * dpr
        w, h = round(self.width() * dpr), round(self.height() * dpr)
        left = max(0, min((x0 + x1) / 2 * scale - w / 2, info["w"] * scale - w))
        top = max(0, min((y0 + y1) / 2 * scale - h / 2, info["h"] * scale - h))
        clip = [round(left), round(top), round(left) + w, round(top) + h]
        request = {"session": self._view.session, "page": page, "scale": scale, "clip": clip}
        op = "render"
        if args is not None:
            op, request["action"], request["args"] = "preview", "replace", args

        def ready(made: dict, data) -> None:
            img = QImage(data, made["w"], made["h"], made["stride"], QImage.Format.Format_RGB888)
            self._picture = QPixmap.fromImage(img)
            self._picture.setDevicePixelRatio(dpr)
            self._text = ""
            self.update()

        def failed(_code: str, message: str) -> None:
            self._text = message
            self.update()
            if args is not None:
                self.show_hit(page, hit, None)
                self._text = message

        def plain(made: dict, data) -> None:
            text = self._text
            ready(made, data)
            self._text = text

        worker.request(op, request, ready if args is not None else plain, failed,
                       priority=2, group=self._group)  # fmt: skip

    def paintEvent(self, _event) -> None:
        t, p = theme.tokens(), QPainter(self)
        p.fillRect(self.rect(), QColor("#ffffff"))
        if self._picture:
            p.drawPixmap(0, 0, self._picture)
        if self._text:
            metrics = self.fontMetrics()
            bar = QRectF(0, self.height() - 2 * metrics.height(), self.width(),
                         2 * metrics.height())  # fmt: skip
            p.fillRect(bar, QColor(t.panel))
            p.setPen(QColor(t.error))
            flags = Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap
            p.drawText(bar.adjusted(8, 0, -8, 0), flags, self._text)
        p.setPen(QColor(t.border_control))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))


class ReplaceDialog(_Form):
    """Finds all hits itself; ``replaced`` counts what was changed."""

    def __init__(self, view: DocumentView, query: str, replacement: str, case: bool, words: bool):
        super().__init__(view, tr("Alle ersetzen"), tr("Ersetzen"))
        self._view, self._query = view, query
        self._case, self._words = case, words
        self._group = f"replace:{id(self)}"
        self._busy = False
        self.replaced = 0
        self.resize(720, 640)
        self.field = self.row(tr("Ersetzen durch:"), QLineEdit(replacement))
        self.font_ok = QCheckBox(tr("Fehlende Zeichen mit passender Schrift ergänzen"))
        self.form.addRow("", self.font_ok)
        self.state = label(tr("Suche …"), "secondary")
        self.state.setWordWrap(True)
        self.all = QCheckBox(tr("Alle auswählen"))
        self.all.setChecked(True)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Treffer"))
        self.list.setItemDelegate(_Rich(self.list))
        self.list.setObjectName("doubts")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.preview = HitView(view)
        box = self.layout()
        for n, widget in enumerate((self.state, self.all, self.list, self.preview)):
            box.insertWidget(1 + n, widget, int(widget is self.list))
        self._typing = QTimer(self, singleShot=True, interval=300)
        self._typing.timeout.connect(self._refresh)
        self.field.textChanged.connect(lambda _t: self._typing.start())
        self.font_ok.toggled.connect(lambda _on: self._refresh())
        self.list.currentRowChanged.connect(lambda _n: self._show_preview())
        self.list.itemChanged.connect(lambda _i: self._count())
        self.all.clicked.connect(self._check_all)
        view.failed.connect(self._failed)
        self.ok.setEnabled(False)
        self._find(0)

    # ------------------------------------------------------------ finding
    def _find(self, first: int) -> None:
        count = self._view.canvas.page_count
        if first >= count or self.list.count() >= MAX_HITS:
            self._found_all()
            return

        def found(result: list, _payload) -> None:
            for page, hits in result:
                for n, hit in enumerate(hits):
                    self._add(page, n, hit)
            self.state.setText(tr("{0} Treffer …").format(self.list.count()))
            self._find(first + CHUNK)

        self._view._worker.request(
            "hits",
            {"session": self._view.session, "query": self._query, "case": self._case,
             "words": self._words, "pages": list(range(first, min(first + CHUNK, count)))},
            found, lambda _code, text: self.show_error(text), priority=3, group=self._group,
        )  # fmt: skip

    def _add(self, page: int, n: int, hit: dict) -> None:
        item = QListWidgetItem()
        item.setFlags(
            Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable
        )  # fmt: skip
        item.setCheckState(Qt.CheckState.Checked)
        item.setData(ROLE, {"page": page, "n": n, "hit": hit, "problem": ""})
        item.setData(ROLE + 1, self._html(item))
        self.list.blockSignals(True)
        self.list.addItem(item)
        self.list.blockSignals(False)

    def _found_all(self) -> None:
        self._count()
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            self.all.hide()

    # ------------------------------------------------------------ showing
    def _html(self, item: QListWidgetItem) -> str:
        data, t = item.data(ROLE), theme.tokens()
        hit, new = data["hit"], self.field.text()
        old = " ".join(hit["text"].split())
        text = (
            f"<span style='color:{t.text}'>{html.escape(_tail(hit['before']))}"
            f"<s style='color:{t.error}'>{html.escape(old)}</s>"
            f"<b style='color:{t.success}'>{html.escape(new)}</b>"
            f"{html.escape(_head(hit['after']))}</span>"
        )
        small = f"<span style='color:{t.text_secondary}'>{tr('Seite {0}').format(data['page'] + 1)}"
        if data["problem"]:
            small += f"</span> · <span style='color:{t.error}'>{html.escape(data['problem'])}"
        text = f"{text}<br><small>{small}</span></small>"
        item.setToolTip(data["problem"])
        return text

    def _items(self) -> list[QListWidgetItem]:
        return [self.list.item(i) for i in range(self.list.count())]

    def _refresh(self) -> None:
        self.list.blockSignals(True)
        for item in self._items():
            item.setData(ROLE + 1, self._html(item))
        self.list.blockSignals(False)
        self.list.viewport().update()
        self._show_preview()

    def _args(self, hits: list[dict]) -> dict:
        return {
            "hits": [{k: h[k] for k in ("x", "y", "text")} for h in hits],
            "replacement": self.field.text(), "substitute": self.font_ok.isChecked(),
        }  # fmt: skip

    def _show_preview(self) -> None:
        item = self.list.currentItem()
        if item and not self._busy:
            data = item.data(ROLE)
            self.preview.show_hit(data["page"], data["hit"], self._args([data["hit"]]))

    def _check_all(self, on: bool) -> None:
        self.list.blockSignals(True)
        for item in self._items():
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self.list.viewport().update()
        self._count()

    def _chosen(self) -> list[QListWidgetItem]:
        return [i for i in self._items() if i.checkState() == Qt.CheckState.Checked]

    def _count(self) -> None:
        total, chosen = self.list.count(), len(self._chosen())
        if not total and not self.replaced:
            self.state.setText(tr("Keine Treffer"))
        elif not self.replaced:
            self.state.setText(tr("{0} Treffer").format(total))
        self.all.setChecked(chosen == total > 0)
        self.ok.setText(tr("{0} ersetzen").format(chosen) if chosen else tr("Ersetzen"))
        self.ok.setEnabled(chosen > 0 and not self._busy)

    # ------------------------------------------------------------ replacing
    def accept(self) -> None:
        chosen = self._chosen()
        if self._busy or not chosen or self._view.busy:
            return
        self._typing.stop()
        pages: dict[int, list[QListWidgetItem]] = {}
        for item in chosen:
            pages.setdefault(item.data(ROLE)["page"], []).append(item)
        args = {"pages": [], "replacement": self.field.text(),
                "substitute": self.font_ok.isChecked()}  # fmt: skip
        for page, items in pages.items():
            hits = self._args([i.data(ROLE)["hit"] for i in items])["hits"]
            args["pages"].append([page, hits])
        self.error.hide()
        self._busy = True
        self.ok.setEnabled(False)
        self.state.setText(tr("Wird ersetzt …"))
        self._view.change(
            "replace",
            then=lambda r: self._done(list(pages.values()), r["answers"]),
            progress=lambda n: self.state.setText(
                tr("Wird ersetzt … {0} von {1}").format(n, len(chosen))
            ),
            **args,
        )
        if not self._view.busy:  # not started, e.g. because the document is protected
            self._busy = False
            self._count()

    def _failed(self, _code: str, message: str) -> None:
        if self._busy:
            self._busy = False
            self.show_error(message)
            self._count()

    def _done(self, pages: list[list[QListWidgetItem]], answers: list[list[dict]]) -> None:
        self._busy = False
        problems = fonts = 0
        for page in answers:
            for answer in page:
                if "how" in answer:
                    self.replaced += 1
                else:
                    problems += 1
                    fonts += answer["code"] == "font"
        if not problems:
            super().accept()
            return
        self.state.setText(
            tr("{0} ersetzt, {1} nicht möglich. Die übrigen stehen in der Liste.").format(
                self.replaced, problems
            )
            + (tr(" Einigen fehlen Zeichen in der Schrift.") if fonts else "")
        )
        # Positions have changed: look for what is left, and tell why.
        reasons: dict[int, list[str]] = {}
        for items, page in zip(pages, answers, strict=True):
            at = items[0].data(ROLE)["page"]
            reasons[at] = [a["problem"] for a in page if "problem" in a]
        self._view._worker.cancel(self._group)
        self.list.clear()
        self._left = [(p, r) for p, r in reasons.items() if r]
        self._find_left()

    def _find_left(self) -> None:
        if not self._left:
            self._found_all()
            return
        page, reasons = self._left.pop(0)

        def found(result: list, _payload) -> None:
            for at, hits in result:
                for n, hit in enumerate(hits):
                    self._add(at, n, hit)
                    item = self.list.item(self.list.count() - 1)
                    item.setCheckState(Qt.CheckState.Unchecked)
                    data = item.data(ROLE)
                    data["problem"] = reasons[n] if len(reasons) == len(hits) else reasons[0]
                    item.setData(ROLE, data)
                    item.setData(ROLE + 1, self._html(item))
            self._find_left()

        self._view._worker.request(
            "hits",
            {"session": self._view.session, "query": self._query, "case": self._case,
             "words": self._words, "pages": [page]},
            found, lambda _code, text: self.show_error(text), priority=3, group=self._group,
        )  # fmt: skip

    def reject(self) -> None:
        if not self._busy:  # a change that runs cannot be called back, but undone
            super().reject()

    def done(self, code: int) -> None:
        self._view._worker.cancel(self._group)
        self.preview.release()
        self._view.failed.disconnect(self._failed)
        super().done(code)
