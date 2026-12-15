# Änderungen

Was sich für Benutzerinnen und Benutzer ändert. Die neuste Version steht zuoberst.

## Unveröffentlicht

- **Text formatieren beim Bearbeiten:** Oben im Bearbeiten-Fenster lassen sich Schriftgrösse (ganzer
  Absatz), Farbe sowie fett und kursiv (Ctrl+B, Ctrl+I) ändern, soweit das PDF die Schrift so enthält.
  Für eine ganz andere Schrift gibt es weiterhin «Frei umschreiben»
- **Position und Ausrichtung:** Eine Leiste rechts neben der Seite (Alt+Enter) setzt Bilder, Formen
  und Textkästen millimetergenau, richtet sie an der Seite oder aneinander aus und verteilt mehrere
  gleichmässig. Ein Schritt, ein Rückgängig
- **Mehr Schriften für neuen Text:** P052, C059, URW Bookman und URW Gothic (freie URW-Schriften, je
  normal, fett, kursiv). Die Auswahl zeigt jede Schrift in ihren eigenen Buchstaben
- **Bearbeiten-Fenster:** Bei kurzen Absätzen waren die Knöpfe abgeschnitten

## 0.14.1

- **Als PDF/A speichern** mit dem unabhängigen Prüfprogramm veraPDF nachgeprüft. Zwei Korrekturen:
  - PDFs aus Programmen, die eine Angabe zum Überfüllen (Trapped) speichern, ergaben eine Kopie, die
    veraPDF ablehnte. Diese Angabe fällt jetzt weg.
  - PDFs, deren Text eine Schrift verwendet, die in der Datei gar nicht eingetragen ist, werden
    abgelehnt statt mit einer Ersatzschrift gespeichert.
- **Schwärzen** von PDFs aus dem Webbrowser: Ein geschwärzter Name konnte im unsichtbaren Namen eines
  Sprungziels stecken (etwa «Austritt-von-Anna-Muster» für einen Link im Inhaltsverzeichnis). Die
  Sicherheitsprüfung verweigerte dann das Speichern. Links springen jetzt direkt auf die Seite, die
  Namen fallen weg. Hält die Prüfung trotzdem an, sagt die Meldung, wo das Wort noch steht, und bietet
  an, ein harmloses Wort dort zu lassen und trotzdem zu speichern
- **Schwärzen** entfernt Links, deren Adresse ein geschwärztes Wort enthält, etwa eine E-Mail-Adresse

## 0.14.0

- **Als PDF/A speichern** (Extras › PDF/A, Datei › Als PDF/A speichern, auch für viele Dateien auf
  einmal): speichert eine Kopie im Archivformat PDF/A-2b, mit angehängten Dateien PDF/A-3b. Fehlende
  Standardschriften werden eingebettet, ein Farbprofil (sRGB) legt die Farben fest, Skripte und Aktionen,
  die Programme starten, werden entfernt. Das Fenster zeigt vorher, was sich ändert oder was im Weg steht,
  etwa fehlende Schriften oder Druckfarben. Die Kopie wird wieder geöffnet und geprüft: gleiche Seiten,
  gleicher Text, nichts Verbotenes. Eine amtliche Validierung ersetzt das nicht
- **Bates-Nummern** (Seiten › Beschriften › Bates-Nummern): fortlaufende Nummer mit Vorsatz auf jeder
  Seite, etwa MUSTER-000001, wie bei Gerichtsakten. Über mehrere Dateien durchgehend unter Extras ›
  Mehrere Dateien; jede Datei heisst danach wie ihre erste Nummer
- **Aufgeräumte Menüs:** Jeder Befehl hat einen festen Platz, wo man ihn sucht
  - Start zeigt die häufigsten Aufgaben: Bearbeiten, Text, Hervorheben, Kommentar, Ausfüllen,
    Unterschrift, Suchen und Text erkennen. Zoom und Seitenleiste stehen unter Ansicht
  - Der Tab OCR heisst jetzt **Scan**; dort steht auch **Neu aufbauen**
  - **Zusammenführen** steht unter Seiten neben Aufteilen
  - Schützen ist gegliedert in Schwärzen, Passwort, Signatur und Prüfen; die Eigenschaften stehen im
    Datei-Menü
  - Das Datei-Menü ist nach Speichern, Datei, Drucken, Inhalt und mehreren Dateien geordnet

## 0.13.0

