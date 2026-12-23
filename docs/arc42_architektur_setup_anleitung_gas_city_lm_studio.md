# Architektur- und Aufbau-Dokumentation: Lokale Gas-City-Entwicklungsumgebung

> **Dokumenttyp:** arc42-kompakte Architekturdokumentation + Schritt-für-Schritt-Aufbauanleitung  
> **Zielgruppe:** Informatiker:innen und technisch Interessierte mit Grundkenntnissen in Docker, SSH und Git  
> **Status:** Produktiv im Heimnetz (`plattserver` + GPU-Rechner + Windows-Client)

---

## 1. Einführung und Ziele

Dieses Setup kombiniert **VS Code Remote-SSH**, **Gas City** (Multi-Agenten-Orchestrierung mit `mayor` und Worker-Agenten) und ein **100 % lokales LLM-Backend** auf Basis von **LM Studio** auf einem separaten GPU-Rechner.

### 1.1 Kernziele
* **Kosten- und Cloud-Unabhängigkeit:** Keine laufenden OpenAI-API-Kosten; sämtliche Inferenz läuft lokal auf eigener GPU-Hardware.
* **Saubere Trennung der Rollen:**
  * **Client (Windows-PC):** Nur Benutzeroberfläche (VS Code UI, Continue, Terminal).
  * **NAS (`plattserver`):** 24/7-Host für Docker, Dateien, Gas City und Agenten-Sessions.
  * **GPU-Rechner (`192.168.178.126`):** Reiner Inferenz-Server (LM Studio auf Port `1234`).
* **Nachvollziehbare Automatisierung:** Alle Arbeitsergebnisse des `mayor` können über `mayor_bridge.py` ohne TUI-Artefakte ausgelesen und als Markdown im Repository gesichert werden.

### 1.2 Qualitätsziele

| Priorität | Qualitätsziel | Beschreibung |
| :--- | :--- | :--- |
| 1 | **Datensouveränität / Kostenfreiheit** | Kein Quellcode und kein Prompt verlassen das Heimnetz; Dummy-API-Key (`lm-studio`). |
| 2 | **Wiederherstellbarkeit** | Konfigurations- und Bridge-Skripte liegen versionierbar im Repository. |
| 3 | **Bedienbarkeit** | Zugriff auf Agenten per SSH-Terminal (`chat-mayor.sh`), Bridge-CLI (`mayor_bridge.py`) und VS Code Explorer. |

---

## 2. Randbedingungen

* **Betriebssysteme:** Windows 11 (Entwickler-Client), Linux/DSM auf `plattserver` (NAS), Windows/Linux auf dem GPU-Rechner (`192.168.178.126`).
* **Netzwerk:** Alle Geräte befinden sich im selben LAN (`192.168.178.0/24`).
* **Container-Umgebung:** Docker-Container `studio-agent` auf `plattserver` mit gemountetem Host-Verzeichnis `/volume1/docker/studio-agent`.

---

## 3. Kontextabgrenzung (inkl. Architekturdiagramm)

```mermaid
flowchart LR
    subgraph WIN["Windows PC (Client)"]
        VSC["VS Code UI\n(Editor & Explorer)"]
        CONT["Continue Extension\n(Chat / Autocomplete)"]
        TERM["Integriertes Terminal\n(SSH Client)"]
    end

    subgraph NAS["Linux NAS: plattserver"]
        VSCS["VS Code Server\n(~/.vscode-server)"]
        BRIDGE["mayor_bridge.py &\nchat-mayor.sh"]
        subgraph DOCKER["Docker Container: studio-agent"]
            GC["Gas City (gc)\nWorkspace: /workspace/my-city"]
            MAYOR["Agent: mayor\n(Codex CLI)"]
            PROXY["Lokaler Proxy\n127.0.0.1:1235/v1"]
        end
    end

    subgraph GPU["GPU-Rechner (192.168.178.126)"]
        LMS["LM Studio Server\nPort 1234 (/v1)"]
        MODEL["Lokales LLM\n(z. B. Gemma / Qwen / Llama)"]
    end

    VSC <-->|"SSH Tunnel (Port 22)"| VSCS
    CONT -->|"HTTP /v1 (Autocomplete)"| LMS
    TERM -->|"./chat-mayor.sh"| GC
    VSCS --> BRIDGE
    BRIDGE -->|"docker exec gc session ..."| GC
    GC --> MAYOR
    MAYOR -->|"OPENAI_BASE_URL / wire_api=responses"| PROXY
    PROXY -->|"HTTP Forward"| LMS
    LMS --> MODEL
```

