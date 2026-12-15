"""Looks of what is selected or about to be drawn, and the bubble over selected text."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSpinBox,
    QToolButton,
    QWidget,
    QWidgetAction,
)

from . import theme
from .actions import ActionRegistry
from .canvas import PageCanvas
from .components import IconButton, on_top
from .edit_layer import SHAPES, EditLayer
from .page_editors import screen_font

PALETTE = (
    "#000000", "#526174", "#b0bdcd", "#ffffff", "#b42318", "#e8590c", "#f2b705", "#167a42",
    "#0d9488", "#0866d9", "#10306e", "#7c3aed",
)  # fmt: skip
MARKERS = ("#ffe066", "#b2f2bb", "#a5d8ff", "#fcc2d7", "#ffd8a8")
# The names of the fonts themselves; each is shown in its own letters.
FAMILIES = {"sans": "Sans", "serif": "Serif", "mono": "Mono", "p052": "P052", "c059": "C059",
            "bookman": "URW Bookman", "gothic": "URW Gothic"}  # fmt: skip


class ColourButton(QToolButton):
    """A colour swatch that opens a small palette."""

    picked = Signal(object)  # "#rrggbb" or None

    def __init__(self, label: str, colours=PALETTE, *, none: bool = False):
        super().__init__()
        self._label, self._colour = label, None
        self.setProperty("role", "text")
        self.setText(label)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setIconSize(QSize(theme.ICON_S, theme.ICON_S))
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(label)
        menu = QMenu(self)
        grid_widget = QWidget()
        grid = QGridLayout(grid_widget)
        grid.setContentsMargins(*[theme.SPACE_S] * 4)
        grid.setSpacing(theme.SPACE_XS)
        for i, colour in enumerate(colours):
            cell = QPushButton()
            cell.setIcon(swatch(colour))
            cell.setIconSize(QSize(22, 22))
            cell.setFixedSize(30, 30)
            cell.setProperty("role", "swatch")
            cell.setAccessibleName(colour)
            cell.setToolTip(colour)
            cell.clicked.connect(lambda _=False, c=colour: self._pick(c))
            grid.addWidget(cell, i // 4, i % 4)
        holder = QWidgetAction(menu)
        holder.setDefaultWidget(grid_widget)
        menu.addAction(holder)
        if none:
            menu.addAction(self.tr("Keine")).triggered.connect(lambda: self._pick(None))
        menu.addAction(self.tr("Weitere Farben …")).triggered.connect(self._more)
        self.setMenu(menu)

    def _pick(self, colour: str | None) -> None:
        self.menu().close()
        self.set_colour(colour)
        self.picked.emit(colour)

    def _more(self) -> None:
        start = QColor(self._colour or "#000000")
        colour = QColorDialog.getColor(start, self, self._label)
        if colour.isValid():
            self._pick(colour.name())

    def set_colour(self, colour: str | None) -> None:
        self._colour = colour
        self.setIcon(swatch(colour))


def swatch(colour: str | None) -> QIcon:
    pixmap = QPixmap(44, 44)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(theme.tokens().border_control), 2))
    p.setBrush(QColor(colour) if colour else Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(3, 3, 38, 38, 8, 8)
    if not colour:
        p.setPen(QPen(QColor(theme.tokens().error), 3))
        p.drawLine(8, 36, 36, 8)
    p.end()
    return QIcon(pixmap)


class Points(QDoubleSpinBox):
    """Shows 12 pt rather than 12.0 pt."""

    def __init__(self, **options):
        super().__init__(**options)
        self.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.setFixedWidth(64)

    def textFromValue(self, value: float) -> str:
        return self.locale().toString(value, "f", 0 if value == int(value) else 1)


class StyleBar(QWidget):
    """One row under the ribbon; it shows only what applies, and otherwise says what to do."""

    def __init__(self, layer: EditLayer, actions: ActionRegistry):
        super().__init__()
        self._layer, self._tab = layer, "start"
        self._loading = False
        self.setObjectName("toolRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedHeight(44)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(theme.SPACE_M, 0, theme.SPACE_S, 0)
        self._row.setSpacing(theme.SPACE_XS)
        self.hint = QLabel()
        self.hint.setProperty("role", "secondary")
        self._row.addWidget(self.hint)

        self.family = QComboBox()
        self.family.setAccessibleName(self.tr("Schrift"))
        self.family.setToolTip(self.tr("Schrift"))
        for key, name in FAMILIES.items():
            self.family.addItem(name, key)
            self.family.setItemData(
                self.family.count() - 1, QFont(screen_font(key)), Qt.ItemDataRole.FontRole
            )
        self.family.currentIndexChanged.connect(
            lambda _: self._set(family=self.family.currentData())
        )
        self.size = Points(minimum=4, maximum=400, decimals=1, suffix=" pt")
        self.size.setAccessibleName(self.tr("Schriftgrösse"))
        self.size.setToolTip(self.tr("Schriftgrösse"))
        self.size.setKeyboardTracking(False)
        self.size.valueChanged.connect(lambda v: self._set(size=v))
        self.bold = self._toggle("bold", self.tr("Fett"), lambda on: self._set(bold=on))
        self.italic = self._toggle("italic", self.tr("Kursiv"), lambda on: self._set(italic=on))
        self.aligns = {
            key: self._toggle(f"text-align-{name}", text, lambda on, key=key: self._align(on, key))
            for key, name, text in (
                ("left", "start", self.tr("Linksbündig")),
                ("center", "center", self.tr("Zentriert")),
                ("right", "end", self.tr("Rechtsbündig")),
            )
        }
        self.colour = self._colour(self.tr("Farbe"), "color")
        self.stroke = self._colour(self.tr("Linie"), "stroke")
        self.fill = self._colour(self.tr("Füllung"), "fill", none=True)
        self.mark = self._colour(self.tr("Markierfarbe"), "mark", MARKERS)
        self.width_ = Points(minimum=0.5, maximum=40, decimals=1, singleStep=0.5)
        self.width_.setSuffix(" pt")
        self.width_.setAccessibleName(self.tr("Linienstärke"))
        self.width_.setToolTip(self.tr("Linienstärke"))
        self.width_.setKeyboardTracking(False)
        self.width_.valueChanged.connect(lambda v: self._set(width=v))
        self.opacity = QSpinBox(minimum=5, maximum=100, singleStep=5, suffix=" %")
        self.opacity.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.opacity.setFixedWidth(64)
        self.opacity.setAccessibleName(self.tr("Deckkraft"))
        self.opacity.setToolTip(self.tr("Deckkraft"))
        self.opacity.setKeyboardTracking(False)
        self.opacity.valueChanged.connect(lambda v: self._set(opacity=v / 100))
        self._groups: dict[str, list[QWidget]] = {
            "text": [self.family, self.size, self.bold, self.italic, *self.aligns.values(),
                     self.colour],
            "shape": [self.stroke, self.width_], "fill": [self.fill],
            "opacity": [self.opacity], "mark": [self.mark],
        }  # fmt: skip
        for widgets in self._groups.values():
            for w in widgets:
                self._row.addWidget(w)
        self._row.addStretch()
        self.buttons = {
            n: IconButton(actions[n])
            for n in (
                "crop_image",
                "image_replace",
                "object_panel",
                "to_front",
                "to_back",
                "delete_object",
            )
            if n in actions.names()
        }
        for b in self.buttons.values():
            self._row.addWidget(b)
        layer.selection_changed.connect(self.refresh)
        self.refresh()

    def _toggle(self, icon_name: str, text: str, fn: Callable[[bool], None]) -> IconButton:
        from .icons import icon

        button = IconButton(icon_=icon(icon_name), label=text)
        button.setCheckable(True)
        button.clicked.connect(fn)
        return button

    def _colour(self, text: str, key: str, colours=PALETTE, *, none=False) -> ColourButton:
        button = ColourButton(text, colours, none=none)
        button.picked.connect(lambda c: self._set(**{key: c}))
        return button

    def _align(self, _on: bool, key: str) -> None:
        for name, button in self.aligns.items():
            button.setChecked(name == key)
        self._set(align=key)

    def _set(self, **values) -> None:
        if not self._loading:
            self._layer.set_style(**values)

    # ------------------------------------------------------------ what applies
    def set_tab(self, tab: str) -> None:
        self._tab = tab
        self.refresh()

    def refresh(self) -> None:
        tool = self._layer.tool
        self.setVisible(self._tab in ("edit", "comment", "protect") or tool == "ocr_area")
        layer, style = self._layer, dict(self._layer.style)
        tool, chosen = layer.tool, layer.selected()
        groups: set[str] = set()
        from .page_editors import BoxEditor

        typing = isinstance(layer.editor, BoxEditor)
        if typing:
            groups = {"text", "opacity"}
            style.update(layer.editor.style)
        elif chosen:
            for ref, data in chosen:
                kind = data.get("type") if ref.kind == "object" else ref.kind
                if kind == "text":
                    groups |= {"text", "opacity"}
                elif kind in ("rect", "ellipse"):
                    groups |= {"shape", "fill", "opacity"}
                elif kind in ("line", "arrow", "ink"):
                    groups |= {"shape", "opacity"}
                elif ref.kind == "object":
                    groups |= {"opacity"}
                elif ref.kind == "annot" and data["markup"]:
                    groups |= {"mark"}
            first = next((d for r, d in chosen if r.kind == "object"), {})
            style.update({k: first[k] for k in style if k in first})
        elif tool == "add_text":
            groups = {"text", "opacity"}
        elif tool in SHAPES or tool == "ink":
            groups = {"shape", "opacity"} | ({"fill"} if tool in ("rect", "ellipse") else set())
        elif self._tab == "comment" and not layer.active:
            groups = {"mark"}
        for name, widgets in self._groups.items():
            for w in widgets:
                w.setVisible(name in groups)
        for b in self.buttons.values():
            b.hide()
        if chosen and not typing:
            kinds = layer.selected_kinds()
            self.buttons["delete_object"].show()
            own = not kinds & {"annot", "picture"}
            self.buttons["to_front"].setVisible(own)
            self.buttons["to_back"].setVisible(own)
            self.buttons["object_panel"].setVisible(not kinds <= {"annot"})
            image = len(chosen) == 1 and bool(kinds & {"image", "picture"})
            self.buttons["image_replace"].setVisible(image)
            self.buttons["crop_image"].setVisible(image)
        self._load(style)
        self.hint.setText(self._hint(tool, bool(chosen), typing))
        self.hint.setVisible(bool(self.hint.text()))

    def _load(self, style: dict) -> None:
        self._loading = True
        self.family.setCurrentIndex(max(0, self.family.findData(style["family"])))
        self.size.setValue(style["size"])
        self.bold.setChecked(style["bold"])
        self.italic.setChecked(style["italic"])
        for name, button in self.aligns.items():
            button.setChecked(style["align"] == name)
        self.colour.set_colour(style["color"])
        self.stroke.set_colour(style["stroke"])
        self.fill.set_colour(style["fill"])
        self.mark.set_colour(style["mark"])
        self.width_.setValue(style["width"])
        self.opacity.setValue(round(style["opacity"] * 100))
        self._loading = False

    def _hint(self, tool: str, chosen: bool, typing: bool) -> str:
        if typing:
            return ""
        if self._layer.cropping:
            return self.tr("Am Rahmen ziehen, um das Bild zuzuschneiden. Esc beendet.")
        if chosen:
            count = len(self._layer.selected())
            return self.tr("{0} Objekte").format(count) if count > 1 else ""
        return {
            "edit": self.tr(
                "Auf Text oder Bilder klicken. Am Rand lässt sich ein Absatz verschieben."
            ),
            "add_text": self.tr("Klicken und lostippen, oder einen Rahmen aufziehen."),
            "add_image": self.tr("Klicken oder einen Rahmen aufziehen, dann ein Bild wählen."),
            "sign": self.tr("Klicken, wo die Unterschrift stehen soll."),
            "tick": self.tr("Auf die Kästchen klicken. Esc beendet."),
            "seal": self.tr(
                "Klicken oder ein Feld aufziehen, wo der Vermerk stehen soll. Esc bricht ab."
            ),
            "note": self.tr("Klicken, wo der Kommentar stehen soll."),
            "stamp": self.tr("Klicken, wo der Stempel «{0}» stehen soll.").format(
                self._layer.style["stamp"]
            ),
            "ink": self.tr("Mit gedrückter Maustaste zeichnen. Esc beendet."),
            "select": self.tr("Text auswählen, dann «Markieren» wählen.")
            if self._tab == "protect"
            else self.tr("Text mit der Maus auswählen, dann markieren."),
            "redact": self.tr(
                "Aufziehen, was entfernt werden soll. Auf eine Markierung klicken und "
                "Entf drücken hebt sie auf."
            ),
            "ocr_area": self.tr(
                "Ein Bild anklicken oder einen Rahmen um das ziehen, was erkannt werden soll."
            ),
            "hand": self.tr("Die Hand verschiebt die Ansicht."),
            "form_fields": self.tr(
                "Ein Feld aufziehen oder klicken. Felder verschieben, an den Ecken vergrössern; "
                "Doppelklick zeigt die Eigenschaften, Entf löscht."
            ),
        }.get(tool, self.tr("Mit gedrückter Maustaste aufziehen. Umschalt hält es regelmässig."))


class SelectionBubble(QFrame):
    """What can be done with selected text, right where it was selected."""

    def __init__(self, canvas: PageCanvas, actions: ActionRegistry):
        super().__init__(canvas.viewport())
        on_top(self)
        self._canvas = canvas
        self.setObjectName("bubble")
        row = QHBoxLayout(self)
        row.setContentsMargins(*[theme.SPACE_XS] * 4)
        row.setSpacing(2)
        for name in ("copy", "highlight", "underline", "strikeout"):
            button = IconButton(actions[name])
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            row.addWidget(button)
        self.hide()
        canvas.text_selected.connect(self._selected)
        canvas.selection_changed.connect(lambda on: self.hide() if not on else None)
        canvas.zoom_changed.connect(lambda _z: self.hide())
        for bar in (canvas.verticalScrollBar(), canvas.horizontalScrollBar()):
            bar.valueChanged.connect(lambda _v: self.hide())

    def _selected(self, on: bool) -> None:
        areas = self._canvas.selected_areas() if on else []
        if not areas:
            self.hide()
            return
        n, rects = areas[-1]
        x0, y0, x1, y1 = self._canvas.page_matrix(n).apply_rect(rects[-1])
        last, view = QRectF(x0, y0, x1 - x0, y1 - y0), self._canvas.viewport().rect()
        self.adjustSize()
        at = QPoint(round(last.center().x() - self.width() / 2), round(last.bottom()) + 8)
        if at.y() + self.height() > view.height():
            at.setY(round(last.top()) - 8 - self.height())
        at.setX(max(4, min(at.x(), view.width() - self.width() - 4)))
        self.move(at)
        self.show()
        self.raise_()


class AreaBubble(QFrame):
    """What can be done with a marked part of a page."""

    text_wanted = Signal()
    image_wanted = Signal()
    save_wanted = Signal()
    table_wanted = Signal()
    cut_wanted = Signal()

    def __init__(self, layer: EditLayer):
        super().__init__(layer.canvas.viewport())
        on_top(self)
        self._layer = layer
        self.setObjectName("bubble")
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(*[theme.SPACE_XS] * 4)
        self.row.setSpacing(2)
        for text, signal in (
            (self.tr("Text kopieren"), self.text_wanted),
            (self.tr("Bild kopieren"), self.image_wanted),
            (self.tr("Als Bild speichern …"), self.save_wanted),
            (self.tr("Als Tabelle …"), self.table_wanted),
            (self.tr("Ausschneiden …"), self.cut_wanted),
        ):
            self.add(text, signal.emit)
        self.hide()
        layer.area_changed.connect(self.place)
        layer.canvas.zoom_changed.connect(lambda _z: self.place())
        for bar in (layer.canvas.verticalScrollBar(), layer.canvas.horizontalScrollBar()):
            bar.valueChanged.connect(lambda _v: self.place())

    def add(self, text: str, fn: Callable[[], None]) -> None:
        button = QToolButton(text=text)
        button.setProperty("role", "text")
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(fn)
        self.row.addWidget(button)

    def place(self) -> None:
        if not self._layer.area:
            self.hide()
            return
        area, view = self._layer.area_rect(), self._layer.canvas.viewport().rect()
        self.adjustSize()
        y = round(area.bottom()) + 8
        if y + self.height() > view.height():
            y = max(4, round(area.top()) - 8 - self.height())
        x = round(area.center().x() - self.width() / 2)
        self.move(max(4, min(x, view.width() - self.width() - 4)), y)
        self.show()
        self.raise_()
