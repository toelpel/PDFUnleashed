# PDF Studio — Product Requirements & Technical Design
Version 1.0 | 10.12.2026 | Arbeitstitel | Spezifikation für Claude Code

## 1. Mission und Rahmen
Ein lokaler Windows-PDF-Editor mit der Einfachheit von Word, präziser Objektbearbeitung wie in Figma und hochwertiger OCR. Für zwei private Nutzer, ohne kommerzielle SDKs, Abos, Accounts, Server oder Telemetrie. Windows 11 x64 und Windows 10 22H2 x64 (Best Effort, separat testen; kein Versprechen von OS-Sicherheitsupdates). Deutsch (de-CH) und Englisch; OCR mindestens DE/EN/FR/IT. Keine macOS/Linux-Pflicht. Arbeitstitel PDF Studio ist kein geprüfter Markenname.

### Produktregeln
- PDF bleibt das native Austauschformat; nie stillschweigend in Bilder umwandeln.
- Standardmässig unveränderte Inhalte erhalten; niemals stillschweigend Fonts ersetzen, Texte korrigieren, Signaturen invalidieren oder Funktionen entfernen.
- Jede sichtbare Funktion arbeitet tatsächlich; nicht implementierte Funktionen ausblenden oder transparent deaktivieren.
- Offline auch auf CPU; optional GPU erst nach reproduzierbarem Qualitäts-/Performancegewinn.
- Keine kostenpflichtige Dependency, keine Trial-SDKs; Lizenz und Herkunft jedes Pakets, Fonts und Modellgewichts prüfen.
- Prioritäten: P0 Fundament, P1 Alltagseditor, P2 Smart Edit/OCR, P3 Advanced. Reihenfolge ist kein Zeitversprechen.

## 2. Architekturentscheidung (ADR-001)
Python 3.13 x64 als Kandidat, PySide6 Qt Widgets, PyMuPDF als primäre PDF-Engine; RapidOCR + ONNX Runtime CPU als OCR-Kandidat; uv + pyproject.toml + uv.lock; pytest, Ruff; PyInstaller onedir. Die konkrete Versionsmatrix ist in Phase 0 auf beiden Zielsystemen zu prüfen und danach zu pinnen. Keine parallele PDF-Engine im Produkt, kein Electron, Browser-Backend, Docker, HTTP-Service, Datenbank oder externer AI-Service. Keine PaddlePaddle-/Torch-Abhängigkeit im Kern. OpenCV nur direkt hinzufügen, wenn ein konkreter Bedarf über transitive OCR-Abhängigkeiten hinaus besteht. Qt-Bindings und native Wheels aus vertrauenswürdigen Quellen. Docling/PP-Structure erst optional nach belegtem Nutzen und Lizenz-/Windows-/Packaging-Test. PDFium und QPDF nur als gezielte Alternativen/Diagnosewerkzeuge, nicht standardmässig ausliefern.

### Lizenz
AGPL-3.0 für die kombinierte Anwendung als vorgeschlagene Projektlizenz, vor Weitergabe bestätigen. PyMuPDF AGPL/commercial; keine kommerzielle Lizenz verwenden. Weitergabe auch an einen Kollegen kann Pflichten auslösen: vollständigen entsprechenden Quellcode der ausgelieferten Version samt Build-/Installationsanweisungen, Lizenztexten, Notices und erforderlichen Quellen bzw. lizenzkonformem Zugang bereitstellen; Empfängerrechte nicht einschränken. Kein Zwang zu öffentlichem Repository allein wegen privater Weitergabe. Qt LGPL/GPL-Module und deren Bedingungen prüfen, dynamische Bibliotheken im onedir-Paket belassen; keine nur kommerziell verfügbaren Module. Modellgewichte und Fonts separat auditieren. Kein abschliessendes Rechtsgutachten. Wenn AGPL nicht akzeptiert wird: ADR neu entscheiden und PDFium evaluieren, nicht heimlich umgehen.

