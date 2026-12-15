#!/usr/bin/env python3
import argparse
from datetime import datetime, timezone
import email.message
import json
import os
from pathlib import Path
import shutil
import smtplib
import sqlite3
import time
import urllib.error
import urllib.request


def load_env_file(env_path: Path):
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def check_lm_studio(api_base: str, timeout_sec: float = 5.0) -> tuple[bool, str]:
    req = urllib.request.Request(f"{api_base.rstrip('/')}/models", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            models = [m.get("id") for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
            return True, f"OK ({', '.join(models[:2]) or 'online'})"
    except urllib.error.URLError as exc:
        return False, f"Fehler: {exc.reason}"
    except Exception as exc:
        return False, f"Fehler: {exc}"


def collect_db_metrics(db_path: Path) -> dict:
    m = {
        "db_exists": db_path.exists(),
        "db_mb": round(db_path.stat().st_size / (1024 * 1024), 1) if db_path.exists() else 0.0,
        "wal_mb": 0.0,
        "messages_total": 0,
        "attachments_total": 0,
        "classified_cnt": 0,
        "open_cnt": 0,
        "skipped_cnt": 0,
        "sent_cnt": 0,
        "db_error": "",
    }
    wal = Path(f"{db_path}-wal")
    if wal.exists():
        m["wal_mb"] = round(wal.stat().st_size / (1024 * 1024), 1)
    if not db_path.exists():
        m["db_error"] = "DB fehlt"
        return m
    try:
        conn = sqlite3.connect(str(db_path), timeout=15.0)
        conn.execute("PRAGMA busy_timeout = 15000;")
        m["messages_total"] = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        row = conn.execute(
            """
            SELECT
                COUNT(*),
                SUM(CASE WHEN category IS NOT NULL AND TRIM(category) != '' AND category != 'None' AND category NOT LIKE 'skipped_%' THEN 1 ELSE 0 END),
                SUM(CASE WHEN category IS NULL OR TRIM(category) = '' OR category = 'None' THEN 1 ELSE 0 END),
                SUM(CASE WHEN category LIKE 'skipped_%' THEN 1 ELSE 0 END),
                SUM(CASE WHEN account LIKE '%sent%' THEN 1 ELSE 0 END)
            FROM attachments
            """
        ).fetchone()
        conn.close()
        m["attachments_total"] = int(row[0] or 0)
        m["classified_cnt"] = int(row[1] or 0)
        m["open_cnt"] = int(row[2] or 0)
        m["skipped_cnt"] = int(row[3] or 0)
        m["sent_cnt"] = int(row[4] or 0)
    except Exception as exc:
        m["db_error"] = str(exc)
    return m


def collect_log_metrics(log_path: Path) -> dict:
    info = {"age_minutes": None, "recent_errors": 0}
    if not log_path.exists():
        return info
    mtime = datetime.fromtimestamp(log_path.stat().st_mtime, tz=timezone.utc)
    info["age_minutes"] = round((datetime.now(timezone.utc) - mtime).total_seconds() / 60.0, 1)
    tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]
    info["recent_errors"] = sum(
        1 for ln in tail if any(tok in ln for tok in ("Traceback", "OperationalError", "ERROR", "database is locked"))
    )
    return info


def evaluate_health(db_m: dict, log_m: dict, lm_ok: bool, free_gb: float) -> tuple[str, list[str], list[str]]:
    reds, yellows = [], []
    if db_m["db_error"] or not db_m["db_exists"]:
        reds.append(f"SQLite: {db_m['db_error'] or 'DB fehlt'}")
    if not lm_ok:
        reds.append("LM Studio nicht erreichbar")
    if free_gb < 10.0:
        reds.append(f"Speicher knapp ({free_gb:.1f} GB)")
    if db_m["wal_mb"] > 100.0:
        yellows.append(f"WAL gross ({db_m['wal_mb']} MB)")
    if log_m["recent_errors"] > 0:
        yellows.append(f"Log-Fehler ({log_m['recent_errors']})")
    if log_m["age_minutes"] is not None and log_m["age_minutes"] > 180.0:
        yellows.append(f"Log alt ({log_m['age_minutes']} Min.)")
    if reds:
        return "ROT", reds, yellows
    if yellows:
        return "GELB", reds, yellows
    return "GRUEN", reds, yellows


def build_svg(classified: int, open_cnt: int, skipped: int) -> str:
    total = max(1, classified + open_cnt + skipped)
    w1 = int(320 * (classified / total))
    w2 = int(320 * (open_cnt / total))
    w3 = max(0, 320 - w1 - w2)
    return (
        f'<svg width="460" height="86" viewBox="0 0 460 86" xmlns="http://www.w3.org/2000/svg" style="font-family:Arial,sans-serif;font-size:12px;">'
        f'<rect x="0" y="0" width="460" height="86" rx="8" fill="#f8fafc" stroke="#cbd5e1"/>'
        f'<text x="14" y="20" fill="#0f172a" font-weight="bold">Anhaenge ({classified + open_cnt + skipped})</text>'
        f'<rect x="14" y="30" width="{w1}" height="18" fill="#16a34a"/>'
        f'<rect x="{14 + w1}" y="30" width="{w2}" height="18" fill="#d97706"/>'
        f'<rect x="{14 + w1 + w2}" y="30" width="{w3}" height="18" fill="#64748b"/>'
        f'<text x="14" y="68" fill="#15803d">Klassifiziert: {classified}</text>'
        f'<text x="165" y="68" fill="#b45309">Offen: {open_cnt}</text>'
        f'<text x="275" y="68" fill="#475569">Gefiltert: {skipped}</text>'
        f'</svg>'
    )


def send_mail(host: str, port: int, user: str, password: str, to_addr: str, subject: str, text_body: str, html_body: str):
    msg = email.message.EmailMessage()
    msg["From"] = user
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP_SSL(host, port, timeout=30) as smtp:
        smtp.login(user, password)
        smtp.send_message(msg)


def should_send(state_file: Path, kind: str, key: str, hours: float) -> bool:
    if not state_file.exists():
        return True
    try:
        st = json.loads(state_file.read_text(encoding="utf-8"))
        last = float(st["last_heartbeat_ts"]) if kind == "heartbeat" else float(st.get("alerts", {}).get(key, 0))
        return (time.time() - last) >= (hours * 3600.0)
    except Exception:
        return True


def save_state(state_file: Path, kind: str, key: str):
    state_file.parent.mkdir(parents=True, exist_ok=True)
    st = {}
    if state_file.exists():
        try:
            st = json.loads(state_file.read_text(encoding="utf-8"))
        except Exception:
            st = {}
    if kind == "heartbeat":
        st["last_heartbeat_ts"] = time.time()
    else:
        st.setdefault("alerts", {})[key] = time.time()
    state_file.write_text(json.dumps(st, indent=2), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["heartbeat", "alert"], required=True)
    ap.add_argument("--db", default="/volume1/docker/studio-agent/workspace/.mail-index/mail_index.sqlite")
    ap.add_argument("--log", default="/volume1/docker/studio-agent/workspace/.night-worker.log")
    ap.add_argument("--env-file", default="/volume1/docker/studio-agent/workspace/.mail-reply.env")
    ap.add_argument("--state-file", default="/volume1/docker/studio-agent/workspace/.mail-index/health_state.json")
    ap.add_argument("--api-base", default="http://192.168.178.126:1234/v1")
    ap.add_argument("--to", default="")
    ap.add_argument("--smtp-host", default="smtp.gmail.com")
    ap.add_argument("--smtp-port", type=int, default=465)
    ap.add_argument("--cooldown-hours", type=float, default=4.0)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    load_env_file(Path(args.env_file))
    user = os.environ.get("SMTP_USER") or os.environ.get("IMAP_USER") or "londondenver@gmail.com"
    pw = os.environ.get("SMTP_PASS") or os.environ.get("IMAP_PASS") or ""
    to_addr = args.to or os.environ.get("ALERT_TO") or user

    db_path = Path(args.db)
    db_m = collect_db_metrics(db_path)
    log_m = collect_log_metrics(Path(args.log))
    lm_ok, lm_status = check_lm_studio(args.api_base)
    free_gb = shutil.disk_usage(str(db_path.parent if db_path.parent.exists() else Path("/"))).free / (1024 ** 3)
    ampel, reds, yellows = evaluate_health(db_m, log_m, lm_ok, free_gb)

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    sig = "|".join(reds)
    if args.mode == "heartbeat":
        if not args.force and not should_send(Path(args.state_file), "heartbeat", "", 23.0):
            print("Heartbeat uebersprungen (< 23h).")
            return
        subject = f"[Heartbeat: {ampel}] {now_str}"
    else:
        if ampel != "ROT":
            print(f"Kein Alarm (Ampel={ampel}).")
            return
        if not args.force and not should_send(Path(args.state_file), "alert", sig, args.cooldown_hours):
            print("Alarm gedrosselt.")
            return
        subject = f"[ALARM: ROT] {reds[0]}"

    if not pw:
        raise SystemExit("Fehler: SMTP_PASS / IMAP_PASS fehlt")

    text_body = (
        f"Ampel: {ampel} ({now_str})\n"
        f"LM Studio: {lm_status}\n"
        f"Mails: {db_m['messages_total']} | Anhaenge: {db_m['attachments_total']} (Sent: {db_m['sent_cnt']})\n"
        f"Klassifiziert: {db_m['classified_cnt']} | Offen: {db_m['open_cnt']} | Gefiltert: {db_m['skipped_cnt']}\n"
        f"DB: {db_m['db_mb']} MB (WAL {db_m['wal_mb']} MB) | Frei: {free_gb:.1f} GB\n"
        + (f"Kritisch: {'; '.join(reds)}\n" if reds else "")
        + (f"Hinweise: {'; '.join(yellows)}\n" if yellows else "")
    )
    color = {"GRUEN": "#16a34a", "GELB": "#d97706", "ROT": "#dc2626"}[ampel]
    html_body = (
        f"<html><body style='font-family:Arial,sans-serif;'>"
        f"<p><b style='background:{color};color:#fff;padding:4px 8px;border-radius:5px;'>AMPEL: {ampel}</b> {now_str}</p>"
        f"<ul>"
        f"<li>LM Studio: {lm_status}</li>"
        f"<li>Mails / Anh&auml;nge: {db_m['messages_total']} / {db_m['attachments_total']} (Sent: {db_m['sent_cnt']})</li>"
        f"<li>Klassifiziert / Offen / Gefiltert: {db_m['classified_cnt']} / {db_m['open_cnt']} / {db_m['skipped_cnt']}</li>"
        f"<li>DB: {db_m['db_mb']} MB (WAL {db_m['wal_mb']} MB) &middot; Frei: {free_gb:.1f} GB</li>"
        f"</ul>{build_svg(db_m['classified_cnt'], db_m['open_cnt'], db_m['skipped_cnt'])}"
        + (f"<p style='color:#dc2626;'><b>Kritisch:</b> {'; '.join(reds)}</p>" if reds else "")
        + (f"<p style='color:#b45309;'><b>Hinweise:</b> {'; '.join(yellows)}</p>" if yellows else "")
        + "</body></html>"
    )

    send_mail(args.smtp_host, args.smtp_port, user, pw, to_addr, subject, text_body, html_body)
    save_state(Path(args.state_file), args.mode, sig)
    print(f"Gesendet an {to_addr}: {subject}")


if __name__ == "__main__":
    main()
