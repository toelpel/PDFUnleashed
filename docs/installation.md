# Installation und Verteilung

`PDF-Unleashed-Setup.exe` installiert das Programm mit einem Doppelklick für den eigenen Benutzer, ohne
Administratorrechte. Für Firmen, Schulen und Skripte versteht es die üblichen Optionen der
Kommandozeile. Sie beginnen mit `/` oder `-`; Gross- und Kleinschreibung spielen keine Rolle.

## Optionen

| Option | Bedeutung |
|---|---|
| `/quiet` | Ohne Fenster und ohne Fragen. Gleich: `/S`, `/silent`, `/verysilent`, `/qn` |
| `/passive` | Zeigt nur den Fortschritt, fragt nichts und schliesst sich danach. Gleich: `/qb` |
| `/dir="Ordner"` | Installationsordner. Gleich: `/D=Ordner` (auch ohne Anführungszeichen, wie bei NSIS), `INSTALLDIR=`, `/targetdir=` |
| `/currentuser` | Nur für den aktuellen Benutzer, in `%LOCALAPPDATA%\Programs\PDF Unleashed` (Standard) |
| `/allusers` | Für alle Benutzer, in `%ProgramFiles%\PDF Unleashed`, mit Startmenü und Registrierung für alle. Braucht Administratorrechte; im Fenster fragt Windows danach |
| `/desktop`, `/nodesktop` | Verknüpfung auf dem Desktop (mit `/allusers` auf dem öffentlichen Desktop). Im Fenster vorgewählt, still nicht |
| `/nostartmenu` | Kein Eintrag im Startmenü |
| `/noassoc` | Nicht unter «Öffnen mit» und in den Standard-Apps von Windows anbieten |
| `/noupdates` | Keine automatischen Updates und keine Suche danach. Updates verteilt dann die IT |
| `/noai` | KI-Funktionen ausschalten: Sie erscheinen nicht, und es werden keine Modelle geladen |
| `/lang=de\|fr\|it\|en` | Sprache des Programms, solange ein Benutzer keine eigene wählt |
| `/models=all` oder `/models=meaning,personal,assistant` | KI-Modelle gleich mitinstallieren, in den Programmordner, für alle Benutzer. `assistant` bringt `meaning` mit |
| `/modelsource="Ordner"` | Die Modelle von dort statt aus dem Internet laden, z. B. von einer Netzwerkfreigabe. Aufbau: `Ordner\meaning\model.onnx` usw., wie unter `%LOCALAPPDATA%\PDFUnleashed\models`. Jede Datei wird mit ihrer Prüfsumme verglichen |
| `/closeapps` | Ein laufendes PDF Unleashed schliessen; bei ungespeicherten Änderungen fragt es nach |
| `/launch` | Nach der Installation starten |
| `/log="Datei"` | Protokoll schreiben (wird angehängt) |
| `/dryrun` | Nichts installieren, nur prüfen und ins Protokoll schreiben, was geschähe |
| `/help`, `/?` | Diese Übersicht anzeigen |

`/norestart` wird angenommen und hat keine Wirkung: Es braucht nie einen Neustart.

## Rückgabewerte

| Code | Bedeutung |
|---|---|
| 0 | Installiert |
| 32 | PDF Unleashed läuft noch; mit `/closeapps` wird es geschlossen |
| 87 | Unbekannte oder unvollständige Option, unbekannte Sprache oder Modell, oder der gewählte Ordner enthält schon andere Dateien (er wird nie ersetzt) |
| 740 | `/allusers` ohne Administratorrechte |
| 1602 | Im Fenster abgebrochen |
| 1603 | Installation oder Laden der Modelle nicht möglich; Einzelheiten im Protokoll |

## Beispiele

```bat
:: still, für den aktuellen Benutzer, mit Protokoll
PDF-Unleashed-Setup.exe /quiet /log="%TEMP%\pdfunleashed.log"

:: für alle Benutzer, ohne Updates und KI, französisch
PDF-Unleashed-Setup.exe /quiet /allusers /noupdates /noai /lang=fr

:: mit allen KI-Modellen von einer Freigabe, ohne Internet
PDF-Unleashed-Setup.exe /quiet /allusers /models=all /modelsource="\\server\software\pdfunleashed-models"

:: eigener Ordner, ohne Startmenü und ohne «Öffnen mit»
PDF-Unleashed-Setup.exe /S /D=D:\Werkzeuge\PDF Unleashed /nostartmenu /noassoc
```

Mit winget: `winget install toelpel.PDFUnleashed --silent --location "D:\Werkzeuge\PDF Unleashed"`.

## Entfernen

Unter Einstellungen › Apps, oder ohne Fragen mit dem Befehl, den Windows unter
`…\Uninstall\PDFUnleashed\QuietUninstallString` kennt (in `HKCU` bzw. bei `/allusers` in `HKLM`):

```bat
"%LOCALAPPDATA%\Programs\PDF Unleashed\runtime\pythonw.exe" -m pdfunleashed.app --uninstall --quiet
```

Rückgabe: 0 entfernt, 32 läuft noch. Nicht gespeicherte Arbeitskopien bleiben immer erhalten. Bei
`/allusers` bleiben die Einstellungen der einzelnen Benutzer in deren Profil.

## Updates

Eine Installation für den eigenen Benutzer aktualisiert sich selbst (abschaltbar, siehe
[ADR-0009](adr/0009-updates.md)) und behält dabei Ordner, gewählte Optionen, Vorgaben und
mitinstallierte Modelle. Eine Installation für alle Benutzer meldet neue Versionen nur; die IT
installiert sie, indem sie das neue Setup mit denselben Optionen nochmals ausführt.