## 3. Funktionsumfang und Abnahme
| ID | Prio | Funktion | Abnahme |
|---|---|---|---|
| V01 | P0 | Öffnen, Tabs, zuletzt verwendete Dateien, Drag & Drop | Mehrere lokale PDFs unabhängig; Passwortdialog für verschlüsselte Dateien; Unicode-Pfade |
| V02 | P0 | Viewer | Zoom, Fit width/page, kontinuierlich/einzeln, Scroll, Seitenzahl, Vollbild, HiDPI, Links mit Bestätigung für externe Ziele |
| V03 | P0 | Textauswahl, Suche, Kopieren | Treffer über Seiten, Markierung, nächste/vorige, Unicode und mehrspaltige Auswahl soweit erkannt |
| V04 | P0 | Thumbnails, Outline | Lazy render, aktive Seite synchron, Lesezeichen-Navigation |
| V05 | P0 | Speichern, Speichern unter, Dirty state | Original bei Fehler unversehrt; Wiederöffnen und validieren; Schliessen fragt bei Änderungen |
| V06 | P1 | Drucken | Windows Druckdialog, Auswahl, Skalierung, Ausrichtung, Vorschau |
| P01 | P0 | Drehen, löschen, verschieben, duplizieren | Mehrfachauswahl, Drag & Drop, 90° Schritte, Undo/Redo; letzte Seite nicht versehentlich löschen |
| P02 | P0 | Seiten hinzufügen/importieren | Leere Seite mit A4/Letter/Custom, PDF-Seitenauswahl, Bilder als Seiten; zwischen Tabs kopieren |
| P03 | P1 | Organisieren | Grid-Ansicht, Merge/Split, ausgewählte Seiten exportieren, Seitenbereiche, Batch rotate |
| P04 | P1 | Crop und Seitengrösse | Visueller Crop mit Vorschau; CropBox ist keine sichere Entfernung; optionale echte Entfernung separat |
| P05 | P1 | Seitennummern, Header/Footer, Wasserzeichen | Vorschau, Bereich, Position, Schrift, Deckkraft |
| E01 | P1 | Text hinzufügen | Klick, Tippen, Schrift/Grösse/Farbe/Ausrichtung, Resize, Unicode, eingebettete erlaubte Fonts |
| E02 | P1 | Bestehenden Text ersetzen | Originalzeichen wirklich entfernen; exakt erfasste Region, Font-/Layout-Vorschau, keine Veränderung benachbarter Inhalte |
| E03 | P1 | Bilder hinzufügen/ersetzen | PNG/JPEG, Transparenz, Seitenverhältnis, Crop/Resize, keine unnötige Neukompression |
| E04 | P1 | Objekte auswählen, bewegen, kopieren, löschen | Handles, Multiselect, Gruppierung in Session, Tastatur-Nudge, Snap; nur unterstützte Objekte editierbar |
| E05 | P1 | Formen und Freihand | Linien, Pfeile, Rechtecke, Ellipsen, Farbe, Füllung, Stärke, Transparenz |
| E06 | P1 | Bereichsauswahl | Kopieren als Text/Bild; native Objekte nur wenn verlustfrei isolierbar; Ausschneiden = tatsächliche Entfernung mit Vorschau |
| E07 | P2 | Absatz-Editor | Doppelklick, Zeilenumbruch, Stilruns, Überlaufwarnung, optional angrenzende Blöcke verschieben |
| E08 | P2 | Smart Search & Replace | Treffer einzeln/global, Vorschau, Formatbeibehaltung soweit möglich; keine stillen Änderungen |
| E09 | P3 | Vektor-/Object Explorer | Sichtbare Pfade, verschachtelte XObjects, Z-Order, Transformationen soweit sicher unterstützt |
| E10 | P3 | Tabellenbearbeitung | Zellen, Zeilen/Spalten, Copy CSV/TSV; erkannte Tabellenstruktur manuell korrigierbar |
| A01 | P1 | Annotationen | Highlight, Underline, Strikeout, Kommentar, Stempel; native PDF-Annotationen |
| A02 | P1 | Redaction | Markieren, Vorschau, explizit anwenden; Vollspeicherung ohne Altobjekte; Prüfung auf versteckte Daten; nicht als garantiert sicher verkaufen vor Tests |
| A03 | P2 | AcroForm | Bestehende Felder ausfüllen, speichern, optional flatten; XFA nicht zusichern |
| A04 | P3 | Signaturen | Signaturbild klar von kryptografischer Signatur unterscheiden; Signaturstatus anzeigen, warnen; digitale Signatur erst mit separatem geprüften SDK/Standard |
| O01 | P1 | Searchable OCR | Nur bildbasierte Regionen/Seiten; unsichtbare Textschicht, korrekte Position, ursprüngliches Bild unverändert |
| O02 | P2 | OCR Review | Unsichere Tokens, manuelle Korrektur, Sprache wählen, Vorher/Nachher, Qualität pro Seite |
| O03 | P2 | Scan-Optimierung | Deskew, Orientierung, Kontrast, Rauschreduktion; standardmässig nur für OCR, sichtbare Änderung opt-in |
| O04 | P2 | Editierbare Scanregion | Bildinhalt in ausgewählter Region rekonstruieren, Vorschau und klarer Hinweis auf Approximation |
| O05 | P3 | Document Rebuild | Neues PDF aus rekonstruiertem Layout, Tabellen, Spalten, Seitenfluss; Original behalten, keine verlustfreie Garantie |
| X01 | P1 | Export | PNG/JPEG, Text, einzelne Seiten; DPI-Auswahl |
| X02 | P2 | Optimieren | Verlustfreie Bereinigung zuerst; optionale Kompression mit Vorschau und Dateigrösse |
| X03 | P3 | Dokumentvergleich | Visuelle und textuelle Unterschiede, Side-by-side, synchroner Zoom |
| X04 | P3 | Batch | Merge/Split, OCR, Drehen, Export, Optimierung mit Dry Run und Fehlerreport |
| X05 | P3 | Übersetzung | Nur optionales kostenloses lokales Modell nach Evaluierung; Vorschau, keine Cloud |
| S01 | P0 | Undo/Redo, Recovery | Alle unterstützten Mutationstypen, Wiederherstellung nach Crash, klare Speicherzustände |
| S02 | P0 | Datenschutz/Sicherheit | Kein Netzwerk im normalen Betrieb, kein Ausführen von PDF-JavaScript, keine automatischen externen Aktionen |
| S03 | P1 | Dokumenteigenschaften | Metadaten anzeigen/ändern, Passwortschutz mit expliziter Auswahl, Berechtigungen beachten |

