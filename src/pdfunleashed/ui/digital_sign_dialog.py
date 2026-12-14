"""Signing with a certificate: who signs, why and where, and whether it shows on the page."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QDate, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.infrastructure.storage import identity

from . import theme
from .components import label
from .dialogs import _Form


def tr(text: str) -> str:
    return QCoreApplication.translate("DigitalSign", text)


def _date(iso: str) -> str:
    return QDate.fromString(iso, Qt.DateFormat.ISODate).toString("dd.MM.yyyy")


class DigitalSignDialog(_Form):
    """Shows the stored certificate, or asks for a name to make one."""

    def __init__(self, parent: QWidget, folder: Path, settings):
        super().__init__(parent, tr("Digital unterschreiben"), tr("Unterschreiben"))
        self.setMinimumWidth(520)
        self._folder, self._settings = folder, settings
        self.info: dict = {}
        stored = settings["signing"]

        # Who signs: the certificate there is, or what is needed for a new one.
        self.page = 0  # 0: the stored certificate is shown, 1: the fields for a new one
        known = QWidget()
        row = QHBoxLayout(known)
        row.setContentsMargins(0, 0, 0, 0)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.name_shown = label("")
        bold = self.name_shown.font()
        bold.setBold(True)
        self.name_shown.setFont(bold)
        self.detail = label("", "secondary")
        text.addWidget(self.name_shown)
        text.addWidget(self.detail)
        row.addLayout(text, 1)
        self.change = QPushButton(tr("Ändern …"))
        menu = QMenu(self.change)
        menu.addAction(tr("Neues eigenes Zertifikat"), self._new)
        menu.addAction(tr("Zertifikatdatei verwenden …"), self._from_file)
        menu.addSeparator()
        menu.addAction(tr("Zertifikat löschen …"), self._remove)
        self.change.setMenu(menu)
        row.addWidget(self.change, 0, Qt.AlignmentFlag.AlignTop)
        fresh = QWidget()
        column = QVBoxLayout(fresh)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(theme.SPACE_S)
        self.name, self.organisation, self.email = QLineEdit(), QLineEdit(), QLineEdit()
        for field, hint in ((self.name, tr("Vor- und Nachname")),
                            (self.organisation, tr("Firma (freiwillig)")),
                            (self.email, tr("E-Mail (freiwillig)"))):  # fmt: skip
            field.setPlaceholderText(hint)
            field.setAccessibleName(hint)
            field.setMinimumHeight(theme.CONTROL_HEIGHT)
            column.addWidget(field)
        use_file = QPushButton(tr("Oder eine Zertifikatdatei verwenden …"))
        use_file.setFlat(True)
        use_file.clicked.connect(self._from_file)
        column.addWidget(use_file, 0, Qt.AlignmentFlag.AlignLeft)
        who = QWidget()
        both = QVBoxLayout(who)
        both.setContentsMargins(0, 0, 0, 0)
        both.addWidget(known)
        both.addWidget(fresh)
        self._pages = (known, fresh)
        self.form.addRow(tr("Unterschreiben als:"), who)

        self.reason = self.row(tr("Grund:"), QLineEdit(stored.get("reason", "")))
        self.reason.setPlaceholderText(tr("freiwillig, z. B. Einverstanden"))
        self.place = self.row(tr("Ort:"), QLineEdit(stored.get("place", "")))
        self.place.setPlaceholderText(tr("freiwillig"))
        self.visible = QCheckBox(tr("Vermerk auf der Seite zeigen"))
        self.visible.setChecked(stored.get("visible", True))
        self.form.addRow("", self.visible)
        note = label(
            tr(
                "Die Unterschrift zeigt, wer unterschrieben hat, und macht jede spätere Änderung "
                "sichtbar. Sie ist keine qualifizierte elektronische Signatur: Wo das Gesetz die "
                "Schriftform verlangt, etwa bei einer Bürgschaft, braucht es eine eigenhändige "
                "Unterschrift oder einen anerkannten Anbieter."
            ),
            "secondary",
        )
        note.setWordWrap(True)
        self.layout().insertWidget(1, note)  # below the form: wraps to its true height
        self._show()

    # ------------------------------------------------------------ the certificate
    def _show(self) -> None:
        certs = identity.chain(self._folder)
        self.info = identity.describe(certs[0]) if certs else {}
        self._page(0 if self.info else 1)
        if not self.info:
            return
        self.name_shown.setText(self.info["name"])
        who = (tr("Eigenes Zertifikat") if self.info["self_signed"]
               else tr("Ausgestellt von {0}").format(self.info["issuer"]))  # fmt: skip
        if self.info["expired"]:
            when = tr("abgelaufen am {0}").format(_date(self.info["until"]))
        else:
            when = tr("gültig bis {0}").format(_date(self.info["until"]))
        first = " · ".join(p for p in (self.info["organisation"], who) if p)
        self.detail.setText(f"{first}\n{when}")
        self.error.hide()

    def _page(self, index: int) -> None:
        """Show who signs, or the fields for a new certificate; only as tall as what is shown."""
        self.page = index
        for n, widget in enumerate(self._pages):
            widget.setVisible(n == index)
        self.ok.setDefault(True)  # also when the focus was on a button that is now hidden
        if self.isVisible():  # before it is shown, the layout finds its own size
            QTimer.singleShot(0, self._fit)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self._fit)
        (self.name if self.page == 1 else self.ok).setFocus()

    def _fit(self) -> None:
        """Tall enough for every line: with wrapped text Qt does not grow the window itself."""
        self.layout().activate()
        tall = self.layout().totalHeightForWidth(self.width())
        if tall > self.height():
            self.resize(self.width(), tall)

    def _new(self) -> None:
        self.info = {}
        self._page(1)
        self.name.setFocus()
        self.ok.setDefault(True)  # the focus left the main button: it stays the default

    def _from_file(self) -> None:
        name, _ = QFileDialog.getOpenFileName(
            self, tr("Zertifikatdatei wählen"), "", tr("Zertifikate (*.pfx *.p12)")
        )
        if not name:
            return
        password, ok = QInputDialog.getText(
            self, tr("Zertifikatdatei"), tr("Passwort der Zertifikatdatei:"),
            QLineEdit.EchoMode.Password,
        )  # fmt: skip
        if not ok:
            return
        try:
            identity.take(self._folder, Path(name).read_bytes(), password)
        except OSError:
            self.show_error(tr("Die Datei konnte nicht gelesen werden."))
            return
        except identity.IdentityError as exc:
            self.show_error({
                "wrong_password": tr("Das Passwort ist nicht korrekt."),
                "key_type": tr("Diese Art von Schlüssel wird nicht unterstützt."),
            }.get(exc.code, tr("Die Datei enthält kein Zertifikat mit Schlüssel.")))  # fmt: skip
            return
        self._show()

    def _remove(self) -> None:
        sure = QMessageBox.question(
            self, tr("Zertifikat löschen"),
            tr("Das Zertifikat und sein Schlüssel werden gelöscht. Damit unterschriebene PDFs "
               "bleiben gültig."),
        )  # fmt: skip
        if sure == QMessageBox.StandardButton.Yes:
            identity.remove(self._folder)
            self._show()

    # ------------------------------------------------------------ done
    def accept(self) -> None:
        if self.page == 1:
            if not self.name.text().strip():
                self.show_error(tr("Bitte den Namen angeben."))
                self.name.setFocus()
                return
            try:
                identity.create(
                    self._folder, self.name.text(), self.organisation.text(), self.email.text()
                )
            except OSError, ValueError:
                self.show_error(tr("Das Zertifikat konnte nicht angelegt werden."))
                return
            self._show()
        if self.info.get("expired"):
            self.show_error(tr("Dieses Zertifikat ist abgelaufen. Bitte ein anderes wählen."))
            return
        self._settings["signing"] = self.values()
        super().accept()

    def values(self) -> dict:
        return {
            "reason": self.reason.text().strip(),
            "place": self.place.text().strip(),
            "visible": self.visible.isChecked(),
        }
