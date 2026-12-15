# mail_reply_drafts.py – Stand & Fähigkeiten (vor Nachrechnungs-Erweiterung)

## Aktueller Leistungsstand
- Verbindet sich per IMAP (`imap.gmail.com`) mit `londondenver@gmail.com` und erkennt Zielordner (`Drafts` / `[Google Mail]/Entw&APw-rfe`) sowie `Sent` (`[Google Mail]/Gesendet`) dynamisch.
- Filtert Newsletter, System-/Bulk-Mails sowie unadressierte Erstkontakt-Mails vorab aus; verarbeitet bereits beantwortete Threads (`prev=True`) oder namentlich an Arnulf gerichtete Nachrichten (`named=True`).
- Zweistufige LLM-Pipeline über LM Studio (`http://192.168.178.126:1234/v1`, Modell `google/gemma-4-e4b`): Stufe 1 (Triage + Kontext-Zusammenfassung) und Stufe 2 (Antwortentwurf mit `In-Reply-To`, `References` und Zitatverlauf).
- Nutzt `mail_index.sqlite` (`messages` über `msg_key` und `attachments`) sowie Live-Treffer aus `[Google Mail]/Gesendet` und protokolliert verarbeitete Nachrichten in `reply_state.sqlite`.

## Geltungsbereich / Beschränkung auf einzelne E-Mails
- Das Skript arbeitet derzeit **einzeln nachrichtenzentriert** (schleifenweise über abgerufene `INBOX`-Nachrichten) und nutzt dabei nur einen begrenzten Ausschnitt aus `Gesendet` (`TO <Absender>` bzw. erstes Betreffwort, gekürzte Auszüge) sowie stichwortbasierte Treffer aus `mail_index.sqlite`.
- Es führt noch **keine strukturierte Positions-/Salden-Nachrechnung** über mehrere Rechnungsnummern (`INV-...`), Statements anderer Absender/Personen (z. B. *5 Year Statement* von Dean) und frühere Zahlungsbelege aus.

## Offene Bedenken & Risiken
- **Unvollständiger Beleg-/Zahlungsabgleich:** Wenn zu einem Betrag (wie hier `584,76 €`) eine frühere Teilzahlung/Überweisung (z. B. `450,00 €` vom 18.11.2025 zu `INV-0674`) oder ein Statement von einer anderen Person vorliegt, kann die KI ohne gezielte Nachrechnung auf einen älteren/anderen Betrag verweisen (wie `546,00 €` zu `INV-0740`) oder nach der Herkunft fragen, statt direkt auf die bereits geleistete Zahlung und anzuhängende PDF-Belege hinzuweisen.
- **Lokal laufender LM-Studio-Endpunkt:** Abhängig von Erreichbarkeit, LAN-Freigabe (`Serve on Local Network`) und Context-Window-Größe des Modells (`google/gemma-4-e4b`) auf dem Windows-Rechner (`192.168.178.126:1234`).
- **Kein automatisches Anhängen von PDFs:** Entwürfe werden als Text mit `[KI-Hinweis ...]` erzeugt; passende PDF-Belege müssen aktuell noch manuell angehängt und der Hinweis vor dem Senden entfernt werden.