## 4. UX/UI Design
### Leitbild
Eine ruhige, moderne Desktop-Arbeitsfläche, kein überladenes Ribbon. Native Tastaturbedienung, Light/Dark/System, adaptive Panels, 100–200% DPI. Keine verspielten Animationen, die Präzision behindern. Design Tokens für Abstand (4/8/12/16/24 px), Radius 6–10 px, Akzent blau, semantische Fehlerfarben, Fokusrahmen, systemnahe Typografie. Icons einheitlich (z.B. Lucide nach Lizenzprüfung), Tooltips mit Shortcut, zugängliche Labels. Keine Farbe als einziger Statusindikator.

```text
┌ PDF Studio   [Rechnung.pdf ×] [Vertrag.pdf ×] [+] ─────────────┐
│ Datei | Ansicht | Bearbeiten | Seiten | OCR | Export    Suche │
│ Undo Redo | Auswahl Text Bild Form | Kommentar | Speichern    │
├─────────────┬─────────────────────────────┬──────────────────┤
│ Seiten      │                             │ Eigenschaften    │
│ [1] [2]     │       PDF-Arbeitsfläche     │ Text / Bild      │
│ [3] [4]     │       kontextuelle Toolbar  │ Position / Stil  │
│ Outline     │                             │ Layout           │
├─────────────┴─────────────────────────────┴──────────────────┤
│ Seite 1/12 | A4 | Gespeichert | OCR Status | Zoom 100%         │
└──────────────────────────────────────────────────────────────┘
```
- Standardmodus Lesen: keine Edit-Handles; Textauswahl und Suche funktionieren direkt. Modus Bearbeiten: Klick selektiert, Doppelklick startet Textedit; Escape beendet oder verwirft aktive Vorschau. Rechtsklick zeigt passende Aktionen. Rechte Sidebar nur bei Bedarf. Keine modalen Dialoge für alltägliche Formatierung.
- Seitenmodus: Grid mit grosser Vorschau, Mehrfachauswahl per Ctrl/Shift, Drop-Indikator, Import zwischen Tabs mit Kopieren als Standard. Löschen mit Undo; irreversible Aktionen bestätigen.
- OCR-Modus: Seite/Region/Dokument, Sprache Auto oder manuell, Qualität Schnell/Genau, Fortschritt und Abbrechen; Ergebnisreview ohne Dokumentänderung bis zur Bestätigung.
- Präzisionsmodus: bestehende Koordinaten erhalten. Smart Edit: lokaler Absatzfluss und optionaler Block-Shift. Rebuild: neues Dokument mit Vorschau, nie Standardmodus.
- Shortcut-Konzept: Ctrl+O/S/Shift+S/P/F/Z/Y/Shift+Z/C/X/V/A, Ctrl+Tab, Ctrl+K Command Palette, Delete, Escape, Pfeile (Shift gröbere Bewegung), Ctrl+Mausrad Zoom. Fokusabhängige Aktionen, keine Kollision mit Texteditor. Tab-Reihenfolge und Screenreader-Labels testen.
- Fehler: verständliche Erklärung, konkrete nächste Aktion, optional technische Details kopieren. Keine unklaren Erfolgsmeldungen. Undo und Dirty state stets sichtbar.
- UI-Komponenten: MainWindow, TabWorkspace, PageViewport, ThumbnailPanel, PageOrganizer, Inspector, FloatingToolbar, CommandPalette, OcrReview, StatusBar. Gemeinsame QAction-Registry statt duplizierter Handler; Theme zentral.

