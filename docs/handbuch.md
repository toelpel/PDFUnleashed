# Handbuch

[← Zurück zur Übersicht](../README.md)

Sie finden eine Funktion nicht? Drücken Sie **Ctrl+K** und tippen Sie, was Sie suchen. **F1** zeigt alle
Tastenkürzel.

- [Öffnen und lesen](#öffnen-und-lesen)
- [Text und Bilder ändern](#text-und-bilder-ändern)
- [Ausfüllen und unterschreiben](#ausfüllen-und-unterschreiben)
- [Kommentieren](#kommentieren)
- [Seiten ordnen](#seiten-ordnen)
- [Scans und Texterkennung](#scans-und-texterkennung)
- [Schwärzen und schützen](#schwärzen-und-schützen)
- [Umwandeln, verkleinern, vergleichen](#umwandeln-verkleinern-vergleichen)
- [Speichern und drucken](#speichern-und-drucken)
- [Sprache](#sprache)
- [Fragen zum Dokument](#fragen-zum-dokument)
- [KI-Funktionen](#ki-funktionen)
- [Updates](#updates)
- [Tastenkürzel](#tastenkürzel)

Installieren für eine Firma oder per Skript: [Installation](installation.md).

## Öffnen und lesen

Ziehen Sie PDFs ins Fenster oder klicken Sie auf **PDF öffnen**. Jede Datei bekommt einen eigenen Tab.
Ein Dokument, das Sie schon einmal offen hatten, öffnet dort, wo Sie aufgehört haben, und in derselben Grösse.

Damit ein Doppelklick PDFs immer hier öffnet: **Datei › Als Standard für PDF wählen**. Windows
lässt nur Sie selbst das umstellen und öffnet dafür die richtige Seite in den Einstellungen.

Unter **Ansicht** finden Sie zwei Seiten nebeneinander, Sepia und Nacht, Präsentieren (**F5**) und Vorlesen.

### Zwei Dokumente nebeneinander

<img src="images/nebeneinander.png" alt="Zwei Dokumente nebeneinander" width="760">

Ansicht › **Nebeneinander** (Ctrl+Shift+N) zeigt den nächsten Tab rechts neben dem aktuellen. Oder
Rechtsklick auf einen Tab › **Daneben anzeigen**. Die Seite, in die Sie zuletzt geklickt haben, ist blau
markiert; dorthin gehen alle Befehle. Die Seitenleisten sind dabei ausgeblendet, Ctrl+B zeigt sie. Nochmals
Ctrl+Shift+N zeigt wieder nur ein Dokument.

Unter dem Pfeil neben **Nebeneinander** hält **Gemeinsam blättern** beide Dokumente auf derselben Seite,
praktisch beim Vergleichen zweier Fassungen von Auge.

### Nach Bedeutung suchen

Wissen Sie nicht, mit welchen Worten etwas im Dokument steht? Öffnen Sie die Suche (Ctrl+F), klicken Sie
auf **Nach Bedeutung** und fragen Sie, wie Sie einen Menschen fragen würden, etwa «Wie lange ist die
Kündigungsfrist?». Gefunden werden die Absätze, die das meinen, auch wenn dort «Das Mietverhältnis kann
… aufgelöst werden» steht, und auch auf Französisch, Italienisch oder Englisch. Der beste Treffer kommt
zuerst; mit Enter oder den Pfeilen gehen Sie zu den nächsten.

Dafür braucht es ein KI-Modell (586 MB). Das Programm bietet es beim ersten Mal zum Laden an. Das erste
Suchen in einem Dokument liest es ganz durch, danach geht es schnell. Die Suche kann Stellen übersehen;
für ein bestimmtes Wort ist die gewöhnliche Suche genauer.

### In vielen Dateien suchen

Ctrl+Shift+F sucht ein Wort in allen PDFs eines Ordners und seiner Unterordner. Ein Doppelklick auf einen
Treffer öffnet die Datei an dieser Stelle. Gescannte PDFs ohne erkannten Text und Dateien mit Passwort
werden aufgelistet, aber nicht durchsucht.

## Text und Bilder ändern

<img src="images/text-bearbeiten.png" alt="Absatz bearbeiten" width="760">

1. Öffnen Sie den Tab **Bearbeiten**.
2. Klicken Sie auf einen Absatz und schreiben Sie.
3. **Übernehmen** (Ctrl+Enter) oder **Abbrechen** (Esc).

| Sie möchten … | So geht es |
|---|---|
| Grösse, Farbe, fett oder kursiv | Oben im Bearbeiten-Fenster; Ctrl+B und Ctrl+I für das Wort oder die Auswahl |
| einen Absatz verschieben | An seinem Rand ziehen |
| nur eine einzelne Zeile ändern | **Nur Zeile** |
| einen Abschnitt ganz neu schreiben | **Frei umschreiben**, oder einen Rahmen um mehrere Absätze ziehen |
| ein Wort überall ersetzen | **Ersetzen** (Ctrl+H) |
| neuen Text oder ein Bild einfügen | **Text** oder **Bild** |
| ein Bild ersetzen oder zuschneiden | Bild anklicken, dann oben in der Leiste **Bild ersetzen** oder **Zuschneiden** |
| genaue Position und Grösse, ausrichten, verteilen | Objekt anklicken, dann oben **Position und Ausrichtung** (Alt+Enter) |

Die Grösse gilt für den ganzen Absatz, die Farbe für die Auswahl (ohne Auswahl für den ganzen Absatz).
Fett und kursiv gehen, wenn das PDF diese Schrift schon fett oder kursiv enthält, sonst ist der Knopf grau.
Für eine ganz andere Schrift wählen Sie **Frei umschreiben**.

Fehlt der Schrift in der Datei ein Zeichen, das Sie tippen, fragt das Programm, ob es eine ähnliche Schrift
nehmen darf. **Frei umschreiben** setzt den Text immer in einer ähnlichen Schrift und einheitlich: Fett
gedruckte Wörter und Links in diesem Abschnitt gehen dabei verloren.

Neuer Text (**Text**) lässt sich in sieben Schriften setzen: Sans, Serif und Mono sowie P052, C059, URW
Bookman und URW Gothic. Die Liste zeigt jede in ihrer eigenen Schrift. Alle sind frei und werden ins PDF
eingebettet, das Dokument sieht also auf jedem Gerät gleich aus.

**Position und Ausrichtung** öffnet rechts neben der Seite eine schmale Leiste; das Kreuz schliesst sie
wieder. Für ein einzelnes Bild, eine Form oder einen Textkasten tippen Sie X, Y, Breite und Höhe in
Millimetern, gemessen von der oberen linken Ecke der Seite. Ein Objekt allein richten Sie an der Seite
aus, mehrere aneinander; ab drei Objekten verteilt **Verteilen** sie mit gleichen Abständen. Kommentare
verschieben Sie mit der Maus. Wie etwas aussieht (Farbe, Linie, Schrift), bleibt oben in der Leiste.

In einem Scan muss der Text zuerst [erkannt](#scans-und-texterkennung) werden.

## Ausfüllen und unterschreiben

<img src="images/ausfuellen.png" alt="Gedrucktes Formular ausfüllen" width="760">

- **Formulare mit Feldern:** Bearbeiten › **Ausfüllen** (F4). **Abschliessen** macht die Eingaben endgültig.
- **Formulare ohne Felder:** Auch hier **Ausfüllen** (F4). Leere Linien, Lücken aus Punkten oder
  Unterstrichen und Kästchen werden blau markiert. Klicken und schreiben, Tab springt zur nächsten Stelle.
  Was Sie eintragen, wird gewöhnlicher Text im PDF. **Ankreuzen** setzt Häkchen, Kreuze oder das Datum frei.
- **Formular für andere vorbereiten:** Mit **Felder** zeichnen Sie Formularfelder selbst. Wer das
  PDF bekommt, kann es dann in jedem PDF-Programm ausfüllen.
  - Unter dem Pfeil neben **Felder** wählen Sie die Art: **Textfeld**, **Mehrzeiliges Textfeld**,
    **Kontrollkästchen** oder **Auswahlliste**.
  - Ein Feld aufziehen, oder einmal klicken für ein Feld in üblicher Grösse. Es heisst wie die
    Beschriftung links oder darüber, etwa «Name», sonst «Textfeld 1».
  - Ein Feld lässt sich verschieben, an den Ecken vergrössern, mit den Pfeiltasten genau setzen
    (mit Shift in grösseren Schritten) und mit Entf löschen.
  - **Doppelklick** zeigt die Eigenschaften: Name, Beschreibung für Bildschirmleser, ob es
    ausgefüllt werden muss, mehrere Zeilen, wie viele Zeichen höchstens, Schriftgrösse und bei einer
    Auswahlliste die Einträge.
  - **Formularfelder automatisch erstellen** unter demselben Pfeil macht aus allen leeren Linien und
    Kästchen auf einmal Felder. Quer gedrehte Seiten lässt es aus; dort zeichnen Sie die Felder selbst.
  - Mit **Formular abschliessen** unter dem Pfeil neben **Ausfüllen** werden die Felder zu festem
    Inhalt.
- **Unterschrift:** Zeichnen, mit Ihrem Namen in einer Handschrift schreiben oder ein Foto Ihrer
  Unterschrift auf Papier nehmen. Das Programm entfernt den Hintergrund und merkt sich die Unterschrift.
- **Kürzel:** Unterschrift › **Kürzel auf allen Seiten …** setzt Ihr Kürzel in eine Ecke jeder Seite,
  wahlweise ohne die letzte.

<img src="images/formular-erstellen.png" alt="Aus einem gedruckten Formular wurden fünf Formularfelder" width="760">

Die Unterschrift ist ein Bild Ihrer Unterschrift, keine digitale Signatur. Digital unterschreiben:
siehe [Digital unterschreiben](#digital-unterschreiben).

## Kommentieren

Text auswählen und **Hervorheben**, **Unterstreichen** oder **Durchstreichen**. Dazu Notizen, Stempel und
freies Zeichnen. **Alle zeigen** listet die Kommentare auf.

## Seiten ordnen

<img src="images/seiten-ordnen.png" alt="Seiten ordnen" width="760">

Im Tab **Seiten** ziehen Sie Seiten an ihren neuen Platz, auch auf den Tab eines anderen Dokuments.
Mehrere wählen Sie mit Ctrl oder Shift aus. Mit der Tastatur rücken Ctrl+Shift+Pfeil hoch und runter die
gewählten Seiten um einen Platz; ein Rechtsklick auf eine Seite zeigt alle Befehle für Seiten. Im Tab fügen
Sie Seiten ein, schneiden zu, setzen Seitenzahlen oder Wasserzeichen und teilen das Dokument auf.

**Frei drehen** richtet schiefe Seiten um beliebige Winkel gerade.

**Bates-Nummern:** Seiten › **Beschriften** › **Bates-Nummern** setzt eine fortlaufende Nummer mit Vorsatz
auf jede Seite, etwa MUSTER-000001, wie man sie für Gerichtsakten oder eine Revision braucht. Vorsatz,
Startnummer, Stellen und Position wählen Sie selbst. Sollen mehrere Dateien eine durchgehende Nummer
tragen, nehmen Sie Extras › **Mehrere Dateien** › **Bates-Nummern (durchgehend)**: Jede Datei beginnt
dort, wo die vorherige aufgehört hat, und heisst danach wie ihre erste Nummer.

**Vorder- und Rückseiten mischen:** Haben Sie einen Stapel beidseitig bedruckter Blätter zuerst vorne, dann
hinten gescannt, bringt Seiten › **Einfügen** › **Vorder- und Rückseiten mischen** die Seiten in die richtige Reihenfolge. Meist liegen die
Rückseiten rückwärts im Dokument; das lässt sich im Dialog wählen.

## Scans und Texterkennung

<img src="images/texterkennung.png" alt="Texterkennung prüfen" width="760">

1. Tab **Scan**, dann **Text erkennen**.
2. Rechts sehen Sie die Wörter, bei denen das Programm unsicher ist. Bestätigen oder korrigieren Sie sie.
3. **Durchsuchbar machen**.

Das Aussehen des Scans ändert sich nicht, er lässt sich danach aber durchsuchen und kopieren. **Bereich
erkennen** liest nur einen Ausschnitt. **Aufräumen** richtet Scans gerade, hellt sie auf und entfernt
leere Seiten.

Die Prozentzahl sagt, welchen Anteil der Wörter das Programm für sicher hält. Prüfen Sie wichtige Zahlen immer selbst.

## Schwärzen und schützen

<img src="images/schwaerzen.png" alt="Schwärzen" width="760">

1. Tab **Schützen**: Text auswählen und **Markieren**, oder mit **Suchen** alle Fundstellen markieren.
2. **Schwärzen** entfernt den markierten Inhalt. Das lässt sich nach dem Speichern nicht rückgängig machen.

Vor dem Speichern prüft das Programm die neue Datei: Kein geschwärztes Wort darf noch irgendwo stehen,
auch nicht unsichtbar. Links, deren Adresse ein geschwärztes Wort enthält (etwa
`mailto:anna.muster@…`), werden entfernt. Steht ein Wort noch an einer Stelle, die sich nicht sicher
entfernen lässt, wird nichts gespeichert, und die Meldung sagt, wo es steht. Ist das Wort dort harmlos,
etwa ein Vorname, speichern Sie mit **«…» behalten und speichern** trotzdem. Unter der Markierung ist
es auch dann entfernt.

Kontrollieren Sie heikle Dokumente vor dem Weitergeben.

**Namen, Firmen und Adressen:** Im Fenster von **Suchen** findet **Namen, Firmen und Adressen (KI)** auch
Personen, Firmen, Adressen und Geburtsdaten, die kein festes Muster haben, in Deutsch, Französisch,
Italienisch und Englisch. Dafür braucht es ein KI-Modell (596 MB), das das Programm beim ersten Mal zum
Laden anbietet. Auch die KI übersieht manches und markiert manchmal zu viel: Alles wird zuerst nur
markiert, prüfen Sie es vor dem Schwärzen.

**Passwort** verschlüsselt die Datei. Vergessene Passwörter kann niemand wiederherstellen.

### Vor dem Weitergeben prüfen

Schützen › **Weitergeben** zeigt, was mit der Datei ungewollt mitgehen könnte:

- noch nicht geschwärzte Markierungen
- persönliche Daten wie E-Mail-Adressen, Telefon-, Konto- und AHV-Nummern; ist das KI-Modell für Namen
  geladen, auch Namen, Firmen, Adressen und Geburtsdaten auf den ersten 30 Seiten
- Dokumentinformationen wie der Autor
- Kommentare und angehängte Dateien
- Skripte
- ausgeblendete Ebenen
- frühere Fassungen, die in der Datei stecken

Was Sie mit **Entfernen** wählen, fehlt in der **bereinigten Kopie**. Kommentare und Anhänge bleiben,
solange Sie sie nicht wählen, weil sie oft gewollt sind. Die Kopie zeigt jede Seite wie vorher; das
Programm vergleicht sie vor dem Speichern mit dem Original. Ihre Datei selbst bleibt, wie sie ist.

### Barrierefreiheit prüfen

<img src="images/barrierefreiheit.png" alt="Barrierefreiheit prüfen: fehlender Titel und fehlende Sprache mit Vorschlag, eine Abbildung ohne Alternativtext" width="600">

Schützen › **Barrierefreiheit** prüft, ob Menschen mit Screenreader oder Braillezeile das PDF lesen können:

- **Tags** (die Dokumentstruktur mit Überschriften, Listen und Lesereihenfolge)
- **Titel** und **Sprache** des Dokuments
- **Seiten, die nur Bilder sind**, etwa Scans ohne erkannten Text
- **unlesbarer Text**, dessen Schrift nicht verrät, welche Zeichen sie zeigt
- **Abbildungen ohne Alternativtext**
- **Formularfelder ohne Beschreibung**
- **Tab-Reihenfolge** und ein **Passwortschutz**, der Hilfsmittel aussperrt

Titel und Sprache schlägt das Programm aus dem Inhalt vor; **Beschreiben …** zeigt jede Abbildung, damit
Sie in einem Satz sagen können, was sie zeigt. **Verbessern** übernimmt das ins Dokument; es lässt sich
rückgängig machen und wird mit dem nächsten Speichern behalten. Für gescannte Seiten führt **Text erkennen**
zur Texterkennung, für Formularfelder **Felder bearbeiten** zum Formular-Editor.

Tags selbst erstellt das Programm nicht: Eine aus dem Aussehen erratene Struktur würde eine
Lesereihenfolge behaupten, die niemand geprüft hat. Tags entstehen zuverlässig im Programm, mit dem das PDF
erstellt wurde, zum Beispiel in Word beim Speichern als PDF. Die Prüfung deckt die maschinell prüfbaren
Punkte ab; ob ein PDF die Norm PDF/UA ganz erfüllt, prüft zum Beispiel der kostenlose PAC-Checker.

### Digitale Signaturen

<img src="images/signaturen.png" alt="Zwei digitale Signaturen, beide unverändert" width="560">

Öffnen Sie ein digital signiertes PDF, steht oben, wer es signiert hat und ob es seither unverändert ist.
Rot heisst: Der signierte Inhalt wurde verändert, die Signatur gilt nicht mehr. Schützen › **Signatur** › **Digitale Signaturen prüfen**
zeigt die Einzelheiten: wann, aus welchem Grund, wer das Zertifikat ausgestellt hat, und ob danach noch
etwas dazukam. Weitere Signaturen, Formulareinträge und Kommentare gelten als Ergänzung, nicht als Änderung.

Das Programm prüft ohne Internet. Ob die Stelle, die das Zertifikat ausgestellt hat, vertrauenswürdig ist,
und ob das Zertifikat widerrufen wurde, kann es deshalb nicht sagen. Ob eine Signatur einer eigenhändigen
Unterschrift gleichgestellt ist, prüft zum Beispiel der Validator des Bundes.

### Digital unterschreiben

Schützen › **Signatur** › **Digital unterschreiben …** unterschreibt das gespeicherte PDF mit einem
Zertifikat. Beim ersten Mal geben Sie Ihren Namen an, dazu wenn Sie wollen Firma und E-Mail; das Programm
legt daraus ein eigenes Zertifikat an. Haben Sie ein Zertifikat als Datei (.pfx oder .p12), zum Beispiel
von Ihrer Firma, wählen Sie **Oder eine Zertifikatdatei verwenden …**. Grund und Ort sind freiwillig.

Mit **Vermerk auf der Seite zeigen** klicken Sie danach auf die Seite oder ziehen ein Feld auf; dort steht
dann Ihr Name, «Digital unterschrieben» und die Zeit. Das Programm speichert eine neue Datei, prüft die
Unterschrift darin und öffnet sie. Ihre Datei selbst bleibt, wie sie ist. Hat das PDF schon Signaturen,
bleiben sie gültig: Die neue Unterschrift wird nur angehängt.

Die digitale Unterschrift zeigt, wer unterschrieben hat, und jede spätere Änderung wird sichtbar. Sie ist
keine **qualifizierte** elektronische Signatur. Für die meisten Verträge, Offerten und Bestätigungen reicht
das. Wo das Gesetz die Schriftform verlangt, zum Beispiel bei einer Bürgschaft, einer Abtretung oder der
Kündigung einer Wohnung, braucht es eine eigenhändige Unterschrift oder einen anerkannten Anbieter
qualifizierter Signaturen. Ein eigenes Zertifikat kennt nur, wer es von Ihnen bekommt: Andere Programme
zeigen es deshalb als «unbekannt» an, auch wenn das Dokument unverändert ist.

Der Schlüssel des Zertifikats bleibt auf Ihrem Computer, von Windows für Ihr Benutzerkonto verschlüsselt.
Unter **Ändern …** im selben Fenster lässt er sich ersetzen oder löschen.

## Umwandeln, verkleinern, vergleichen

| Aufgabe | Wo |
|---|---|
| Als Word oder Bilder speichern | Seiten › **Exportieren** (Ctrl+E) |
| Für das Archiv speichern (PDF/A) | Extras › **PDF/A** oder Datei › **Als PDF/A speichern** |
| Tabelle nach Excel | Extras › **Bereich** um die Tabelle ziehen, dann **Tabelle** |
| Bilder zu einem PDF | Startseite › **Bilder zu PDF** |
| Datei verkleinern | Extras › **Datei verkleinern** |
| Zwei Fassungen vergleichen | Extras › **Vergleichen** |
| QR-Rechnung lesen | Extras › **Rechnung** › **QR-Rechnung lesen** |
| QR-Rechnung erstellen | Extras › **Rechnung** › **QR-Rechnung erstellen** |
| E-Rechnung anzeigen | Extras › **Rechnung** › **E-Rechnung anzeigen** |
| Aus einem Scan ein sauberes Dokument mit echtem Text machen | Scan › **Neu aufbauen** |
| Mehrere PDFs zu einem zusammenführen | Seiten › **Zusammenführen** |
| Viele Dateien auf einmal | Extras › **Mehrere Dateien** |

Word-Dateien geben Inhalt und Reihenfolge wieder, das Aussehen nur ungefähr.

### Als PDF/A speichern

Gerichte, Ämter und viele Firmen verlangen für die Ablage PDF/A, das Format für die Langzeitarchivierung.
**Als PDF/A speichern** zeigt zuerst, was sich ändert: Fehlende Standardschriften werden eingebettet, ein
Farbprofil legt die Farben fest, Skripte und Aktionen, die Programme starten, werden entfernt. Gespeichert
wird eine Kopie (PDF/A-2b, mit angehängten Dateien PDF/A-3b); jede Seite sieht aus wie bisher. Die Kopie
wird danach wieder geöffnet und geprüft.

Manches lässt sich nicht umwandeln, ohne das Aussehen zu ändern; dann sagt das Fenster, was im Weg steht:
Schriften, die weder in der Datei noch als Standardschrift vorhanden sind, Druckfarben (CMYK), ein
Passwort oder eine digitale Unterschrift. Erstellen Sie das PDF in diesem Fall im Programm, mit dem es
gemacht wurde, direkt als PDF/A. Die Prüfung folgt den Regeln von PDF/A, ersetzt aber keinen amtlichen
Validator; für eine Bestätigung prüfen Sie die Kopie zum Beispiel mit veraPDF.

### E-Rechnungen (ZUGFeRD, Factur-X)

Manche Rechnungen tragen zusätzlich zum sichtbaren Bild eine E-Rechnung in sich, eine Datei für die
Buchhaltung. Öffnen Sie eine solche Rechnung, sagt das Programm es oben; **Anzeigen** zeigt Absender,
Positionen, MWST, Betrag, IBAN und Referenz übersichtlich, zum Kopieren.

Rechtlich gilt die E-Rechnung, nicht das Bild auf den Seiten. Steht auf den Seiten eine andere IBAN als in
der E-Rechnung, warnt das Programm; fragen Sie dann vor dem Bezahlen beim Absender nach. Es warnt auch,
wenn die Summen der E-Rechnung nicht aufgehen.

### QR-Rechnung erstellen

Unter eine Rechnung setzt **QR-Rechnung erstellen** den Schweizer Zahlteil mit Empfangsschein, wie ihn
Banken und Post verlangen. Geben Sie Ihr Konto (IBAN), Ihre Adresse und, wenn Sie wollen, Betrag,
Referenz, Mitteilung und den Zahler ein. Ohne Betrag trägt ihn der Zahler selbst ein.

- **Referenz:** Bei einer QR-IBAN genügt Ihre Rechnungsnummer in Ziffern; die Prüfziffer rechnet das
  Programm aus und zeigt die fertige Referenz gleich unter dem Feld. Bei einer gewöhnlichen IBAN wird aus
  der Rechnungsnummer eine RF-Referenz, oder Sie lassen das Feld leer.
- **Wohin:** Unten auf die Seite, wenn dort auf einer A4-Seite 11 cm frei sind, sonst auf eine neue Seite.
- Konto und Adresse merkt sich das Programm für die nächste Rechnung, nur auf Ihrem Computer.

Der QR-Code wird nach dem Zeichnen wieder gelesen und verglichen; stimmt etwas nicht, bleibt das PDF
unverändert. Falsche Angaben, etwa eine IBAN mit Tippfehler, meldet das Programm, statt sie zu korrigieren.
Prüfen Sie Betrag und Konto trotzdem, bevor Sie die Rechnung verschicken.

### Messen

<img src="images/messen.png" alt="Fläche und Strecke in einem Grundriss messen" width="760">

Extras › **Messen** (G) misst Strecken, Streckenzüge, Flächen und Winkel in Plänen. Legen Sie zuerst unter dem Pfeil neben
**Messen** den **Massstab** fest, zum Beispiel 1:50, oder ziehen Sie eine Linie über eine bekannte Länge.
Pläne aus CAD-Programmen bringen ihren Massstab oft selbst mit. Dann steht unten «Massstab 1:50 (aus der
Datei)», und Details mit einem anderen Massstab werden richtig gemessen. Ein Massstab, den Sie selbst
festlegen, gilt vor.

Welche Art Sie messen, wählen Sie unter dem Pfeil neben **Messen**:

- **Strecke:** Klicken, ziehen, loslassen. Mit Shift waagrecht, senkrecht oder im 45°-Winkel.
- **Streckenzug:** Punkte nacheinander anklicken, mit Doppelklick oder Enter abschliessen. Angezeigt
  wird die ganze Länge, zum Beispiel einer Leitung um Ecken.
- **Fläche:** Eckpunkte nacheinander anklicken, mit Doppelklick oder Enter abschliessen. Angezeigt werden Fläche und Umfang.
- **Winkel:** Einen Schenkel, den Scheitel und den anderen Schenkel anklicken.
- Die Punkte rasten an Ecken der Zeichnung ein; Alt gedrückt halten, um frei zu setzen.

Messungen bleiben auf der Seite, solange das Dokument offen ist, auch wenn Sie ein anderes Werkzeug
wählen. Mit **Messen** lassen sie sich ändern:

- Eine Messung **anklicken** wählt sie aus. Ihre Punkte haben dann Griffe zum Verschieben; an der
  Linie gezogen, verschiebt sich die ganze Messung.
- **Entf** löscht die ausgewählte Messung, Esc hebt die Auswahl auf. Ctrl+C kopiert ihr Ergebnis.
- Per **Rechtsklick** kommt eine Messung als Kommentar **ins PDF**: Linie und Ergebnis sind dann
  Teil der Datei und in jedem PDF-Programm zu sehen. Rückgängig machen geht wie bei jeder Änderung;
  danach ist es ein gewöhnlicher Kommentar, den Sie unter Kommentieren auswählen und löschen.
- Unter dem Pfeil neben **Messen** übernehmen oder löschen Sie alle Messungen auf einmal.

## Speichern und drucken

**Speichern** (Ctrl+S) ersetzt die Datei erst, wenn die neue Fassung geprüft ist. Stürzt der Computer vorher ab,
bietet das Programm Ihre Änderungen beim nächsten Start wieder an.

**Drucken** (Ctrl+P) kann mehrere Seiten pro Blatt und Broschüren.

## Sprache

Das Programm spricht Deutsch, Französisch, Italienisch oder Englisch, und zwar die Sprache von Windows, wenn es
eine davon ist. Datei › **Sprache (Language)** wählt eine andere; sie gilt ab dem nächsten Start. Dieses
Handbuch gibt es nur auf Deutsch, und einige wenige Fehlermeldungen erscheinen immer auf Deutsch.

## Fragen zum Dokument

In der Seitenleiste öffnet der Reiter **Assistent** (das Funkeln-Symbol) ein Feld für Fragen, etwa
«Wie lange ist die Kündigungsfrist?» oder «Wer bezahlt den Versand?». Die Antwort nennt nach jeder
Aussage die Seite, auf die sie sich stützt; ein Klick darauf markiert die Stelle im Dokument. Steht die
Antwort nicht im Dokument, sagt der Assistent das. Fragen dürfen auf Deutsch, Französisch, Italienisch
oder Englisch sein, auch wenn das Dokument in einer anderen Sprache ist.

**Zusammenfassen** schreibt die wichtigsten Punkte als Liste, jeweils mit der Seite. Bei langen
Dokumenten dauert das einige Minuten und umfasst die ersten 30 Seiten. **Anhalten** bricht ab.

Dafür braucht es ein Sprachmodell (1.6 GB) und die Suche nach Bedeutung; beim ersten Mal bietet der
Reiter beide zum Laden an. Eine Antwort dauert einige Sekunden. Die KI kann sich irren, Zahlen
verwechseln oder Wichtiges weglassen: Prüfen Sie die genannten Stellen. Sie ändert am Dokument nichts.

## KI-Funktionen

Die KI läuft auf Ihrem Computer, ohne Internet; Ihre Dokumente verlassen ihn nie. Damit der Installer
klein bleibt, braucht jede KI-Funktion ein Modell, das Sie einmal laden, wenn Sie die Funktion zum ersten
Mal benutzen. **Datei › KI-Funktionen** zeigt, welche Modelle geladen sind, und lädt oder entfernt sie.

Die Modelle kommen von huggingface.co und werden vor dem Gebrauch mit ihrer Prüfsumme verglichen. Sie
liegen unter `%LOCALAPPDATA%\PDFUnleashed\models` und werden beim Deinstallieren gelöscht.

## Updates

Das installierte Programm sucht beim Start nach einer neuen Version, solange das Programm offen ist alle
vier Stunden, und lädt sie im Hintergrund. Oben rechts steht dann **Update bereit**, auch auf der Startseite. Sie wird installiert, sobald Sie das Programm schliessen, oder gleich mit
**Jetzt neu starten und aktualisieren**.

**Datei › Über PDF Unleashed** zeigt die Version und gleich darunter, ob es eine neuere gibt, wie man es von
Browsern kennt; eine bereitstehende Version lässt sich dort mit **Jetzt neu starten** installieren. Sind die
automatischen Updates ausgeschaltet, sucht dort ein Knopf von Hand. Unter **Datei** können Sie ebenfalls von
Hand suchen oder die automatischen Updates abschalten. Wer die ZIP-Datei
benutzt, wird nur auf neue Versionen hingewiesen.

## Tastenkürzel

**F1** zeigt alle Tastenkürzel. Ein Doppelklick auf einen Befehl gibt ihm ein eigenes, auch Befehlen, die
noch keines haben. Ist die Taste schon vergeben, fragt das Programm, ob sie wechseln soll. **Alle
zurücksetzen** stellt die ursprünglichen wieder her.

| | |
|---|---|
| Funktion suchen | Ctrl+K |
| Alle Tastenkürzel | F1 |
| Öffnen, speichern, drucken | Ctrl+O, Ctrl+S, Ctrl+P |
| Suchen, ersetzen | Ctrl+F, Ctrl+H |
| In vielen Dateien suchen | Ctrl+Shift+F |
| Zwei Dokumente nebeneinander | Ctrl+Shift+N |
| Messen | G |
| Rückgängig, wiederholen | Ctrl+Z, Ctrl+Y |
| Ganze Seite, Seitenbreite | Ctrl+1, Ctrl+2 |
| Zurück zur vorigen Stelle | Alt+Pfeil links |
| Seite nach vorne, hinten schieben | Ctrl+Shift+Pfeil hoch, runter |
| Position und Ausrichtung | Alt+Enter |
| Vollbild, präsentieren | F11, F5 |
