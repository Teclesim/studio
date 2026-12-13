#!/usr/bin/env python3
import argparse
from datetime import datetime, timedelta, timezone
import email
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
import hashlib
import html
import os
from pathlib import Path
import re
import sqlite3
import subprocess


def decode_mime_str(value):
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value))).strip()
    except Exception:
        return value.strip()


def sanitize_filename(name):
    name = decode_mime_str(name)
    name = os.path.basename(name) or "attachment.bin"
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return name[:120] or "attachment.bin"


def parse_mail_date(msg, fallback_ts):
    raw_date = msg.get("Date")
    if raw_date:
        try:
            dt = parsedate_to_datetime(raw_date)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            pass
    return datetime.fromtimestamp(fallback_ts, tz=timezone.utc)


def html_to_text(raw_html):
    text = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", raw_html, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def extract_text_from_attachment(path, mime_type):
    suffix = path.suffix.lower()
    if suffix in {".txt", ".csv", ".md", ".log", ".json", ".xml"} or mime_type.startswith("text/"):
        try:
            data = path.read_bytes()[:200_000]
            if suffix in {".htm", ".html"} or "html" in mime_type:
                return html_to_text(data.decode("utf-8", errors="replace"))[:15_000]
            return re.sub(r"\s+", " ", data.decode("utf-8", errors="replace")).strip()[:15_000]
        except Exception:
            return ""
    if suffix == ".pdf" or mime_type == "application/pdf":
        try:
            res = subprocess.run(
                ["pdftotext", "-layout", str(path), "-"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if res.returncode == 0 and res.stdout.strip():
                return re.sub(r"\s+", " ", res.stdout).strip()[:20_000]
        except Exception:
            pass
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            parts = [(page.extract_text() or "") for page in reader.pages[:25]]
            return re.sub(r"\s+", " ", "\n".join(parts)).strip()[:20_000]
        except Exception:
            return ""
    return ""


def init_db(db_path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS messages (
            msg_key TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            message_id TEXT,
            mail_date TEXT NOT NULL,
            sender TEXT,
            subject TEXT,
            body_text TEXT,
            raw_path TEXT NOT NULL,
            attachment_count INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS attachments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            msg_key TEXT NOT NULL,
            account TEXT NOT NULL,
            mail_date TEXT NOT NULL,
            filename TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            mime_type TEXT,
            extracted_text TEXT,
            category TEXT,
            summary TEXT,
            UNIQUE(msg_key, sha256, filename),
            FOREIGN KEY(msg_key) REFERENCES messages(msg_key)
        )
        """
    )
    conn.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS mail_fts USING fts5(
            msg_key UNINDEXED,
            account,
            mail_date,
            sender,
            subject,
            body_text,
            attachment_names,
            attachment_text
        )
        """
    )
    conn.commit()
    return conn


def collect_mail_files(maildir):
    files = []
    for sub in ("INBOX/cur", "INBOX/new"):
        folder = maildir / sub
        if folder.is_dir():
            for entry in folder.iterdir():
                if entry.is_file() and not entry.name.startswith("."):
                    files.append(entry)
    return sorted(files)


def main():
    parser = argparse.ArgumentParser(description="Stufe 1: Maildir 12m-Anhaenge & SQLite/FTS5 Indexer")
    parser.add_argument("--maildir", default="/workspace/mail-inbox-10")
    parser.add_argument("--account", default="gmail10")
    parser.add_argument("--out-dir", default="/workspace/mail-attachments/12m")
    parser.add_argument("--db", default="/workspace/.mail-index/mail_index.sqlite")
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--limit-test", type=int, default=0)
    args = parser.parse_args()

    maildir = Path(args.maildir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    conn = init_db(Path(args.db))

    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
    files = collect_mail_files(maildir)
    if args.limit_test > 0:
        files = files[: args.limit_test]

    checked_mails = 0
    in_window_mails = 0
    found_attachments = 0
    saved_attachments = 0

    for path in files:
        checked_mails += 1
        try:
            stat = path.stat()
            raw_bytes = path.read_bytes()
            msg = email.message_from_bytes(raw_bytes)
            mail_dt = parse_mail_date(msg, stat.st_mtime)
            if mail_dt < cutoff:
                continue

            in_window_mails += 1
            msg_id = decode_mime_str(msg.get("Message-ID"))
            msg_key = f"{args.account}:{hashlib.sha256(raw_bytes).hexdigest()[:24]}"
            sender = decode_mime_str(msg.get("From"))
            subject = decode_mime_str(msg.get("Subject"))
            date_str = mail_dt.strftime("%Y-%m-%d")
            iso_date = mail_dt.isoformat()

            text_parts = []
            att_records = []

            if msg.is_multipart():
                for part in msg.walk():
                    if part.is_multipart():
                        continue
                    disposition = (part.get("Content-Disposition") or "").lower()
                    raw_name = part.get_filename()
                    ctype = (part.get_content_type() or "application/octet-stream").lower()
                    payload = part.get_payload(decode=True)

                    if "attachment" in disposition or raw_name:
                        if not payload:
                            continue
                        found_attachments += 1
                        sha = hashlib.sha256(payload).hexdigest()
                        clean_name = sanitize_filename(raw_name or f"part_{found_attachments}")
                        target_name = f"{date_str}_{args.account}_{sha[:8]}_{clean_name}"
                        target_path = out_dir / target_name
                        if not target_path.exists():
                            target_path.write_bytes(payload)
                            saved_attachments += 1
                        extracted = extract_text_from_attachment(target_path, ctype)
                        att_records.append(
                            (clean_name, str(target_path), sha, len(payload), ctype, extracted)
                        )
                    elif ctype == "text/plain" and payload:
                        charset = part.get_content_charset() or "utf-8"
                        text_parts.append(payload.decode(charset, errors="replace"))
                    elif ctype == "text/html" and payload and not text_parts:
                        charset = part.get_content_charset() or "utf-8"
                        text_parts.append(html_to_text(payload.decode(charset, errors="replace")))
            else:
                payload = msg.get_payload(decode=True)
                ctype = (msg.get_content_type() or "text/plain").lower()
                if payload:
                    charset = msg.get_content_charset() or "utf-8"
                    decoded = payload.decode(charset, errors="replace")
                    text_parts.append(html_to_text(decoded) if "html" in ctype else decoded)

            body_text = re.sub(r"\s+", " ", "\n".join(text_parts)).strip()[:25_000]

            conn.execute(
                """
                INSERT OR REPLACE INTO messages
                (msg_key, account, message_id, mail_date, sender, subject, body_text, raw_path, attachment_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_key,
                    args.account,
                    msg_id,
                    iso_date,
                    sender,
                    subject,
                    body_text,
                    str(path),
                    len(att_records),
                ),
            )

            for clean_name, stored_path, sha, size_bytes, ctype, extracted in att_records:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO attachments
                    (msg_key, account, mail_date, filename, stored_path, sha256, size_bytes, mime_type, extracted_text)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (msg_key, args.account, iso_date, clean_name, stored_path, sha, size_bytes, ctype, extracted),
                )

            att_names_str = " ".join(r[0] for r in att_records)
            att_text_str = "\n".join(r[5] for r in att_records if r[5])[:40_000]
            conn.execute("DELETE FROM mail_fts WHERE msg_key = ?", (msg_key,))
            conn.execute(
                """
                INSERT INTO mail_fts
                (msg_key, account, mail_date, sender, subject, body_text, attachment_names, attachment_text)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (msg_key, args.account, iso_date, sender, subject, body_text, att_names_str, att_text_str),
            )
        except Exception as exc:
            print(f"[WARN] Fehler bei {path.name}: {exc}")

    conn.commit()
    conn.close()

    print(f"Gepruefte Mails:       {checked_mails}")
    print(f"Im Zeitraum ({args.days}d): {in_window_mails}")
    print(f"Gefundene Anhaenge:    {found_attachments}")
    print(f"Neu gespeicherte Det.:{saved_attachments}")
    print(f"Anhangs-Ordner:       {out_dir}")
    print(f"SQLite-Datenbank:     {args.db}")


if __name__ == "__main__":
    main()