## 5. Technische Architektur
Modularer Monolith mit isoliertem Worker-Prozess für native PDF-/OCR-Arbeit. Qt UI nur Main Thread; PyMuPDF nicht gleichzeitig aus mehreren Threads verwenden. Worker besitzt Dokumenthandles; serialisierte Mutationen pro Session; separate Worker für parallele unabhängige Dokumente erst bei Bedarf. QProcess oder multiprocessing spawn mit explizitem Entry Point (Windows/PyInstaller freeze_support), kein offener Netzwerkport. IPC typisierte, versionierte Nachrichten mit Request-ID, Session-ID, Revision, Fehlercode, Progress, Cancel; grosse Bitmaps über begrenzte temporäre Dateien/Shared Memory nach Messung. Keine Pickle-Daten aus PDFs. Worker-Absturz darf UI nicht beenden. Prozessisolation ist keine vollständige Sandbox; OS-Härtung gesondert prüfen.

```text
src/pdfstudio/
  app.py                 # bootstrap, main window composition
  ui/                    # widgets, actions, themes, canvas, dialogs
  domain/                # types, document model, commands, capabilities
  application/           # sessions, orchestration, undo, save, recovery
  infrastructure/
    pdf/                 # PyMuPDF adapter; only owner of native API usage
    ocr/                 # OCR provider, model manifests, preprocessing
    worker/              # IPC, process lifecycle, timeouts
    storage/             # settings, temp files, atomic saves
  resources/             # icons, translations, permitted fonts
 tests/{unit,integration,visual,ui,fixtures}/
 docs/{adr,development,licenses}/
 scripts/{bootstrap.ps1,build.ps1,test.ps1,update-deps.ps1}
 pyproject.toml
 uv.lock
 CLAUDE.md
```
### Verträge (logisch, keine vorgetäuschte Library-API)
- PdfEngine: open, inspect, render, extract_page, page_operation, edit, annotate, save_snapshot, close; CapabilityResult mit supported/reason/risk.
- OcrProvider: recognize(image, language, profile, cancel) -> tokens mit Text, Polygon, Confidence, ReadingOrder und ModelVersion.
- DocumentSession: stable ID, path, source fingerprint, revision, dirty, encryption/signature flags, page IDs, command history.
- EditCommand: validate, preview, execute; Ergebnis mit affected pages, bounds, warnings; Undo über inverse Operation wo sicher, sonst Snapshot.
- RenderRequest: page ID, scale, tile rect, revision, device pixel ratio; veraltete Ergebnisse verwerfen.
- Storage: Original unverändert bis explizitem Save; Working Copy im privaten lokalen Session-Verzeichnis; Snapshot-Historie begrenzen und bei erfolgreichem Close bereinigen.

### Dokumentmodell
PageModel (ID, dimensions, crop/rotation, blocks, annotations); Block (ID, type, bbox/polygon, z-order hint, provenance, confidence, edit capability); TextBlock -> lines -> spans -> glyphs mit Unicode, FontRef, point size, color, baseline, writing direction, transform; ImageRef mit xref/occurrence und transform; TableModel mit Zellen und Lesereihenfolge. Stabile Session-IDs nicht mit PDF-xrefs verwechseln; nach Mutation neu auflösen. Native und OCR-Daten getrennt, OCR-Confidence nicht als kalibrierte Wahrscheinlichkeit ausgeben. Lazy Analyse pro sichtbarer Seite; Cache nach Revision invalidieren. Original-PDF ist autoritativ, Modell ist abgeleitet, kein globaler Rewrite.

### Koordinaten
Ein kanonisches unrotiertes Seitenkoordinatensystem in PDF-Punkten (1/72 Zoll) mit dokumentierter Achsenrichtung. Explizite Matrizen für PDF raw space, PyMuPDF page space, CropBox, Rotation, OCR Pixel, Qt logical pixels, HiDPI. Round-trip Tests für 0/90/180/270°, unterschiedliche CropBox-Offsets, non-A4, Zoom, scroll, DPI. Keine ad-hoc Y-Invertierung. Hit-testing über transformierte Polygone und Toleranz in Bildschirm-Pixeln.

