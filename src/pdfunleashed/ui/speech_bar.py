"""Reading aloud: what is said is marked on the page."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QWidget

from pdfunleashed.domain import speech
from pdfunleashed.infrastructure.speech import windows

from . import theme
from .components import IconButton
from .document_view import DocumentView
from .icons import icon

SPEEDS = ((-4, "Langsam"), (0, "Normal"), (3, "Zügig"), (6, "Schnell"))


class SpeechBar(QWidget):
    stopped = Signal()
    problem = Signal(str)

    def __init__(self, settings, make: Callable[[], windows.Speaker] = windows.Speaker):
        super().__init__()
        self._settings, self._make = settings, make
        self._speaker: windows.Speaker | None = None
        self._view: DocumentView | None = None
        self._page, self._start, self._read = 0, 0, False
        self._text, self._places = "", []
        self._said = False  # whether there was anything to say
        self.setObjectName("toolRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._what = QLabel()
        self._pause = IconButton(icon_=icon("pause"), label=self.tr("Anhalten"))
        self._pause.clicked.connect(self.toggle)
        close = IconButton(icon_=icon("x"), label=self.tr("Vorlesen beenden"))
        close.clicked.connect(self.stop)
        self.speed = QComboBox()
        self.speed.setAccessibleName(self.tr("Geschwindigkeit"))
        for rate, name in SPEEDS:
            self.speed.addItem(self.tr(name), rate)
        self.speed.setCurrentIndex(max(0, self.speed.findData(settings["rate"])))
        self.speed.currentIndexChanged.connect(self._set_speed)
        self.voice = QComboBox()
        self.voice.setAccessibleName(self.tr("Stimme"))
        self.voice.activated.connect(self._pick_voice)
        row = QHBoxLayout(self)
        row.setContentsMargins(theme.SPACE_M, theme.SPACE_XS, theme.SPACE_S, theme.SPACE_XS)
        row.setSpacing(theme.SPACE_S)
        sign = QLabel()
        sign.setPixmap(icon("volume-2", "accent").pixmap(18, 18))
        for w in (sign, self._pause, self._what):
            row.addWidget(w)
        row.addStretch()
        for w in (self.voice, self.speed, close):
            row.addWidget(w)
        self._timer = QTimer(self, interval=60)
        self._timer.timeout.connect(self._tick)
        self._paused = False
        self.hide()

    @property
    def active(self) -> bool:
        return self._view is not None

    # ------------------------------------------------------------ start and stop
    def start(self, view: DocumentView) -> None:
        self.stop()
        try:
            if not self.voice.count():
                for v in windows.voices():
                    self.voice.addItem(v.name, v)
            if not self.voice.count():
                raise windows.SpeechError
            self._speaker = self._make()
        except windows.SpeechError, OSError:
            self.problem.emit(self.tr("Auf diesem Computer ist keine Stimme eingerichtet."))
            return
        canvas = view.canvas
        self._view = view
        self._page, self._start = canvas.reading_start()
        self._read, self._said, self._paused = False, False, False
        self._speaker.set_rate(self.speed.currentData())
        self._show_state()
        self.show()
        self._timer.start()
        self._tick()

    def stop(self) -> None:
        self._timer.stop()
        self.hide()
        if self._speaker:
            self._speaker.close()
            self._speaker = None
        if view := self._view:
            self._view = None
            view.canvas.set_spoken(None)
            self.stopped.emit()

    def toggle(self) -> None:
        if not self._speaker:
            return
        self._paused = not self._paused
        self._speaker.pause() if self._paused else self._speaker.resume()
        self._show_state()

    def _show_state(self) -> None:
        self._pause.setIcon(icon("play" if self._paused else "pause"))
        name = self.tr("Weiterlesen") if self._paused else self.tr("Anhalten")
        self._pause.setToolTip(name)
        self._pause.setAccessibleName(name)
        text = self.tr("Angehalten auf Seite {0}") if self._paused else self.tr("Liest Seite {0}")
        self._what.setText(text.format(self._page + 1))

    # ------------------------------------------------------------ voice
    def _set_speed(self) -> None:
        self._settings["rate"] = self.speed.currentData()
        if self._speaker:
            self._speaker.set_rate(self.speed.currentData())
            self._again()

    def _pick_voice(self) -> None:
        v = self.voice.currentData()
        self._settings["voices"] = {**self._settings["voices"], v.language: v.name}
        self._again()

    def _again(self) -> None:
        """From the word being said, with other settings."""
        if self._speaker and self._read and not self._paused:
            _over, at, _length = self._speaker.status()
            self._start = self._places[at] if at < len(self._places) else self._start
            self._read = False

    def _choose_voice(self, text: str) -> None:
        wanted = self.voice.currentData()
        code = speech.language(text)
        fitting = [v for i in range(self.voice.count())
                   if (v := self.voice.itemData(i)).language == code]  # fmt: skip
        liked = self._settings["voices"].get(code)
        if fitting:
            wanted = next(
                (v for v in fitting if v.name == liked),
                next((v for v in fitting if f"{code}CH" in v.id), fitting[0]),
            )
        for i in range(self.voice.count()):
            if self.voice.itemData(i) == wanted:
                self.voice.setCurrentIndex(i)
        self._speaker.set_voice(wanted)

    # ------------------------------------------------------------ going on
    def _tick(self) -> None:
        try:
            self._go_on()
        except windows.SpeechError:
            self.stop()
            self.problem.emit(self.tr("Das Vorlesen wurde unterbrochen."))

    def _go_on(self) -> None:
        view = self._view
        if self._page >= view.canvas.page_count:
            self._finish()
            return
        if not self._read:
            text = view.canvas.page_text(self._page)
            if text is None:
                view.canvas.read_page(self._page)
                return
            self._read = True
            self._text, self._places = speech.spoken(text.chars, self._start)
            if not any(c.isalnum() for c in self._text):
                self._next_page()
                return
            self._said = True
            self._choose_voice(self._text)
            self._speaker.speak(self._text)
            self._show_state()
            return
        over, at, length = self._speaker.status()
        if over:
            self._next_page()
        elif length and at + length <= len(self._places) and not self._paused:
            view.canvas.set_spoken((self._page, self._places[at], self._places[at + length - 1]))

    def _next_page(self) -> None:
        self._page, self._start, self._read = self._page + 1, 0, False

    def _finish(self) -> None:
        nothing = not self._said
        self.stop()
        if nothing:
            self.problem.emit(
                self.tr("Hier ist kein Text zum Vorlesen. Bei Scans zuerst den Text erkennen.")
            )