---

## 4. Lösungsstrategie & wichtige Erkenntnis („Die GPT-Falle“)

> **⚠️ Wichtige Erkenntnis (häufigstes Missverständnis):**  
> In der Statuszeile von `codex` bzw. des `mayor` stehen Namen wie **`GPT-5.5 xhigh fast`** oder **`gpt-6-sol`**. Das wirkt auf den ersten Blick so, als würden Cloud-Modelle von OpenAI genutzt und Kosten verursachen.  
> **Tatsächlich ist das nur ein lokaler Alias!**

Der Beweis liegt in zwei Stellen innerhalb des Containers `studio-agent`:

1. **Umgebungsvariablen (`env`):**
   ```bash
   OPENAI_API_KEY=lm-studio
   OPENAI_BASE_URL=http://192.168.178.126:1234/v1
   ```
2. **Codex-Konfiguration (`/workspace/.codex-backup/config.toml`):**
   ```toml
   model = "gpt-6-sol"
   model_provider = "local-lm"
   approval_policy = "never"
   model_reasoning_effort = "medium"

   [model_providers.local-lm]
   name = "Local LM Studio Proxy"
   base_url = "http://127.0.0.1:1235/v1"
   env_key = "OPENAI_API_KEY"
   wire_api = "responses"

   [notice.model_migrations]
   "gpt-5.5" = "gpt-6-sol"
   ```

**Warum ist das so?**
* `codex` erwartet standardmäßig eine OpenAI-kompatible API und zeigt interne/migrierte Modellnamen (`gpt-5.5` → `gpt-6-sol`) an.
* Durch `OPENAI_BASE_URL` bzw. `model_provider = "local-lm"` werden **alle Anfragen zu 100 % ins lokale Netz** an den Proxy (`127.0.0.1:1235/v1`) und weiter an **LM Studio** (`192.168.178.126:1234/v1`) geleitet.
* Der `OPENAI_API_KEY=lm-studio` ist ein reiner Dummy-String, damit die CLI nicht wegen eines fehlenden Schlüssels abbricht.

---

## 5. Bausteinsicht

| Baustein | Speicherort | Aufgabe |
| :--- | :--- | :--- |
| **`city.toml`** | `/workspace/my-city/city.toml` | Globale Gas-City-Konfiguration (`provider = "codex"`, Rigs, Defaults). |
| **`pack.toml`** | `/workspace/my-city/pack.toml` | Definiert Imports (`bd`, `core`, `gc`) und die permanente Session `mayor`. |
| **`config.toml`** | `/workspace/.codex-backup/config.toml` | Verlinkt nach `/root/.codex/config.toml`; bindet `local-lm` (`127.0.0.1:1235/v1`) ein. |
| **`chat-mayor.sh`** | `/volume1/docker/studio-agent/chat-mayor.sh` | Öffnet die interaktive TUI-Session via `gc session attach mayor`. |
| **`mayor_bridge.py`** | `/volume1/docker/studio-agent/mayor_bridge.py` | CLI-Brücke (`status`, `peek`, `nudge`, `ask`) mit ANSI-Bereinigung und `--save`. |
| **`.continuerules`** | `/volume1/docker/studio-agent/.continuerules` | Regelt, wie die VS-Code-Extension **Continue** mit der Bridge umgeht. |

---

## 6. Laufzeitsicht (Typischer Workflow)

