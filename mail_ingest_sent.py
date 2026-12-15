#!/usr/bin/env python3
import argparse
from datetime import datetime, timedelta, timezone
import email
import hashlib
import imaplib
import json
import os
from pathlib import Path
import sqlite3

from mail_ingest import (
    decode_mime_str,
    extract_text_from_attachment,
    init_db,
    parse_mail_date,
    sanitize_filename,
)
from attachment_filter import evaluate_attachment


def load_env_file(env_path: Path):
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def find_sent_mailbox(imap: imaplib.IMAP4_SSL) -> str | None:
    typ, mailboxes = imap.list()
    if typ != "OK" or not mailboxes:
        return None
    candidates = []
    for raw in mailboxes:
        line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
        if "\\Sent" in line:
            parts = line.rsplit('"', 2)
            if len(parts) >= 2 and parts[-2]:
                return f'"{parts[-2]}"'
            return line.split()[-1]
        if any(k in line.lower() for k in ("gesendet", "sent mail", "/sent")):
            candidates.append(line)
    for line in candidates:
        parts = line.rsplit('"', 2)
        if len(parts) >= 2 and parts[-2]:
            return f'"{parts[-2]}"'
    return '"[Google Mail]/Gesendet"'


def imap_date_since(days: int) -> str:
    dt = datetime.now(timezone.utc) - timedelta(days=days)
    return dt.strftime("%d-%b-%Y")


def insert_row_dynamic(conn: sqlite3.Connection, table: str, values_by_col: dict, ignore: bool = True) -> int:
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    usable = [c for c in cols if c in values_by_col and values_by_col[c] is not None]
    if not usable:
        return 0
    verb = "INSERT OR IGNORE" if ignore else "INSERT"
    col_sql = ", ".join(usable)
    ph_sql = ", ".join("?" for _ in usable)
    cur = conn.execute(f"{verb} INTO {table} ({col_sql}) VALUES ({ph_sql})", [values_by_col[c] for c in usable])
    return cur.rowcount or 0


