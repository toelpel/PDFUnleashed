# Start with Claude Code

Copy PRD.md and CLAUDE.md to the root of a new Git repository. Open Claude Code there and use the following prompt:

> Lies PRD.md und CLAUDE.md vollständig. Implementiere zunächst ausschliesslich Phase 0. Prüfe die vorgeschlagene Architektur, Lizenzbedingungen und tatsächlich verfügbaren Windows-x64-Dependencies. Erstelle das minimale Projekt mit reproduzierbarem Setup, Lockfile, automatisierten Tests und den beschriebenen technischen Spikes für native Textbearbeitung, OCR und Windows-Packaging. Führe alle in der verfügbaren Umgebung möglichen Tests tatsächlich aus. Dokumentiere nicht ausführbare Windows-Tests als NOT RUN und liefere die konkreten Befehle für meinen Windows-PC. Priorisiere die Integrität des PDFs und geringe Wartungskosten. Keine kostenpflichtigen Dependencies und keine Cloud-Dienste. Erstelle abschliessend docs/phase-0-report.md mit gemessenen Ergebnissen, Problemen und einer Empfehlung zur Freigabe von Phase 1. Beginne nicht mit dem vollständigen Editor, bevor die technischen Risiken geklärt sind.

Hinweis: Phase 0 ist ein bewusstes Architektur-Gate, kein fertiges Produkt. Die Lizenzentscheidung AGPL-3.0 muss vor Weitergabe bestätigt werden.
