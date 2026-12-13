Übernehmt selbstständig die Diagnose, Reparatur, Weiterentwicklung und automatisierte Testung der Beleg- & Anhangs-Suche (mail_web.py, mail_ingest.py, mail_ai.py). Arbeitet eigenständig in einem geschlossenen Loop aus Analyse, Fix, Neustart und Test.

1. Suche, Zeitraum & Konten in mail_web.py prüfen und reparieren:
   - Prüft die Tabellen messages und attachments in /workspace/.mail-index/mail_index.sqlite (Host: /volume1/docker/studio-agent/workspace/.mail-index/mail_index.sqlite) sowie vorhandene Konten und Datumsbereiche.
   - Stellt sicher, dass Suchen & Filtern (Von/Bis-Datum, Steuerjahr-Schnellwahl, Konten-Checkboxen, Kategorie-Checkboxen, Stichwortsuche, Sortierung, Seitenwechsel) zuverlässig neu auswerten und keine JS-/HTML-Fehler auftreten.
2. Weitere Maildirs (/workspace/mail-inbox*) & Klassifizierung:
   - Prüft weitere Konten/Anhänge und führt inkrementelle mail_ingest.py- und mail_ai.py-Läufe in sinnvollen Batches durch.
3. Automatisierte Tests schreiben & ausführen:
   - Erstellt ein Testskript (z. B. test_mail_web.py), testet Filter, Zeitraum, Konten, Stichwörter, Pagination und Anhangs-Auslieferung (/files/..., /12m/...) auf Port 8080, startet mail_web.py nach Änderungen sauber neu und führt die Tests bis zum grünen Ergebnis aus.
4. Liefert am Ende einen kurzen Bericht zu Ursache, Änderungen und Testergebnissen.
