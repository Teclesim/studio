Auftrag V6 – Saubere lokale Git-Versionierung, GitHub / TekleSim-Prüfung & arc42-Architekturdokumentation:
Arbeitet selbstständig und ergänzt den Arbeitsstand aus V3–V5 um saubere Versionshistorie, Remote-/GitHub-Prüfung und eine vollständige arc42-Dokumentation.

1. Lokales Git, Versionierung & GitHub / TekleSim:
   - Prüft in /workspace/mail-tools (und relevanten Unterordnern) git status, git remote -v und vorhandene Tools/Skripte/Remotes (inklusive ob "TekleSim" als Remote, CLI, Skript oder Workflow irgendwo im System/Workspace existiert).
   - Initialisiert bei Bedarf ein sauberes Git-Repository mit sinnvoller .gitignore (keine großen Rohdaten, temporären Logs oder Geheimnisse).
   - Führt nach jedem abgeschlossenen Arbeitspaket saubere git commit-Schritte mit nachvollziehbaren Commit-Messages und Versions-/Meilenstein-Tags (z. B. v0.3-ui-filter, v0.4-steuer-tags, v0.5-kalender-stacks) aus.
   - Versucht git push auf konfigurierte Remotes; falls ein Push wegen fehlender Zugangsdaten, Netzwerk-/Container-Rechten oder eines noch nicht eingerichteten Remotes (z. B. GitHub oder TekleSim) nicht möglich ist, dokumentiert exakt, was fehlt, und lässt alles sauber lokal committet und push-bereit zurück.

2. Vollständige Dokumentation nach arc42:
   - Erstellt im Repository eine strukturierte Dokumentation im arc42-Stil (z. B. unter /workspace/mail-tools/docs/arc42/ oder ARC42.md + Kapiteldateien), die beschreibt, was die Anwendung alles kann und wie sie aufgebaut ist:
     * 1. Aufgabenstellung, Ziele & Stakeholder (Beleg-Suche 2020–2026, Steuer-Tags, @gmail-Fächer, Beträge/Balkendiagramm, Gmail-Mailstacks, E-Mail-Kalender)
     * 2. Randbedingungen (NAS plattserver, Docker studio-agent, SQLite, LM Studio / GeForce-GPU, lokale/netzwerkgebundene Nutzung)
     * 3. Kontextabgrenzung (E-Mail-Postfächer mail-inbox*, SQLite-Index, LM Studio API, Browser-UI, optionales Git/GitHub)
     * 4. Lösungsstrategie
     * 5. Bausteinsicht (Web-App, Ingest/KI-Pipeline, Kalender-/Thread-Logik, Datenbankschema)
     * 6. Laufzeitsicht (Batch-Verarbeitung, KI-Extraktion, Such- & Filterabfragen, Kalender- & Stack-Ansichten)
     * 7. Verteilungssicht (Host/NAS vs. Container vs. LM-Studio-Rechner, Ports)
     * 8. Querschnittskonzepte (Filter/Tags, Fehler-/Timeout-Handling, Versionierung, Tests)
     * 9. Architekturentscheidungen (inkl. Begründungen und offener Punkte)
     * 10. Qualitätsszenarien
     * 11. Risiken und technische Schulden (inkl. offener Git/Push-Punkte)
     * 12. Glossar (Fachbegriffe wie Contribution, Mailstack, Steuer-Tag etc.)
   - Haltet die arc42-Dokumentation bei weiteren Änderungen aktuell und committet sie mit.

3. Konkretes Ziel-Repository für Git & GitHub (Teclesim/studio):
   - Das maßgebliche GitHub-Repository ist https://github.com/Teclesim/studio (im Container bereits unter /workspace/studio geklont und als Rig "studio" in Gas City registriert).
   - Synchronisiert die Codebasis (inkl. mail-tools, Tests, Konfigurationen und docs/arc42/) sauber mit /workspace/studio, achtet darauf, dass keine sensiblen Daten (E-Mail-Inhalte, SQLite-Datenbanken, Tokens/Passwörter) in .gitignore rutschen bzw. committet werden, und pusht fertige Zwischenstände sowie Meilenstein-Tags regelmäßig nach origin main in https://github.com/Teclesim/studio.
