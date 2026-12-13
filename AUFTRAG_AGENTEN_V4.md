Großauftrag V4 – Steuererklärungs-Recherche, Intelligentes Tag-System in der UI & Git/GitHub-Synchronisation:
Arbeitet selbstständig, erweitert das bestehende System (mail_web.py, SQLite, KI-Klassifizierung) und dokumentiert alle Zwischenstände sauber im Ticket sowie über Git/GitHub.

1. Recherche & Taxonomie für die deutsche Einkommensteuererklärung:
   - Recherchiert (über Web-Suche/Internet im Container, falls verfügbar, sonst fundiert aus dem deutschen Steuerrecht) die relevanten Bereiche und Anlagen einer deutschen Einkommensteuererklärung:
     * Werbungskosten (Anlage N: Arbeitsmittel, Fortbildung, Homeoffice, Fahrtkosten, Kontoführung, Fachliteratur)
     * Vermietung und Verpachtung (Anlage V: Instandhaltung, Reparaturen, Hausgeld/Verwaltung, Nebenkosten, AfA, Zinsen, Grundsteuer, Ferienwohnung/Ausland)
     * Sonderausgaben (Vorsorgeaufwendungen, Versicherungen, Spenden, Kirchensteuer, Kinderbetreuung, Schulgeld)
     * Außergewöhnliche Belastungen (Krankheitskosten, Arzt/Zahnarzt, Medikamente, Brille, Kur, Pflege, Behinderung, Unterhalt)
     * Haushaltsnahe Dienstleistungen & Handwerkerleistungen (§ 35a EStG: Schornsteinfeger, Reinigung, Garten, Wartung Heizung/Aufzug, Reparaturen im Haushalt)
     * Kapitalerträge (Anlage KAP) & Sonstige steuerrelevante Belege
   - Erstellt daraus einen strukturierten Steuer-Kategorien- und Tag-Plan (inkl. Unter-Tags, typischer Signalwörter und Absetzbarkeits-Hinweisen) und hinterlegt diesen als Referenz in der Datenbank/Konfiguration sowie im Beads-Ticket.

2. Tagging-Oberfläche & KI-Tag-Vorschläge in mail_web.py:
   - Erweitert die Datenbank (SQLite) um ein flexibles Tag-System für Belege/E-Mails:
     * Unterschied zwischen "KI-vorgeschlagene Tags" (automatisch durch LM Studio / Regeln erkannt, inkl. Begründung/Relevanz für welche Steuer-Anlage) und "Bestätigte / manuell vergebene Tags" (vom Nutzer in der Oberfläche gesetzt, entfernt oder ergänzt, z. B. "Steuer 2025 erledigt", "Anlage V", "Außergewöhnliche Belastung", "§35a Handwerker", "Prüfen").
   - Baut in mail_web.py eine komfortable Tag-Verwaltung direkt in die Übersicht und Detail-/Tabellenansicht ein:
     * Sichtbare Tag-Badges an jedem Beleg (farblich unterschieden: Vorschlag vs. bestätigt).
     * Direktes Hinzufügen, Bestätigen (1-Klick-Übernahme eines KI-Vorschlags) und Entfernen von Tags direkt in der Web-UI ohne Umwege.
     * Mehrfach-Filter nach Steuer-Tags und Steuer-Anlagen in der Suchmaske.

3. Laufende Git-Commits & GitHub-Push aller Zwischenstände:
   - Prüft in /workspace/mail-tools (und ggf. /workspace/my-city), ob ein Git-Repository und ein GitHub-Remote konfiguriert sind (git status, git remote -v).
   - Richtet sauberes Git-Tracking ein (mit .gitignore für große Roh-Postfächer, SQLite-Datenbanken oder Geheimnisse/Tokens, falls nicht schon vorhanden) und stellt sicher, dass nach jedem abgeschlossenen Teilpaket ein sauberer git commit mit aussagekräftiger Commit-Message erfolgt und per git push auf GitHub veröffentlicht wird.
   - Falls für git push noch Zugangsdaten/SSH-Key fehlen sollten, dokumentiert dies klar im Ticket, committet lokal weiter und hält alles push-bereit.

4. Tests & Neustart:
   - Ergänzt automatisierte Tests in test_mail_web.py für die Steuer-Tags, KI-Vorschläge, UI-Tag-Aktionen (Hinzufügen/Bestätigen/Entfernen) und Steuer-Filter.
   - Prüft die Syntax (py_compile), startet mail_web.py auf Port 8080 sauber neu und führt alle Tests grün aus.
