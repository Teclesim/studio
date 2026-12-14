# A42-Dokumentation: Filter & Cache (`A42-FILTER-CACHE`)

* **Komponente:** `mail_web.py` mit SQLite-Datenbank `mail_index.sqlite`.
* **Filter (`account`, `category`, `unclassified`, `date_from`, `date_to`, `q`, `sort`, `page`, `per_page`):** Grenzt Treffer nach Konto, Kategorie, Zeitraum, Stichwort, Sortierung und Seite ein.
* **Such-Cache (`search_cache`):** Cached `total_rows` und `items_json` unter einem SHA-256-Schlüssel aus allen Filter-, Sortier- und Paginierungsparametern.
* **KI-Cache (`ai_cache`):** Cached die LM-Studio-Antwort unter einem SHA-256-Schlüssel aus `model`, `q`, Zeitraum und Filterauswahl (`⚡ Aus Cache` bei Treffer, `✨ Neu erzeugt & gespeichert` bei Neuaufbau).
* **Neuberechnung:** Über `↻ Neu berechnen` (`refresh_ai=1` / `refresh_search=1`) wird der Cache-Eintrag gezielt aktualisiert.