- **KI auf dem eigenen Computer**, ohne Internet und ohne Konto. Die Modelle sind nicht im Installer: Das
  Programm bietet sie beim ersten Gebrauch zum Laden an und sagt, wie gross sie sind und woher sie kommen
  (Datei › KI-Funktionen zeigt und entfernt sie). Ihre Dokumente verlassen den Computer dabei nie
  - **Suche nach Bedeutung:** In der Suche (Ctrl+F) findet **Nach Bedeutung** die Stellen, die meinen,
    wonach Sie fragen, auch mit anderen Worten oder in einer anderen Sprache, die beste zuerst
  - **Namen, Firmen, Adressen und Geburtsdaten** findet Schützen › Suchen jetzt auch ohne festes Muster,
    zum Schwärzen. Ist das Modell geladen, zählt sie auch Vor dem Weitergeben prüfen mit
  - **Fragen zum Dokument:** Im neuen Reiter **Assistent** der Seitenleiste beantwortet ein kleines
    Sprachmodell Fragen zum Dokument und fasst es zusammen. Jede Antwort nennt die Stellen, auf die sie
    sich stützt; ein Klick zeigt sie im Dokument. Steht etwas nicht drin, sagt es das
- **Barrierefreiheit prüfen** (Schützen › Barrierefreiheit): zeigt, was Screenreadern im Weg steht, also
  fehlende Tags, Titel und Sprache, Seiten, die nur Bilder sind, unlesbarer Text, Abbildungen ohne
  Alternativtext, Formularfelder ohne Beschreibung und die Tab-Reihenfolge. Titel, Sprache,
  Bildbeschreibungen und Tab-Reihenfolge lassen sich gleich ergänzen, mit Rückgängig
- **Digital unterschreiben** (Schützen › Signatur): unterschreibt ein PDF mit einem eigenen Zertifikat
  oder einer Zertifikatdatei (.pfx, .p12), auf Wunsch mit sichtbarem Vermerk an der Stelle, die Sie
  wählen. Die unterschriebene Kopie wird vor dem Speichern geprüft; frühere Signaturen bleiben gültig.
  Es ist keine qualifizierte elektronische Signatur, das Fenster sagt es
- **QR-Rechnung erstellen** (Extras › Rechnung): setzt den Schweizer Zahlteil mit Empfangsschein unter
  eine Rechnung oder auf eine neue Seite, nach den SIX-Vorgaben 2.3. Die Prüfziffer der Referenz rechnet das
  Programm aus, falsche Angaben meldet es, und der fertige QR-Code wird vor dem Speichern nachgelesen
- **E-Rechnungen** (ZUGFeRD, Factur-X): Steckt in einem PDF eine E-Rechnung, sagt das Programm es beim
  Öffnen und zeigt sie übersichtlich an. Es warnt, wenn auf den Seiten eine andere IBAN steht als in der
  E-Rechnung oder wenn deren Summen nicht aufgehen
- **Vor dem Weitergeben prüfen** (Schützen › Weitergeben): zeigt, was ungewollt mitgehen könnte, etwa
  Kommentare, der Autor, Anhänge, Skripte, frühere Fassungen, persönliche Daten oder noch nicht geschwärzte
  Stellen, und speichert auf Wunsch eine bereinigte Kopie, die vor dem Speichern mit dem Original verglichen wird