## 6. Editing Engine — kritischer Teil
### Precision Edit
1. Native Textdaten inklusive Glyph-Bounds, Baselines, Textstil und Reihenfolge extrahieren (rawdict etc.); visuell passende Fragmente heuristisch gruppieren. Nicht jeder Text ist ein editierbarer Absatz.
2. Selektion eindeutig auf Originalzeichen/Region abbilden. Überlappungen, Clip masks, wiederverwendete XObjects, vertikaler Text, Type3, unsichtbare Texte oder unklare Zuordnung als riskant markieren.
3. Font-Fähigkeit prüfen: eingebetteter Font kann nur Teilmenge sein, fehlende Glyphen oder Nutzungsrechte sind möglich. Wenn keine sichere Originalschrift: lokale passende Schrift explizit vorschlagen, Vorschau; niemals automatisch schrumpfen oder austauschen.
4. Layout mit nativen Textmetriken/Qt für UI und Engine-Output für verbindliche Vorschau. Vor Mutation Überlauf, Überschneidungen und Stiländerungen anzeigen. Eingabe mit Qt-Texteditor (IME, Unicode, Caret, Selection).
5. PyMuPDF bietet kein universelles In-place-Edit vorhandener Textobjekte. Prototyp für gezielte Entfernung von Originaltext und Wiedereinfügen (z.B. apply_redactions mit expliziten image/graphics Optionen und minimalen Glyph-Regionen, ohne weissen Hintergrund) erstellen. Bei Verlust anderer Glyphen, Grafik, Clipping oder nicht kontrollierbarer Reihenfolge abbrechen; nicht als generische Lösung darstellen. Native alternative Low-Level-Operation nur nach eigenem ADR und Test.
6. Auf Kopie ausführen, rendern, Text/Geometrie vergleichen; erst bei Erfolg Commit. Rückgängig muss Originalzustand wiederherstellen. Text muss nach Save in anderem Viewer auswählbar sein, alter Inhalt darf bei echter Ersetzung nicht mehr sichtbar oder im normalen Textextrakt erscheinen. Für vertrauliche Entfernung A02 nutzen.

### Bilder und Vektoren
xref kann mehrere sichtbare Vorkommen referenzieren; nie global replace_image/delete_image anwenden wenn nur eine Instanz gewählt ist. Vorkommen/Transform/Masken berücksichtigen; unsupported melden. Raster-Crop ist nicht gleich Löschung versteckter Pixel. Native Vektoren und PDF-XObjects bevorzugen, kein automatisches Screenshots-Editing. Bereichskopie als Vektor nur wenn sicher; bei Raster-Fallback ausdrücklich Format und DPI anbieten. Kein flatten ganzer Seiten zur Vereinfachung.

### Smart Edit und Rebuild
Deterministische Gruppierung anhand Baseline, Font, Abstand, Spalten, Linien und optional Layoutmodell. Erkenne Absätze, Listen und Tabellen als Hypothesen. Lokales Reflow zunächst nur innerhalb einer Box; angrenzende Blöcke nur auf ausdrückliche Option verschieben, Kollisionsgraph und Seitenränder prüfen. Seitenübergreifender Textfluss erst P3. Bei Scan-Edit: Bildhintergrund lokal rekonstruieren nur wenn ausreichend sicher, komplexe Texturen manuell bearbeiten oder Rebuild anbieten. Unveränderte Scans behalten ursprüngliche Bilddaten. Rebuild erzeugt neues PDF; visuelle Abweichungen und unsichere Inhalte sichtbar. Keine Halluzination von Text, Zahlen, Namen.

## 7. OCR und Qualitätsstrategie
1. Pro Region native Extraktion prüfen; leere oder fehlerhafte Textlayer, gescannte und hybride Seiten erkennen. Keine doppelte Textschicht erzeugen. Vorhandene unsichtbare Layer nur kontrolliert ersetzen.
2. Render standardmässig 300 DPI, bei kleinen Glyphen adaptive 400–600 DPI innerhalb Pixelbudget. Koordinatenmatrix sichern. Orientierung/Deskew/Kontrast bedarfsabhängig, Originalbild unberührt.
3. RapidOCR + ONNX CPU, passende lateinische mehrsprachige Gewichte und Wörterbuch explizit pinnen. Modelle und Hashes in Manifest; keine stillen Downloads. Sprache DE/EN/FR/IT in realen Tests nachweisen. Tesseract oder PP-OCR server als optionaler Challenger nur wenn messbar besser; nicht standardmässig mehrere Engines ausliefern.
4. Token-Polygone rücktransformieren, Lesereihenfolge rekonstruieren; Unsicherheiten pro Token anzeigen, Confidence-Schwellen auf Testdaten kalibrieren. Zahlen, IBANs und Vertragswerte niemals automatisch korrigieren. Rechtschreibvorschläge separat.
5. Unsichtbare, durchsuchbare Unicode-Textschicht mit legal einbettbarem Font und Positionsabgleich schreiben. Test: gerenderte Pixel bleiben gleich, Auswahl/Suche funktioniert in mindestens zwei unabhängigen Viewern; gemischte Seiten ohne Duplikate.
6. OCR Jobs asynchron, Fortschritt seitenweise, Cancel ohne Teilmutation; explizit teilweise Ergebnisse übernehmen möglich. Cache keyed by page fingerprint, region, model, preprocessing, language. Keine OCR-Texte dauerhaft ausserhalb Dokument/Recovery ohne Zustimmung.