```mermaid
sequenceDiagram
    participant User as Entwickler (VS Code)
    participant Bridge as mayor_bridge.py
    participant Mayor as Gas City Mayor (codex)
    participant Proxy as Local Proxy (127.0.0.1:1235)
    participant LMS as LM Studio (192.168.178.126:1234)

    User->>Bridge: python3 mayor_bridge.py ask "Status zu V3?" --wait 15
    Bridge->>Mayor: docker exec gc session nudge mayor "..."
    Mayor->>Proxy: POST /v1/responses (model: gpt-6-sol)
    Proxy->>LMS: Weiterleitung an lokales Modell
    LMS-->>Proxy: Generierte Antwort
    Proxy-->>Mayor: Response-Stream
    Note over Bridge: Wartet 15s
    Bridge->>Mayor: docker exec gc session peek mayor
    Mayor-->>Bridge: Terminal-Buffer (mit ANSI-Codes)
    Bridge-->>User: Bereinigter Text / optional --save mayor_last.md
```

---

## 7. Verteilungssicht (Deployment)

```mermaid
flowchart TB
    subgraph H1["Knoten 1: Windows-PC"]
        A1["VS Code + Remote-SSH + Continue"]
    end

    subgraph H2["Knoten 2: NAS plattserver (/volume1/docker/studio-agent)"]
        B1["~/.vscode-server"]
        B2["Host-Skripte:\nchat-mayor.sh, mayor_bridge.py"]
        subgraph C1["Docker: studio-agent"]
            D1["/workspace/my-city"]
            D2["/workspace/studio"]
            D3["/root/.codex -> /workspace/.codex-backup"]
        end
    end

    subgraph H3["Knoten 3: GPU-PC (192.168.178.126)"]
        E1["LM Studio Daemon (lms server start)"]
        E2["Geladenes LLM im VRAM"]
    end

    A1 -- "SSH (22)" --> B1
    B2 -- "docker exec" --> C1
    C1 -- "HTTP (1234)" --> E1
    A1 -- "HTTP (1234) [Continue]" --> E1
    E1 --- E2
```

---

## 8. Schritt-für-Schritt-Aufbauanleitung

### Schritt 1: LM Studio auf dem GPU-Rechner einrichten & von außen erreichbar machen

1. **LM Studio** auf dem GPU-Rechner installieren und ein passendes Modell (z. B. ein Coding- oder Instruction-Modell mit ausreichender Kontextlänge) herunterladen.
2. In LM Studio auf den Reiter **Developer / Local Server** wechseln.
3. **Wichtige Server-Einstellung:** Bind-Adresse von `127.0.0.1` auf **`0.0.0.0`** umstellen (Port **`1234`**), damit `plattserver` und der Windows-PC den Server im LAN erreichen können.
4. **Firewall prüfen:** Eingehende TCP-Verbindungen auf Port **`1234`** für das lokale Netzwerk (`192.168.178.0/24`) erlauben.
5. **Erreichbarkeit vom NAS aus testen:**
   ```bash
   curl http://192.168.178.126:1234/v1/models
   ```
   Wenn dort eine JSON-Liste mit deinem geladenen Modell zurückkommt, steht die Verbindung.

### Schritt 2: LM Studio per Skript ohne Oberfläche (Autostart) starten

Damit der GPU-Rechner nach einem Neustart automatisch als LLM-Server bereitsteht, ohne dass jemand die GUI öffnen muss, nutzt du die mitgelieferte **LM-Studio-CLI (`lms`)**.

**Windows (PowerShell-Skript `start-lmstudio.ps1` für die Aufgabenplanung):**
```powershell
# LM Studio Daemon starten, Modell laden und im LAN auf Port 1234 freigeben
lms server start --port 1234 --cors
# Optional: konkretes Modell direkt in den VRAM laden (Modell-ID aus `lms ls`)
# lms load "<modell-id>" --gpu max
```
*Einrichtung als Autostart:*
1. `Win + R` → `taskschd.msc` (Aufgabenplanung) öffnen.
2. **Aufgabe erstellen** → Trigger: *Beim Start* (oder *Bei Anmeldung*).
3. Aktion: Programm `powershell.exe`, Argumente: `-ExecutionPolicy Bypass -File "C:\Scripts\start-lmstudio.ps1"`.

**Linux (systemd-Service `/etc/systemd/system/lmstudio.service`):**
```ini
[Unit]
Description=LM Studio Headless Server
After=network-online.target

[Service]
Type=simple
User=deinbenutzer
ExecStart=/usr/local/bin/lms server start --port 1234 --cors
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```
Aktivieren mit:
```bash
sudo systemctl enable --now lmstudio.service
```