- **Installation für Firmen und Skripte:** Das Setup versteht die üblichen Optionen, etwa `/quiet`,
  `/passive`, `/dir=`, `/allusers`, `/nodesktop`, `/noupdates`, `/noai`, `/lang=` und `/log=`, und kann die
  KI-Modelle gleich mitinstallieren, auch von einer Freigabe ohne Internet. Im Fenster lässt sich der
  Ordner wählen. Entfernen geht auch ohne Fragen. Alle Optionen: [Installation](https://github.com/toelpel/PDFUnleashed/blob/main/docs/installation.md)
- **Aufgeräumte Befehlsleiste:** Alle Tabs passen auch in ein 1280 Pixel breites Fenster, nichts
  verschwindet mehr hinter einem Pfeil. Gleiche Wörter meinen nicht mehr Verschiedenes: Kommentieren ›
  **Hervorheben** (statt «Markieren», das nun nur noch zum Schwärzen gehört), Extras › **Datei
  verkleinern** (statt «Verkleinern», wie die Ansicht) und **Mehrere Dateien** (statt «Stapel», wie auf der
  Startseite). Seiten verschieben geht mit der Maus, mit Ctrl+Shift+Pfeil oder per Rechtsklick; Zoomen in
  der Statusleiste, mit Ctrl+Mausrad oder Ctrl+Plus/Minus
- **Über PDF Unleashed** zeigt direkt unter der Versionsnummer, ob es eine neuere gibt, mit einem
  Zeichen dafür und dem passenden Knopf daneben. Ordner und Lizenz stehen darunter

## 0.12.1

- **Updates schneller bemerkt:** Das Programm sucht bei jedem Start nach einer neuen Version (höchstens
  einmal pro Stunde) und danach alle vier Stunden, statt nur einmal am Tag
- **Über PDF Unleashed** sucht beim Öffnen nach einer neuen Version und bietet sie mit **Jetzt neu
  starten** an. Sind die automatischen Updates aus, sucht ein Knopf von Hand

## 0.12.0

- **Messen überarbeitet:** Messungen lassen sich anklicken, an ihren Punkten verschieben und mit Entf
  löschen. Sie bleiben stehen, wenn Sie ein anderes Werkzeug wählen. Neu sind **Streckenzug** und
  **Winkel**. Per Rechtsklick kommt eine Messung als Kommentar mit ihrem Ergebnis ins PDF, sichtbar
  in jedem PDF-Programm
- **Formularfelder selbst zeichnen:** Bearbeiten › **Felder** zeichnet Textfelder, mehrzeilige
  Textfelder, Kontrollkästchen und Auswahllisten. Felder lassen sich verschieben, vergrössern und
  löschen; ein Doppelklick zeigt Name, Beschreibung, Pflichtfeld, Zeichenzahl und die Einträge einer
  Liste. Das gilt auch für Felder, die schon im PDF sind. Auf gedrehten Seiten stehen die Felder
  richtig herum

## 0.11.0

- **Französisch, Italienisch und Englisch:** Das Programm spricht die Sprache von Windows, wenn es
  eine davon ist. Datei › **Sprache** wählt eine andere
- **Formular erstellen:** Aus den leeren Linien und Kästchen eines gedruckten Formulars werden echte
  Formularfelder, die sich in jedem PDF-Programm ausfüllen lassen. Die Felder heissen wie ihre
  Beschriftung, zum Beispiel «Name»
- **Digitale Signaturen prüfen:** Beim Öffnen eines signierten PDFs steht oben, wer signiert hat und
  ob das Dokument seither unverändert ist. Schützen › **Signaturen** zeigt die Details. Geprüft wird
  ohne Internet; ob die ausstellende Stelle vertrauenswürdig ist, sagt das Programm deshalb nicht

## 0.10.1

- **Schneller suchen:** In einem Dokument mit 1000 Seiten dauert eine erneute Suche oder die Suche
  nach einem anderen Wort etwa 1 Sekunde statt 7, die erste Suche etwa 3 statt 7
- Die PDF-Verarbeitung und die Texterkennung starten schneller und brauchen weniger Speicher
- Beim Scrollen durch aufwendige Seiten wie Pläne kommt die angezeigte Seite zuerst
- **Sicherer mit fremden PDFs:** Titel, Lesezeichen, Kommentare und Links aus einem Dokument
  werden nur noch als Text angezeigt und können keine Bilder von anderen Computern nachladen
- Ein gespeicherter Anhang aus einem PDF aus dem Internet trägt dieselbe Markierung wie das PDF;
  Windows fragt nach, bevor ein Programm daraus startet
- «Link öffnen?» zeigt den Server, zu dem der Link wirklich führt

## 0.10.0

- **Gedruckte Formulare ausfüllen:** Leere Linien und Kästchen werden erkannt; klicken, schreiben, mit Tab weiter
- **Unterschrift** mit Ihrem Namen in Handschrift schreiben oder von einem Foto übernehmen
- **Kürzel auf allen Seiten** in einer Ecke, auf Wunsch ohne die letzte Seite
- **Messen** von Strecken und Flächen in Plänen, mit Massstab und Einrasten an Ecken; Pläne aus
  CAD-Programmen bringen ihren Massstab selbst mit
- **Zwei Dokumente nebeneinander** (Ctrl+Shift+N), auf Wunsch gemeinsam blätternd
- **In vielen Dateien suchen:** ein Wort in allen PDFs eines Ordners (Ctrl+Shift+F)
- **Vorder- und Rückseiten mischen** für getrennt gescannte Blätter
- **Eigene Tastenkürzel** für jeden Befehl (F1, Doppelklick)
- Dokumente öffnen wieder in der Zoomstufe, in der Sie sie verlassen haben, nicht nur auf derselben Seite
- Bei zwei Dokumenten nebeneinander weichen die Seitenleisten
- Startseite: «Formular ausfüllen» und «In Ordner suchen» direkt als Kacheln
- Behoben: Bilder mit durchsichtigem Hintergrund liessen sich manchmal nicht einfügen

## 0.9.0

Die erste öffentliche Version.

- PDFs lesen, bearbeiten, kommentieren, ordnen, ausfüllen und unterschreiben
- Text in Scans und Fotos erkennen, ganz ohne Internet
- Schwärzen, mit Passwort schützen, vergleichen, verkleinern
- Nach Word und Excel umwandeln, QR-Rechnungen lesen
- **Neu:** Das installierte Programm hält sich selbst aktuell