### Benchmark (Ziele, keine behaupteten Ergebnisse)
Mindestens 30 manuell transkribierte repräsentative Seiten mit DE/EN/FR/IT, Rechnungen, Scans, Tabellen, kleinen Fonts und Mischdokumenten. CER = (Substitutionen+Insertionen+Löschungen)/Referenzzeichen, WER analog; pro Klasse/Engine messen, Zahlen-/Datumsfehler separat, Layout über Lesereihenfolge und Bounding-Box-IoU. Ziel saubere Druckscans CER <=1%, schlechte Scans <=5% als Stretch-Ziel; bei Nichterreichen Fehlerprofil dokumentieren und keine Qualitätsgarantie behaupten. Keine automatische Auswahl nur aufgrund unterschiedlicher unkalibrierter Scores. CPU-Latenz und RAM mitprotokollieren.

## 8. Save, Undo, Sicherheit und Robustheit
- Save Transaktion: Quellfingerprint/externen Dateizugriff prüfen, temporäre Datei im Zielordner schreiben, flush, wiederöffnen und Seiten/Mutationen validieren, erst dann atomarer Replace (Windows Locks/Antivirus abfangen). Bei Fehler Original erhalten und Save As anbieten. Backup optional und transparent; keine unbemerkten Originalkopien bei Redaction.
- Dokumentweite Eigenschaften bei Import/Reorder prüfen: Links, Outlines, AcroForm-Namenskonflikte, Page Labels, Attachments, Metadaten, Tags, Output Intents. Nicht garantiert erhaltbare Features melden; bei riskanter Mutation lieber verweigern. Signierte PDFs vor Änderung warnen; keine Behauptung, Signaturen seien weiter gültig. PDF/A-Konformität nicht ohne Validator garantieren. Verschlüsselung und Berechtigungen explizit erhalten oder Auswahl verlangen.
- Undo: Commands für kleine Änderungen, versionierte disk-backed Snapshots für komplexe Operationen; redo branch bei neuer Mutation verwerfen. Grenzen konfigurierbar (z.B. 50 Aktionen/512 MB als Start), sehr grosse Aktionen mit Warnung. Recovery atomar, private AppData, Crash-Dialog; nicht Original überschreiben. Bei Redaction Recovery/Undo/Backup mit sensiblen Ursprungsdaten explizit behandeln und sichere Löschung auf SSD nicht versprechen.
- Redaction: Markierung ist nicht Entfernung. Explizit Apply, entfernen von Text/Bildern/Pfaden gemäß Auswahl, vollständiger nichtinkrementeller Save mit Garbage Collection, zusätzlich Metadaten, Attachments, versteckte Layer, Formwerte und Kommentare prüfen. Test mit Extraktion, Rohobjektinspektion, unabhängiger Renderprüfung. Keine absolute Sicherheit für beliebige PDFs behaupten; unsupported blockieren. Ausgabe als neue Datei bevorzugen.
- PDF ist untrusted input: keine JavaScript-/Launch-Actions, kein automatisches Öffnen von Anhängen oder URLs, keine Shell-Kommandos aus Dokumentdaten. Passwort nicht loggen. Limits für Seitenpixel, Objektanzahl/Dateigrösse, Dekompression, Worker-Zeit und RAM; bei Überschreitung abbrechen oder kontrolliert reduzieren. Keine untrusted Pickle-Dateien. Native Libraries regelmässig patchen. Temporäre Dateien pro Session mit restriktiven Benutzerrechten; bei Startup alte Session-Caches bereinigen.
- Keine Dokumentinhalte, Pfade oder Passwörter in Standardlogs; Debug-Export opt-in und anonymisieren. Offline-Test mit blockiertem Netzwerk.