def ingest_account_sent(
    conn: sqlite3.Connection,
    host: str,
    user: str,
    password: str,
    account_label: str,
    out_dir: Path,
    days: int,
    limit_mails: int = 0,
):
    out_dir.mkdir(parents=True, exist_ok=True)
    imap = imaplib.IMAP4_SSL(host)
    try:
        imap.login(user, password)
        sent_box = find_sent_mailbox(imap)
        if not sent_box:
            print(f"[{account_label}] Kein Sent-Ordner gefunden.")
            return
        typ, _ = imap.select(sent_box, readonly=True)
        if typ != "OK":
            print(f"[{account_label}] Konnte Sent-Ordner {sent_box} nicht oeffnen: {typ}")
            return

        since_str = imap_date_since(days)
        typ, data = imap.search(None, f'(SINCE "{since_str}")')
        if typ != "OK" or not data or not data[0]:
            print(f"[{account_label}] Keine gesendeten Mails seit {since_str} in {sent_box}.")
            return

        msg_nums = data[0].split()
        if limit_mails > 0:
            msg_nums = msg_nums[-limit_mails:]

        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        saved_att = 0
        skipped_att = 0
        checked_mails = 0

        for num in msg_nums:
            typ, mdata = imap.fetch(num, "(BODY.PEEK[])")
            if typ != "OK" or not mdata or not mdata[0]:
                continue
            raw_bytes = mdata[0][1] if isinstance(mdata[0], tuple) else None
            if not raw_bytes:
                continue

            msg = email.message_from_bytes(raw_bytes)
            checked_mails += 1
            m_dt = parse_mail_date(msg, datetime.now(timezone.utc).timestamp())
            if m_dt < cutoff:
                continue

            subject = decode_mime_str(msg.get("Subject", ""))
            sender = decode_mime_str(msg.get("From", ""))
            recipients = decode_mime_str(msg.get("To", ""))
            message_id = (msg.get("Message-ID") or "").strip()
            mail_date_iso = m_dt.isoformat()
            date_prefix = m_dt.strftime("%Y-%m-%d")

            body_parts = []
            attachments = []

            for part in msg.walk():
                if part.is_multipart():
                    continue
                ctype = (part.get_content_type() or "").lower()
                disp = (part.get("Content-Disposition") or "").lower()
                filename = part.get_filename()
                payload = part.get_payload(decode=True)
                if payload is None:
                    continue
                if filename or "attachment" in disp or (
                    ctype not in {"text/plain", "text/html"} and "inline" not in disp
                ):
                    attachments.append((sanitize_filename(filename or "attachment.bin"), ctype, payload))
                elif ctype == "text/plain":
                    body_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))

            if not attachments:
                continue

            msg_uid = hashlib.sha256(
                f"{account_label}|{sent_box}|{message_id}|{mail_date_iso}|{subject}|{recipients}".encode("utf-8", errors="replace")
            ).hexdigest()[:16]
            msg_key = f"{account_label}:{msg_uid}"
            body_text = " ".join(" ".join(body_parts).split())[:4000]

            insert_row_dynamic(
                conn,
                "messages",
                {
                    "msg_key": msg_key,
                    "account": account_label,
                    "message_id": message_id,
                    "mail_date": mail_date_iso,
                    "sender": sender,
                    "subject": subject,
                    "body_text": body_text,
                    "raw_path": f"imap://{user}/{sent_box}",
                    "attachment_count": len(attachments),
                },
                ignore=True,
            )

            for fname, ctype, blob in attachments:
                sha256 = hashlib.sha256(blob).hexdigest()
                allowed, reason, skip_cat = evaluate_attachment(fname, ctype, len(blob))
                if not allowed:
                    inserted = insert_row_dynamic(
                        conn,
                        "attachments",
                        {
                            "msg_key": msg_key,
                            "account": account_label,
                            "mail_date": mail_date_iso,
                            "filename": fname,
                            "stored_path": "",
                            "sha256": sha256,
                            "size_bytes": len(blob),
                            "mime_type": ctype,
                            "extracted_text": "",
                            "category": skip_cat,
                            "summary": f"Gefiltert: {reason}",
                            "tax_year": m_dt.year,
                        },
                        ignore=True,
                    )
                    if inserted > 0:
                        skipped_att += 1
                    continue

                target_name = f"{date_prefix}_{account_label}_{sha256[:8]}_{fname}"
                out_path = out_dir / target_name
                if not out_path.exists():
                    out_path.write_bytes(blob)
                extracted = extract_text_from_attachment(out_path, ctype)
                inserted = insert_row_dynamic(
                    conn,
                    "attachments",
                    {
                        "msg_key": msg_key,
                        "account": account_label,
                        "mail_date": mail_date_iso,
                        "filename": fname,
                        "stored_path": str(out_path),
                        "sha256": sha256,
                        "size_bytes": len(blob),
                        "mime_type": ctype,
                        "extracted_text": extracted,
                        "tax_year": m_dt.year,
                    },
                    ignore=True,
                )
                if inserted > 0:
                    saved_att += 1

        conn.commit()
        print(f"[{account_label}] Gepruefte Sent-Mails: {checked_mails} | Neue Anhaenge gespeichert: {saved_att} | Gefiltert: {skipped_att}")
    finally:
        try:
            imap.logout()
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser(description="IMAP Sent-Anhaenge in mail_index.sqlite einlesen")
    ap.add_argument("--db", default="/workspace/.mail-index/mail_index.sqlite")
    ap.add_argument("--out-dir", default="/workspace/mail-attachments/12m")
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--env-file", default="/workspace/.mail-reply.env")
    ap.add_argument("--accounts-json", default="")
    ap.add_argument("--limit-mails", type=int, default=0)
    args = ap.parse_args()

    load_env_file(Path(args.env_file))
    conn = init_db(Path(args.db))
    conn.execute("PRAGMA busy_timeout = 60000;")
    host = os.environ.get("IMAP_HOST", "imap.gmail.com")
    default_user = os.environ.get("IMAP_USER", "londondenver@gmail.com")
    default_pass = os.environ.get("IMAP_PASS", "")

    if args.accounts_json:
        accounts = json.loads(args.accounts_json)
    else:
        if not default_pass:
            raise SystemExit("Fehler: IMAP_PASS nicht gesetzt und kein --accounts-json angegeben.")
        accounts = [{"account": "gmail-sent", "user": default_user, "password": default_pass}]

    for acc in accounts:
        ingest_account_sent(
            conn=conn,
            host=acc.get("host", host),
            user=acc["user"],
            password=acc["password"],
            account_label=acc["account"],
            out_dir=Path(args.out_dir),
            days=args.days,
            limit_mails=args.limit_mails,
        )
    conn.close()


if __name__ == "__main__":
    main()
