Großauftrag V3 – Sichtbarer UI-Fortschritt, Filter-Konzept, Fokus 2020–2026 & GPU-Auslastung:
Arbeitet selbstständig, prüft den aktuellen Zustand auf http://127.0.0.1:8080/ und liefert zügig sichtbare Verbesserungen in der Web-UI (mail_web.py), der SQLite-Datenbank und den automatisierten Tests.

1. Sofortige UI-Bereinigung & sichtbarer Fortschritt in mail_web.py:
   - Entfernt bzw. ersetzt den veralteten Button "Steuerjahr-Schnellwahl: 2016" durch sinnvolle Schnellfilter für die Jahre 2020 bis 2026 (inkl. klarem Reset / "Alle Jahre 2020–2026").
   - Zeigt oben gut sichtbar an: wie viele E-Mails und Anhänge insgesamt in der SQLite-Datenbank liegen, wie viele bereits durchsuchbar/KI-beschrieben sind und für welche Zeiträume Daten vorhanden sind (damit bei 0 Treffern sofort klar ist, warum).
   - Zeigt Fächer mit dem Teil vor @gmail an (z. B. benutzername aus benutzername@gmail.com) und ergänzt eine View für neu angekommene E-Mails pro Fach sowie Statistiken für die letzten 7 Tage und 30 Tage und eine Verlaufskurve, filterbar u. a. nach "Rechnungen".

2. Filter- & Tag-Konzept wie in Outlook/Gmail + eigene Suchfelder:
   - Erstellt im Ticket bzw. in der UI einen strukturierten Plan, welche Filter, Tags und Schnellansichten die Suche noch hilfreicher machen.
   - Baut direkt Filter/Suche ein für:
     * Beträge / Ausgaben (z. B. exakter oder ungefährer Betrag, Min/Max-Betrag, Währung, Rechnungen & Bestellbestätigungen).
     * Absender und Empfänger (filterbar in der Datenbank und UI).
     * Steuererklärungs-Status / Tags (z. B. Tag/Filter "In Steuererklärung verwendet" / Betrag oder Status in Steuererklärung).
     * Spezifische Themen & Personen: Griechenland / Ferienwohnung / laufende Beiträge ("Contribution"), Personenfilter (z. B. "Flora", "Dean", um gesendete/empfangene Mails nachzuvollziehen) sowie Überweisungsbelege.

3. Fokus auf die Jahre 2020–2026 & KI-Inhaltsbeschreibung / Betragsextraktion:
   - Konzentriert das Einlesen, Klassifizieren und Beschreiben prioritär auf die Jahre 2020 bis 2026 (ab 2020 aufwärts).
   - Extrahiert per lokaler KI (LM Studio / GeForce-Rechner) präzise Inhaltsbeschreibungen, Beträge, Währung, Absender/Empfänger, Belegart (Rechnung, Bestellbestätigung, Überweisungsbeleg, Contribution) und speichert alles strukturiert in SQLite.

4. Kontinuierliche Auslastung der lokalen KI (GeForce-Rechner):
   - Richtet die Batch-Verarbeitung so ein, dass der GeForce-Rechner (LM Studio) ohne lange Leerlaufpausen mit offenen Batches (2020–2026, Anhänge, Inhaltsbeschreibungen, Beträge) versorgt wird, mit sauberem Retry/Timeout-Handling und Fortschrittsanzeige.

5. Echte UI- & API-Tests + sauberer Neustart:
   - Schreibt und startet automatisierte Tests (z. B. test_mail_web.py), die prüfen, dass "2016" nicht mehr als alter Platzhalter klebt, Filter (2020–2026, Betrag, Absender/Empfänger, Kategorie "Rechnungen", Personen/Themen, @gmail-Fächer) funktionieren und mail_web.py auf Port 8080 sauber neu gestartet läuft.