## 9. Performance und Qualität (vorläufige Abnahmewerte)
Referenzsystem Windows x64, SSD, 16 GB RAM, 4+ CPU-Kerne, integrierte GPU; tatsächliche Specs protokollieren. Ziel auf typischen Dokumenten: erste Seite <=2 s (50 Seiten/20 MB lokal), Scroll/Zoom ohne lange UI-Blockade (UI-Operationen p95 <100 ms, Rendering asynchron), 1000 Seiten/200 MB ohne Vollrasterisierung, Thumbnail/Tile-LRU initial 256 MB, Worker-Abbruch innerhalb 2 s für kooperative Jobs bzw. kontrollierter Neustart. Keine absoluten Garantien für pathologische PDFs. OCR CPU-Zeit separat messen, Qualität vor Geschwindigkeit. UI niemals auf native Jobs warten lassen. Keine Raster-Neukompression unberührter Bilder.

## 10. Teststrategie und Release Gates
- Unit: Geometrie/Transforms, Command-State, Dirty/Undo, OCR Polygon-Mapping, Model-Migration, IPC Schema. Integration: echte PDF Fixtures, save/reopen, import, page order, text/font, image occurrence, encryption, annotations, form values.
- Golden corpus: selbst generierte/öffentlich lizenzierte PDFs; Dokumente privat nicht ins Repo. Mindestens 30 für P0, 100+ für P2; komplexe Tabellen, Schriften/Subsets, Ligaturen, RTL/CJK, mehrspaltig, Rotationen, CropBox, Transparenz, CMYK, Formulare, Signaturen, beschädigt/verschlüsselt, XObjects, Scan/mixed, grosse Dokumente.
- Visual regression: render vor/nach mit gepinnter Engine und DPI; unveränderte Seiten pixelgleich bei deterministischem Renderer, ausserhalb erwarteter Änderungsmaske keine Abweichungen oberhalb dokumentierter Anti-Aliasing-Toleranz. Zusätzlich Vergleich in unabhängiger Engine (z.B. vorhandener Edge/Acrobat Reader, optional PDFium nur Test). Keine Golden Updates ohne Begründung und Review.
- Native Edit Gate: 20 heterogene Textfälle, mindestens 16 mit sicherer Bearbeitung und verifiziertem unverändertem Umfeld als initiales Ziel; übrige müssen korrekt blockiert werden. Keine stillen Schäden akzeptabel. Fonts/Absätze mit echten Tests belegen; bei Fehlschlag Produktumfang oder Engine neu entscheiden.
- UI: pytest-qt optional, keyboard focus, High DPI, Themen, Mehrfachauswahl, DnD, Dirty state, Fehlerdialoge; manueller Usability-Test durch beide Nutzer mit 10 Alltagsaufgaben. Ziel: Seitenorganisation ohne Anleitung, typische Aktionen <=3 Interaktionen.
- Release: Ruff, Unit/Integration/Visual Tests grün, frischer Windows-10/11 Smoke-Test, Portable-Paket ohne installierte Python-Runtime starten, CPU-OCR offline, Lizenzinventar und entsprechende Quellen vollständig, Upgrade/Rollback, kein offener kritischer Fehler. Ein ungetestetes OS als ungetestet markieren.

## 11. Wartung, Installation und Updates
- uv.lock committet, Python-Minor und Modellversionen pinnen, keine unbeschränkten latest-Abhängigkeiten. `uv sync --locked`, `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`. Extras für dev/OCR, keine unnötigen Pakete. Build auf Windows x64 mit PyInstaller onedir; keine separate Python-Installation für Nutzer. Qt und MuPDF DLLs sichtbar, OCR-Modelle optional als versioniertes Offline-Paket. Build-Flags, VC-Runtime-Bedarf und Lizenzpflichten dokumentieren.
- `bootstrap.ps1` prüft uv/Python und installiert gelockte Entwicklungspakete; `test.ps1` führt Gates aus; `build.ps1` baut ZIP, SHA256, Versionsmanifest, Lizenz-/Quellpaket; `update-deps.ps1` erstellt bewussten Lockfile-Update-Workflow und führt Tests aus, keine automatische Veröffentlichung. Skripte robust bei Pfaden mit Leerzeichen/Unicode; keine globalen Admin-Änderungen.
- Private Releases: ZIP entpacken, EXE starten. Optional später einfacher per-user Installer ohne Admin, Dateizuordnung opt-in. Windows SmartScreen kann bei unsignierten Builds warnen; keine Umgehung von Sicherheitsmechanismen. Kein kostenpflichtiges Code-Signing nötig für den Pilot, Herkunft/Hash prüfen.
- (Ersetzt durch ADR-0009: automatische Updates.) Updates zunächst manuell: neue Version neben alte entpacken, App schliessen, starten, Einstellungen in %LOCALAPPDATA% behalten. Keine Autoupdater-Komplexität, kein Netzbedarf. Rollback durch Start alter Version; Settings-Schema rückwärtsverträglich oder Backup/Migration mit Restore. Optional später Update-Check nur nach Opt-in.
- Monatlich oder bei Security-Advisory Dependencies prüfen; einzelne Updates mit Regressionstest, OCR-Modell nur nach Benchmark tauschen. SBOM/third-party notices und Quellen je Release archivieren. Windows 10 Supportstatus separat beobachten; ungeschützte OS nicht als sicher bezeichnen.