### Schritt 3: Docker-Umgebung auf `plattserver` prüfen

1. Sicherstellen, dass dein SSH-Benutzer in der `docker`-Gruppe ist:
   ```bash
   docker ps
   ```
2. Prüfen, ob im Container `studio-agent` die LM-Studio-Umgebungsvariablen gesetzt sind:
   ```bash
   docker exec -w /workspace/my-city studio-agent bash -lc 'env | grep -iE "openai|base_url"'
   ```
   Erwartete Ausgabe:
   ```text
   OPENAI_API_KEY=lm-studio
   OPENAI_BASE_URL=http://192.168.178.126:1234/v1
   ```
3. Prüfen, ob Gas City (`city.toml` und `pack.toml`) sauber geladen wird:
   ```bash
   docker exec -w /workspace/my-city studio-agent gc config show | head -n 20
   ```

### Schritt 4: VS Code Remote-SSH & Workspace verbinden

1. In VS Code **`F1`** drücken → **`Remote-SSH: Connect to Host...`** → `plattserver`.
2. Nach dem automatischen Download des **VS Code Servers** (`~/.vscode-server/`) auf **Open Folder** klicken und **`/volume1/docker/studio-agent`** öffnen (kein `git clone` nötig, die Dateien liegen bereits auf dem NAS).
3. In den Erweiterungen (`Strg + Shift + X`) prüfen, dass **Continue** für **`SSH: plattserver`** installiert/aktiviert ist.
4. Im integrierten Terminal (`Strg + Ö`) **`chat-mayor.sh`** bzw. **`mayor_bridge.py`** nutzen:
   ```bash
   ./chat-mayor.sh
   python3 /volume1/docker/studio-agent/mayor_bridge.py status
   python3 /volume1/docker/studio-agent/mayor_bridge.py peek --lines 100 --save mayor_last.md
   ```

---

## 9. Risiken und bekannte Einschränkungen

| Thema | Ursache | Empfohlener Workaround |
| :--- | :--- | :--- |
| **`HTTP 500` bei Continue Autocomplete** | Continue fragt `/v1/completions` auf Port `1234` ab, obwohl kein passendes FIM/Autocomplete-Modell geladen ist. | Autocomplete in VS Code deaktivieren (`F1` → `Continue: Disable Autocomplete`) oder ein geeignetes Modell laden. |
| **Kein Scrollen im `chat-mayor.sh`-Terminal** | `gc session attach mayor` nutzt einen interaktiven TUI/tmux-Buffer. | `Shift` beim Markieren gedrückt halten oder besser `mayor_bridge.py peek --lines 120 --save mayor_last.md` nutzen. |
| **Continue Remote Output Capture** | Continue kann Terminal-Ausgaben über Remote-SSH nicht direkt mitschneiden. | Ausgabe per `--save mayor_last.md` speichern und von Continue per `read_file` lesen lassen. |
| **Irreführende Modellnamen (`gpt-5.5`, `gpt-6-sol`)** | Interne Codex-Aliase trotz lokalem Proxy (`local-lm`). | Bei Bedarf `env` und `/workspace/.codex-backup/config.toml` prüfen – es entstehen keine OpenAI-Kosten. |

---

## 10. Glossar

* **arc42:** Bewährtes, kompaktes Dokumentations-Template für Software- und Systemarchitekturen.
* **Bead:** Einzelne, nachverfolgbare Arbeitseinheit bzw. Ticket/Aufgabe im Gas-City-Workflow.
* **Gas City (`gc`):** Orchestrierungs-Framework für mehrere KI-Agenten (`mayor`, Worker, Dispatcher) innerhalb von Docker.
* **LM Studio:** Lokaler LLM-Server mit OpenAI-kompatibler REST-API (`/v1`) und CLI (`lms`).
* **Mayor:** Haupt-Orchestrator-Agent in Gas City, der Aufgaben zerlegt, delegiert und Ergebnisse zusammenfasst.
* **Remote-SSH:** VS-Code-Erweiterung, bei der die UI lokal auf Windows läuft und der eigentliche VS Code Server auf `plattserver`.