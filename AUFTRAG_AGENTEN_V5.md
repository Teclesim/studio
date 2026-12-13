Großauftrag V5 – E-Mail-Kalender-App, Gmail-Konversations-Stacks, Monats-Balkendiagramm für Beträge & KI-Anhangs-/Bildbeschreibung:
Arbeitet selbstständig, erweitert das System rund um /workspace/.mail-index/mail_index.sqlite und /workspace/mail-tools, pusht Zwischenstände regelmäßig per Git/GitHub und liefert saubere, automatisierte Tests.

1. Eigenständige Kalender-Ansicht & Termin-Extraktion aus E-Mails (Google-Kalender-Stil):
   - Baut eine eigene Kalender-Anwendung bzw. einen eigenen Kalender-Tab/Service (z. B. unter /calendar in mail_web.py oder auf einem eigenen Port wie 8081 mit direkter Navigation zwischen Beleg-Suche und Kalender), gestaltet im klaren Google-Kalender-Design (Monatsraster, Zeitstrahl/Agenda-Liste, Vor-/Zurück-Navigation, Tages-/Monatsdetails).
   - Extrahiert aus E-Mails (per lokaler KI LM Studio + Parser für .ics-Anhänge, Betreff, Text und Google-Terminerinnerungen) alle erkennbaren Termine, Aufenthalte und Ortsangaben in Vergangenheit und Zukunft (z. B. "Termin in Nürnberg", Hotel-/Reisebuchungen, Werkstatt-/Arzttermine, Google-Kalender-Benachrichtigungen).
   - Speichert Termine strukturiert in SQLite (event_date, end_date, title, location, source_message_id, account, event_type, summary) und verlinkt jeden Kalendereintrag direkt zur auslösenden E-Mail bzw. dem Mailstack.

2. Gmail-ähnliche Mailstacks / Konversationsverläufe (Threading):
   - Verknüpft zusammengehörige E-Mails in SQLite über Message-ID, In-Reply-To, References sowie normalisierte Betreffs (Re:, Aw:, Fwd:, WG:) und Teilnehmer zu einem thread_id / Mailstack.
   - Baut in der Such- und Detailansicht (im sauberen Gmail-Karten-/Thread-Stil) eine Stack-Anzeige:
     * Jeder Treffer zeigt an, wie viele Nachrichten zum selben Verlauf gehören (z. B. Badge "4 Nachrichten im Verlauf").
     * Klick öffnet die komplette Gmail-ähnliche Konversationsansicht mit allen chronologisch gestapelten E-Mails und Anhängen dieses Verlaufs.

3. Zeitachsen-Balkendiagramm für Beträge (Monats-/Jahresübersicht):
   - Ergänzt eine interaktive Zeitachsen-Ansicht (Balkendiagramm pro Monat/Jahr im Google-Analytics/Material-Stil), die zeigt, welche Beträge in welchem Monat in den E-Mails/Anhängen vorkamen.
   - Filterbar nach Konto (Teil vor @gmail), Kategorie/Steuer-Tag (z. B. Rechnungen, Vermietung, Außergewöhnliche Belastungen) und Suchbegriff – inklusive Klick auf einen Monatsbalken, um direkt die zugehörigen E-Mails/Belege dieses Monats anzuzeigen.

4. KI-Beschreibung von Anhängen, PDFs & Bildern (GeForce-Rechner / LM Studio):
   - Stellt sicher, dass neben E-Mail-Texten und PDFs auch Bild-Anhänge (JPG/PNG/WebP via OCR/Tesseract oder Vision-Endpunkt von LM Studio) untersucht werden.
   - Speichert für jeden Anhang und jede E-Mail eine prägnante KI-Inhaltsbeschreibung sowie extrahierte Beträge/Währungen in SQLite, damit Volltextsuche und Betragssuche beides zuverlässig finden.

5. Git/GitHub-Synchronisation, Tests & Neustart:
   - Dokumentiert Zwischenstände und commits sauber in Git/GitHub.
   - Schreibt automatisierte Tests (für Kalender-Ansicht, Mailstacks/Threads, Betrags-Balkendiagramm und Anhangs-Suche) und startet die Web-Oberfläche sauber neu.
