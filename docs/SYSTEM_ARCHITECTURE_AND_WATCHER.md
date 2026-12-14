# Systemuebersicht: Mail-Toolchain, Caching & Gas-City-Watcher

## 1. Architektur- & Ablaufdiagramm

```mermaid
flowchart TD
    INGEST["Nachtlauf: mail_ingest.py & mail_ai.py"] -->|klassifiziert| DB[("SQLite: mail_index.sqlite")]
    WEB["Weboberflaeche: mail_web.py (:8080)"] <-->|liest & cached| DB
    GIT["Git-Repo: mail-tools"] -->|git push| GH["GitHub: Teclesim/studio"]
    CRON["Root-Cronjob (alle 5 Min.)"] -->|prueft Unklassifiziert=0| DB
    CRON -->|startet & ueberwacht gt up| CONT["Docker: studio-agent (Gas City)"]
```

## 2. Komponenten & Selbstheilung

- **SQLite-DB:** /volume1/docker/studio-agent/workspace/.mail-index/mail_index.sqlite (Mails, Anhaenge, search_cache, ai_cache)
- **Weboberflaeche:** mail_web.py auf http://plattserver:8080 (Filter, Stacks, HTML-Mail-View, KI-Cache)
- **Git-Repo:** /volume1/docker/studio-agent/workspace/mail-tools (Branch main, Tag v1.0-mail-web-stack-cache, Remote Teclesim/studio)
- **Watcher:** /volume1/docker/studio-agent/workspace/watch_nightrun_and_start_gascity.sh (Root-Cronjob */5 * * * *)
- **Watcher-Logs:** /volume1/docker/studio-agent/workspace/.watcher/ (watcher.log, gascity_started.flag, fail_count)
- **Wartephase ([WAIT]):** Wartet auf Ende von mail_ingest.py/mail_ai.py und 0 unklassifizierte Anhaenge.
- **Start ([DONE]):** Setzt gascity_started.flag und startet Gas City im Container (gt up).
- **Reparatur ([FIX-1..3]):** 1) gt up -> 2) tmux kill-server + gt doctor --fix + gt up -> 3) docker restart studio-agent + gt up.
- **Live-Log:** tail -f /volume1/docker/studio-agent/workspace/.watcher/watcher.log
- **Neu scharfschalten:** rm -f /volume1/docker/studio-agent/workspace/.watcher/gascity_started.flag