## 12. Roadmap und Exit Criteria
| Phase | Lieferung | Exit Gate |
|---|---|---|
| 0 | Spike für Engine, OCR, Packaging, Lizenz | Windows-Testmatrix, native Edit Gate, OCR Baseline, onedir smoke; ADR bestätigen |
| 1 | Viewer + Page Organizer + Save/Undo | V01–05/P01–02/S01–02; 30 Fixtures, Crash Recovery |
| 2 | Native Alltagseditor | E01–06/A01/P03–05/V06/X01; keine stillen Layoutschäden; unsupported transparent |
| 3 | Searchable OCR + Review + Scanregion | O01–04; CER/WER Benchmark, offline, Originalbild erhalten wo zugesagt |
| 4 | Smart Edit | E07–08; Absatz-Reflow, Kollisionserkennung, Font-Fallback, Undo und Visual Gate |
| 5 | Advanced | Priorisierung nach Nutzung: Redaction-Gate, Formulare, Vergleich, Batch, Tabellen, Rebuild |

A02 Redaction erst freigeben wenn eigener Security Gate bestanden; kann parallel zu Phase 2 entwickelt werden. Keine Zeit-/Aufwandszusage; Word-ähnliche universelle Bearbeitung bleibt Forschungsrisiko. Bei Zielkonflikten Originaltreue und Transparenz über Featureumfang priorisieren.

## 13. Phase 0 — konkrete Aufgaben für Claude Code
1. `docs/adr/0001-stack.md` mit Lizenzannahmen, Windows-Matrix, Paketversionen und Alternativen erstellen; keine bezahlte Library installieren.
2. Minimales Projekt, lockfile, Ruff/pytest und Skripte erstellen; Versionen anhand tatsächlich verfügbarer kompatibler Wheels ermitteln.
3. Fixtures programmgesteuert erzeugen: Unicode, Subset-Font, mehrzeilig, zweispaltig, überlappende Bilder, mehrfach referenzierte Bilder, Rotation/Crop, Scan. Keine privaten PDFs.
4. Spike: PyMuPDF render/insert/reorder/save; gezielte Textentfernung und Einfügung ohne Nachbaränderung; Failure cases protokollieren. Kein echter Redaction-Claim.
5. Spike: RapidOCR DE/EN/FR/IT offline, Modellmanifest und Benchmark, searchable layer. CPU und Windows-Packaging testen.
6. Spike: PySide6 minimaler Tab-Viewer mit Zoom/Selection und Worker-Prozess. PyInstaller onedir auf sauberem Windows testen.
7. Ergebnisreport mit PASS/FAIL/NOT RUN, Logs, Messwerten, Screenshots und Entscheidungsempfehlung. Keine Phase 1 starten, bevor zentrale Risiken belegt oder explizit akzeptiert sind.

## 14. Referenzen (technische Ausgangsbasis)
- PyMuPDF API: https://pymupdf.readthedocs.io/en/latest/page.html
- PyMuPDF Lizenz: https://pymupdf.io/licensing
- Qt for Python: https://doc.qt.io/qtforpython-6/
- Qt Lizenz: https://doc.qt.io/qt-6/licensing.html
- Qt Packaging: https://doc.qt.io/qtforpython-6/deployment/deployment-pyinstaller.html
- RapidOCR: https://github.com/RapidAI/RapidOCR
- Modelllizenzen: https://github.com/RapidAI/RapidOCR/blob/main/python/MODEL_LICENSES.md
- PaddleOCR: https://github.com/PaddlePaddle/PaddleOCR
- ONNX Runtime: https://github.com/microsoft/onnxruntime
- PDFium API: https://pdfium.googlesource.com/pdfium/+/main/public/fpdf_edit.h
- QPDF: https://github.com/qpdf/qpdf
- AGPL: https://www.gnu.org/licenses/agpl-3.0.html
- Python Windows: https://docs.python.org/3.13/using/windows.html
- uv: https://docs.astral.sh/uv/
- PyInstaller: https://pyinstaller.org/

Diese Spezifikation ist ein Architektur- und Produktentwurf, keine implementierte Software. Bibliotheken wurden dokumentarisch evaluiert, nicht praktisch auf Windows gebenchmarkt. Exakte Versionspins, Modellqualität, Lizenzinventar und Windows-Kompatibilität sind Phase-0-Deliverables.
