"""One or two sentences per command: what to expect from it. Shown in the tooltips."""

TIPS: dict[str, str] = {
    "open": "Öffnet eine oder mehrere PDF-Dateien. Jede erscheint in einem eigenen Tab.",
    "save": "Schreibt alle Änderungen in die geöffnete Datei.",
    "print": "Zeigt eine Vorschau und druckt alle oder ausgewählte Seiten.",
    "merge": "Fügt mehrere PDFs in gewünschter Reihenfolge zu einer neuen Datei zusammen. "
             "Die Originale bleiben unverändert.",
    "undo": "Nimmt die letzte Änderung zurück.",
    "redo": "Stellt die zuletzt zurückgenommene Änderung wieder her.",
    "find": "Sucht ein Wort im ganzen Dokument und springt von Treffer zu Treffer.",
    "replace": "Ersetzt ein Wort einzeln oder überall durch ein anderes, "
               "in der Schrift des Dokuments.",
    "select": "Der normale Mauszeiger: Text markieren und kopieren, Links anklicken.",
    "hand": "Verschiebt die Ansicht, indem man die Seite mit der Maus zieht.",
    "area": "Zieht einen Rahmen um einen Teil der Seite. Dessen Text oder Bild lässt sich "
            "danach kopieren oder als Tabelle übernehmen.",
    "edit_tool": "Ein Klick auf Text öffnet den ganzen Absatz zum Umschreiben. Am Rand lassen "
                 "sich Absätze verschieben. Ein Rahmen um mehrere Absätze schreibt sie neu.",
    "add_text": "Setzt neuen Text an eine beliebige Stelle: klicken und tippen.",
    "add_image": "Wählt ein Bild von der Festplatte und setzt es auf die Seite.",
    "sign": "Setzt Ihre gezeichnete Unterschrift auf die Seite. "
            "Das ist keine digitale Signatur mit Zertifikat.",
    "tick": "Setzt mit einem Klick ein Häkchen oder Kreuz, auch in Formulare auf Papier.",
    "rect": "Zieht ein Rechteck auf. Mit gedrückter Shift-Taste wird es ein Quadrat.",
    "ellipse": "Zieht eine Ellipse auf. Mit gedrückter Shift-Taste wird es ein Kreis.",
    "line": "Zieht eine gerade Linie. Mit gedrückter Shift-Taste in Schritten von 45°.",
    "arrow": "Zieht einen Pfeil, der auf etwas zeigt.",
    "ink": "Zeichnet freihändig mit Maus oder Stift auf die Seite.",
    "note": "Setzt eine Notiz auf die Seite. Andere sehen sie in jedem PDF-Programm.",
    "stamp": "Setzt einen Stempel wie «Genehmigt» oder «Entwurf» auf die Seite.",
    "highlight": "Markiert Text wie mit dem Leuchtstift: zuerst Text auswählen, dann klicken.",
    "underline": "Unterstreicht den ausgewählten Text als Kommentar. Der Text selbst bleibt gleich.",
    "interleave": "Für Scanner, die nur eine Seite scannen: zuerst alle Vorderseiten, dann alle "
                  "Rückseiten. Danach folgt jede Rückseite ihrer Vorderseite.",
    "strikeout": "Streicht den ausgewählten Text als Kommentar durch. Gelöscht wird er nicht.",
    "comments": "Zeigt links eine Liste aller Kommentare. Ein Klick springt zur Stelle.",
    "zoom_in": "Zeigt die Seite grösser.",
    "zoom_out": "Zeigt die Seite kleiner.",
    "zoom_100": "Zeigt die Seite so gross wie auf Papier.",
    "fit_page": "Zeigt immer eine ganze Seite, passend zum Fenster.",
    "fit_width": "Zeigt die Seite so breit wie das Fenster.",
    "continuous": "Alle Seiten untereinander zum Durchscrollen, oder immer nur eine.",
    "sidebar": "Blendet links Seiten, Lesezeichen, Kommentare und Anhänge ein oder aus.",
    "fullscreen": "Nutzt den ganzen Bildschirm. F11 beendet es wieder.",
    "spread": "Zeigt zwei Seiten nebeneinander wie in einem Buch, auf Wunsch mit Titelblatt.",
    "colours": "Färbt die Seiten zum angenehmeren Lesen, etwa dunkel oder sepia. "
               "Die Datei bleibt unverändert.",
    "present": "Zeigt Seite um Seite bildschirmfüllend. Esc beendet die Präsentation.",
    "read_aloud": "Liest das Dokument mit einer Stimme von Windows vor, ohne Internet.",
    "rotate_left": "Dreht die ausgewählten Seiten um 90° nach links.",
    "rotate_right": "Dreht die ausgewählten Seiten um 90° nach rechts.",
    "turn": "Dreht um einen beliebigen Winkel, auch um ein halbes Grad. "
            "Richtet schiefe Scans auf Wunsch automatisch gerade.",
    "duplicate": "Fügt hinter den ausgewählten Seiten eine Kopie davon ein.",
    "delete_pages": "Entfernt die ausgewählten Seiten aus dem Dokument.",
    "pages_earlier": "Rückt die ausgewählten Seiten um einen Platz nach vorne. "
                     "Einfacher geht es durch Ziehen mit der Maus.",
    "pages_later": "Rückt die ausgewählten Seiten um einen Platz nach hinten. "
                   "Einfacher geht es durch Ziehen mit der Maus.",
    "insert_pages": "Fügt leere Seiten, Seiten eines anderen PDFs oder Bilder ein.",
    "page_text": "Druckt Seitenzahlen, Kopf- und Fusszeilen, ein Wasserzeichen oder "
                 "Bates-Nummern auf die Seiten.",
    "crop": "Blendet die Ränder der Seiten aus. Der abgeschnittene Inhalt bleibt in der "
            "Datei erhalten.",
    "page_size": "Bringt die Seiten auf ein anderes Format, zum Beispiel A4.",
    "export": "Speichert Seiten als Bilder, Text, Word-Dokument oder eigenes PDF.",
    "split": "Teilt das Dokument in mehrere Dateien, etwa nach Seitenzahl oder Lesezeichen.",
    "ocr_all": "Liest den Text aus Scans und Fotos, damit er sich suchen, kopieren und "
               "vorlesen lässt. Alles geschieht auf diesem Computer.",
    "ocr_page": "Erkennt den Text nur auf der Seite, die gerade zu sehen ist.",
    "ocr_area": "Erkennt nur den Text in einem Rahmen, den Sie aufziehen. "
                "Ein Klick auf ein Bild nimmt das ganze Bild.",
    "ocr_remove": "Entfernt den erkannten Text wieder. Das Bild der Seite bleibt gleich.",
    "clean_scan": "Richtet schiefe Scans gerade und macht grauen Hintergrund weiss.",
    "redact": "Markiert Stellen, die unleserlich werden sollen. Entfernt wird noch nichts, "
              "erst «Schwärzen» tut das.",
    "redact_find": "Findet Wörter, Telefonnummern, E-Mail-Adressen und Ähnliches und "
                   "markiert sie zum Schwärzen.",
    "redact_apply": "Entfernt alles Markierte aus einer neuen Datei. Dort lässt es sich nicht "
                    "zurückholen, bitte das Ergebnis prüfen.",
    "protect": "Speichert eine Kopie, die sich nur mit Passwort öffnen lässt.",
    "unprotect": "Speichert eine Kopie ohne Passwort. Dazu muss man das Passwort kennen.",
    "share_check": "Zeigt, was beim Weitergeben ungewollt mitgehen könnte, und speichert eine "
                   "bereinigte Kopie.",
    "accessibility": "Prüft, ob Screenreader das PDF vorlesen können: Tags, Titel, Sprache, "
                     "Bildbeschreibungen, Text statt Bilder. Titel, Sprache und "
                     "Bildbeschreibungen lassen sich gleich ergänzen.",
    "bates": "Fortlaufende Nummer mit Vorsatz auf jeder Seite, etwa MUSTER-000001, wie bei "
             "Akten für Gericht oder Revision. Über mehrere Dateien: Extras › Mehrere Dateien.",
    "properties": "Zeigt und ändert Titel, Verfasser und Stichwörter der Datei.",
    "fill": "Springt zum ersten Formularfeld. Mit der Tabulatortaste geht es weiter.",
    "flatten": "Macht aus den Formularfeldern festen Inhalt, der sich nicht mehr ausfüllen lässt.",
    "form_fields": "Felder selbst zeichnen: Ziehen erstellt ein Feld, ein Feld lässt sich "
                   "verschieben, an den Ecken vergrössern und mit Entf löschen. Doppelklick zeigt "
                   "Name und Eigenschaften. Unter dem Pfeil: welche Art Feld.",
    "make_form": "Macht aus leeren Linien und Kästchen echte Formularfelder, die sich in jedem "
    "PDF-Programm ausfüllen lassen.",
    "signatures": "Zeigt, wer das Dokument digital signiert hat und ob es seither unverändert ist.",
    "ai_models": "Zeigt die KI-Funktionen, die auf diesem Computer laufen, und lädt oder entfernt "
                 "ihre Modelle.",
    "signing": "Digital unterschreiben, oder die Signaturen des Dokuments prüfen.",
    "sign_digital": "Unterschreibt das gespeicherte PDF mit einem Zertifikat und speichert es als "
                    "neue Datei. Jede spätere Änderung wird sichtbar.",
    "pdfa": "Speichert eine Kopie im Archivformat PDF/A: Schriften und Farben sind "
    "festgehalten, Skripte entfernt. Für Ämter, Gerichte und die Langzeitablage.",
    "shrink": "Verkleinert die Bilder im Dokument, zum Beispiel zum Verschicken per E-Mail. "
              "Mit Vorschau der Qualität.",
    "rebuild": "Erstellt aus einem Scan ein sauberes neues Dokument mit echtem Text.",
    "batch": "Wendet dieselbe Aufgabe auf viele Dateien an, etwa Texterkennung oder Verkleinern.",
    "search_files": "Sucht in allen offenen Dokumenten oder in allen PDFs eines Ordners. Die "
                    "Dateien bleiben dabei unverändert.",
    "side_by_side": "Zeigt zwei offene Dokumente nebeneinander. Ein Klick in eines macht es zum "
                    "aktuellen. Per Rechtsklick auf einen Tab: «Daneben anzeigen». Unter dem Pfeil: "
                    "«Gemeinsam blättern» hält beide auf derselben Seite.",
    "measure": "Misst Strecken, Streckenzüge, Flächen und Winkel, im Massstab des Plans. "
               "Shift: gerade Linien. Messungen lassen sich anklicken, verschieben und löschen; "
               "per Rechtsklick kommen sie als Kommentar ins PDF.",
    "table": "Übernimmt eine Tabelle der Seite nach Excel oder in die Zwischenablage.",
    "codes": "Liest QR-Codes der Seite, auch Schweizer QR-Rechnungen mit IBAN und Betrag.",
    "bills": "QR-Rechnungen lesen und erstellen, E-Rechnungen anzeigen.",
    "e_invoice": "Zeigt die E-Rechnung (ZUGFeRD, Factur-X) in diesem PDF und vergleicht sie mit "
                 "den Seiten.",
    "qr_create": "Setzt einen Schweizer Zahlteil mit QR-Code unten auf die Seite oder auf eine "
                 "neue Seite.",
    "compare": "Zeigt, was sich zwischen zwei Fassungen eines Dokuments geändert hat.",
    "theme": "Wechselt zwischen hellem und dunklem Aussehen des Programms.",
}  # fmt: skip
