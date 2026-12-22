# Session-Erkenntnisse & Fehlerprotokoll (2026-12-22)

## 1. `mail_web.py` – `UnboundLocalError: total_pages`
- **Fehlerbild:** Absturz in `render_page` beim Zugriff auf `total_pages`.
- **Analyseschritt:** Zeilen 465–505 in `mail_web.py` geprüft (`nl -ba ... | sed -n '465,505p'`) und `py_compile` ausgeführt.
- **Ursache & Lösung:** `total_pages` war nicht in beiden Pfaden (Cache / Nicht-Cache) initialisiert. Fix in Zeile 486 und 495 gesetzt, danach Prozess auf Port 8080 neu gestartet (`HTTP 200`).

## 2. Codex – `Stream disconnected: idle timeout waiting for SSE`
- **Fehlerbild:** Codex blieb in `Working` hängen und versuchte `Reconnecting... 1/5`.
- **Analyseschritt:** LM Studio auf `192.168.178.126:1234` von `plattserver` aus per `curl` gegen `/v1/models` und `/v1/chat/completions` (`google/gemma-4-e4b`) getestet.
- **Ursache & Lösung:** LM Studio und GPU liefen fehlerfrei (`"OK"`, `finish_reason: "stop"`). Ursache war ein hängender SSE-Stream in Codex (`Esc` zum Abbrechen).

## 3. Host- vs. Container-Trennung bei Live-Tests
- **Fehlerbild:** Codex konnte die Live-App auf Port 8080 nicht selbst neu starten.
- **Analyseschritt:** Prozess-Grenzen geprüft (`mail_web.py` läuft auf Host `plattserver`, Codex im Container `studio-agent`).
- **Ursache & Lösung:** Isolation durch `run_selftest.sh` auf Test-Port **8081** (mit `trap` Cleanup), ohne den Live-Prozess auf Port 8080 zu berühren.

## 4. Gas City / Beads – Epic nur im Chat geplant, nicht angelegt
- **Fehlerbild:** Mayor meldete fertige Epic-Struktur, Tickets fehlten aber.
- **Analyseschritt:** `bd list` sowohl in `/workspace/studio` (nur `st-s6i`) als auch in `/workspace/my-city` (bisherige `mc-*` Tickets) geprüft.
- **Ursache & Lösung:** Agent hatte `bd create` nie wirklich ausgeführt. Tickets für `mail_web.py` gehören konsistent in `/workspace/my-city`.

## 5. `run_selftest.sh` – `Failed to compile .`
- **Fehlerbild:** Skript brach bei Schritt 1 ab; Codex vermutete fälschlich fehlende Env-Variablen oder `curl`-Probleme und wollte auf manuelle Prüfung ausweichen.
- **Analyseschritt:** `cat -n /volume1/docker/studio-agent/workspace/mail-tools/run_selftest.sh` ausgeführt.
- **Ursache & Lösung:** Alle `$`-Variablen im Skript waren leer (`""`). Datei per `cat <<'EOF'` (mit einfachen Anführungszeichen gegen Shell-Expansion) neu geschrieben; danach alle 4 Endpunkte (`HTTP 200`, kein `UnboundLocalError`) grün.

## 6. Codex liefert Ankündigung ohne Datei/Patch
- **Fehlerbild:** Antworten endeten nach `Here is the patch/implementation:` ohne Code oder Dateianlage.
- **Analyseschritt:** Dateisystem auf `plattserver` geprüft (`ls -la`, `cat -n`).
- **Ursache & Lösung:** Explizite Nachforderung: *„Implementierung fehlt – schreibe die Datei direkt auf die Platte, führe sie aus und zeige das Ergebnis.“*
