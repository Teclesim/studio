# Session-Dokumentation & A42-Spezifikation (`mail_web.py`)

## 1. Heute umgesetzte Änderungen
* **Betrieb auf Port 8080:** `mail_web.py` läuft als Host-Prozess auf `plattserver` (`0.0.0.0:8080`) mit `mail_index.sqlite`.
* **Patch- & Syntax-Stabilisierung:** Bereinigung von `{` / `}` im `<script>`-Block der Python-f-Strings sowie Prüfung via `py_compile`.
* **Konten- & Jahresfilter:** Dynamische Jahresermittlung (neueste Jahre zuerst) und alle Postfächer.
* **Original-E-Mail-Ansicht (`/mail` & `/raw`):** Pill-Button `✉️ Original-Mail`, Pfad-Mapping (`/workspace/...`), HTML-Ansicht im isolierten `<iframe>` mit Tab-Umschalter auf **Nur Text** sowie Rohdatei-Download (`/raw`).
* **E-Mail-Stack (`📚 Stack (N)`):** Gruppierung zusammengehöriger Treffer nach bereinigtem Betreff mit aufklappbaren Details (`<details>`).
* **KI-Quellen & Caching (`search_cache`, `ai_cache`):** Nummerierte Quellen-Pills in der KI-Auswertung sowie persistentes SQLite-Caching für Suchtreffer und KI-Antworten inklusive `↻ Neu berechnen`.

## 2. Verweis auf A42-Spezifikation
Siehe `docs/A42_FILTER_AND_CACHE.md` für die kompakte Spezifikation von Filter-Pipeline, `search_cache` und `ai_cache`.
