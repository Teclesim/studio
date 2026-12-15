# Mail-Pipeline & Web-App: Stabilitaet, Filter, Monitoring & UI

## 1. Schutz vor Haengern & Blockaden
- Parallelitaetskontrolle (`flock` / PID-Pruefung) fuer Ingest, Sent-Ingest und Klassifizierung.
- SQLite `WAL`-Modus, `timeout=60.0` und `PRAGMA busy_timeout=60000;`.
- Feste Timeouts fuer IMAP (`imap.gmail.com`) und LM Studio (`http://192.168.178.126:1234/v1`).
- Retry mit Backoff und Skip-Markierung (`skipped_error` / `skipped_too_large` / `skipped_unsupported`), damit einzelne Problemdateien die Schleife nicht blockieren.
- Laufzeitgrenzen (`timeout`) und Watchdog-Pruefung auf Log-Fortschritt.

## 2. Anhangs-Filter & Groessenlimits
- **PDF (`.pdf`):** aktiv, max. **50 MB**.
- **Bilder (`.jpg`, `.jpeg`, `.png`, `.webp`, `.tif`, `.tiff`, `.gif`):** aktiv, max. **20 MB**.
- **Text / HTML / CSV / XML / JSON / MD:** aktiv (gekuerzt), max. **10 MB**.
- **Office (`.docx`, `.xlsx`, `.odt`, `.ods`):** optional aktiv, max. **25 MB**.
- **Ausgeschlossen:** Audio/Video (`.mp3`, `.wav`, `.mp4`, `.mov`, `.mkv`, ...), Kalender/Kontakte/Signaturen (`.ics`, `.vcf`, `.p7s`, `.asc`), Archive/Binaerdateien (`.zip`, `.rar`, `.7z`, `.tar`, `.gz`, `.exe`, `.bin`, ...).

## 3. Gesundheits-Check, Heartbeat-Mail & Alarmierung
- **Taegliche Heartbeat-Mail (`londondenver@gmail.com`):** 1x taeglich Kurzbericht mit Kennzahlen, letztem Laufstatus, LM-Studio-Check und eingebetteter Grafik/Balkenansicht.
- **Stoerungs-Alarm (`londondenver@gmail.com`):** Gedrosselte Benachrichtigung (z. B. max. alle 4h pro Fehlerart) bei Ausfaellen oder haengenden Jobs.

## 4. Weboberflaeche (`mail_web.py`) & Open-Source-Dashboards
- **Ampel (`Gruen` / `Gelb` / `Rot`)** in `mail_web.py` + Statusuebersicht der Komponenten.
- **Sent-Einbindung & kompakte Konto-Labels** (z. B. `London`, `Samsung`) mit Filter-Checkboxen.
- **Open-Source-Dashboards:** **Grafana** (OSS, kostenlos; optional mit Prometheus/Loki), **Uptime Kuma** (Endpoint-/Status-Ampeln) und **Netdata** (Systemmetriken).
