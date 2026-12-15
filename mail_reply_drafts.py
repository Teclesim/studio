from reconcile_addon import search_sent_deep, search_local_deep
#!/usr/bin/env python3
import argparse, email, email.header, email.message, email.policy, email.utils
import imaplib, json, os, re, sqlite3, urllib.request
from datetime import datetime, timedelta

USER_FIRST_NAME = "arnulf"
USER_LAST_NAME = "tian"

def load_env(path: str) -> None:
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

def decode_mime_header(raw_val: str | None) -> str:
    if not raw_val:
        return ""
    parts = []
    for chunk, enc in email.header.decode_header(raw_val):
        parts.append(chunk.decode(enc or "utf-8", errors="replace") if isinstance(chunk, bytes) else chunk)
    return "".join(parts).strip()

def extract_plain_body(msg: email.message.Message) -> str:
    texts = []
    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        if "attachment" in str(part.get("Content-Disposition") or "").lower():
            continue
        if part.get_content_type() == "text/plain":
            payload = part.get_payload(decode=True)
            if payload:
                texts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
    body = "\n".join(texts).strip()
    if not body:
        for part in (msg.walk() if msg.is_multipart() else [msg]):
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    html = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                    body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()
                    break
    return body

def normalize_subject(subj: str) -> str:
    s = subj.strip()
    while re.match(r"^(re|aw|fwd|fw)\s*:\s*", s, flags=re.IGNORECASE):
        s = re.sub(r"^(re|aw|fwd|fw)\s*:\s*", "", s, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", s).strip().lower()

def is_obvious_newsletter_or_automated(msg: email.message.Message, sender_addr: str, body: str) -> tuple[bool, str]:
    addr_l = sender_addr.lower()
    bots = ("noreply@", "no-reply@", "donotreply@", "mailer-daemon@", "postmaster@", "newsletter@", "news@", "marketing@", "promo@", "notifications@", "notify@", "alert@", "alerts@")
    if any(addr_l.startswith(p) for p in bots):
        return True, f"System-/Newsletter-Absender ({sender_addr})"
    if msg.get("List-Unsubscribe") or msg.get("Precedence", "").lower() in ("bulk", "list", "junk"):
        return True, "Mailinglisten-/Bulk-Header erkannt"
    if "abmelden" in body.lower() and "unsubscribe" in body.lower():
        return True, "Newsletter-Abmeldetext erkannt"
    return False, ""

def addresses_user_by_name(body: str, subject: str) -> bool:
    hay = f"{subject}\n{body[:1500]}".lower()
    return bool(re.search(rf"\b{USER_FIRST_NAME}\b", hay) or re.search(rf"\b{USER_LAST_NAME}\b", hay))

def has_previously_replied(db_path: str, sender_addr: str, subject: str) -> bool:
    if not os.path.exists(db_path):
        return False
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    norm_subj = normalize_subject(subject)
    try:
        if sender_addr and cur.execute(
            "SELECT 1 FROM messages WHERE (LOWER(COALESCE(folder,'')) LIKE '%sent%' OR LOWER(COALESCE(account,'')) LIKE '%sent%') AND LOWER(COALESCE(recipients,'') || ' ' || COALESCE(body_text,'')) LIKE ? LIMIT 1",
            (f"%{sender_addr.lower()}%",),
        ).fetchone():
            conn.close()
            return True
        if len(norm_subj) >= 5 and cur.execute(
            "SELECT 1 FROM messages WHERE (LOWER(COALESCE(folder,'')) LIKE '%sent%' OR LOWER(COALESCE(account,'')) LIKE '%sent%') AND LOWER(COALESCE(subject,'')) LIKE ? LIMIT 1",
            (f"%{norm_subj[:60]}%",),
        ).fetchone():
            conn.close()
            return True
    except sqlite3.OperationalError:
        pass
    conn.close()
    return False

def find_drafts_mailbox(imap: imaplib.IMAP4_SSL) -> str:
    typ, mailboxes = imap.list()
    if typ == "OK" and mailboxes:
        for raw in mailboxes:
            line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
            if "\\Drafts" in line:
                m = re.search(r'"([^"]+)"\s*$', line)
                return f'"{m.group(1)}"' if m else line.rsplit(" ", 1)[-1]
    return '"[Google Mail]/Entw&APw-rfe"'


def find_sent_mailbox(imap: imaplib.IMAP4_SSL) -> str:
    typ, mailboxes = imap.list()
    if typ == "OK" and mailboxes:
        for raw in mailboxes:
            line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
            if "\\Sent" in line:
                m = re.search(r'"([^"]+)"\s*$', line)
                return f'"{m.group(1)}"' if m else line.rsplit(" ", 1)[-1]
    return '"[Google Mail]/Gesendet"'

def inspect_imap_sent(imap: imaplib.IMAP4_SSL, sent_box: str, sender_addr: str, subject: str, orig_msg_id: str) -> tuple[bool, list[str]]:
    """Prueft im Gmail-Sent-Ordner: (1) wurde auf genau diese Mail schon geantwortet? (2) welche gesendeten Mails passen zum Kontakt/Thema?"""
    already_replied = False
    sent_snippets = []
    norm_subj = normalize_subject(subject)
    try:
        typ, _ = imap.select(sent_box, readonly=True)
        if typ != "OK":
            return False, []
        # 1) Pruefen, ob exakt diese Message-ID schon beantwortet wurde
        if orig_msg_id:
            t_id, d_id = imap.search(None, f'(HEADER "In-Reply-To" "{orig_msg_id}")')
            if t_id == "OK" and d_id and d_id[0]:
                already_replied = True
        # 2) Gesendete Mails an diesen Empfaenger laden (letzte 6 Treffer)
        if sender_addr:
            t_to, d_to = imap.search(None, f'(TO "{sender_addr}")')
            if t_to == "OK" and d_to and d_to[0]:
                for num in reversed(d_to[0].split()[-6:]):
                    _, mdata = imap.fetch(num, "(BODY.PEEK[])")
                    if not mdata or not mdata[0]:
                        continue
                    smsg = email.message_from_bytes(mdata[0][1], policy=email.policy.default)
                    s_subj = decode_mime_header(smsg.get("Subject"))
                    s_date = decode_mime_header(smsg.get("Date"))
                    s_in_reply = (smsg.get("In-Reply-To") or "").strip()
                    s_refs = (smsg.get("References") or "").strip()
                    if orig_msg_id and (orig_msg_id in s_in_reply or orig_msg_id in s_refs):
                        already_replied = True
                    s_body = extract_plain_body(smsg)[:500]
                    sent_snippets.append(f"[GESENDET {s_date}] An: {sender_addr} | Betreff: {s_subj} | Inhalt: {s_body}")
        # 3) Falls Betreff-Stichwort vorhanden, auch danach in Sent suchen
        if len(norm_subj) >= 6 and len(sent_snippets) < 4:
            kw = norm_subj.split()[0]
            if len(kw) >= 5:
                t_su, d_su = imap.search(None, f'(SUBJECT "{kw}")')
                if t_su == "OK" and d_su and d_su[0]:
                    for num in reversed(d_su[0].split()[-3:]):
                        _, mdata = imap.fetch(num, "(BODY.PEEK[])")
                        if not mdata or not mdata[0]:
                            continue
                        smsg = email.message_from_bytes(mdata[0][1], policy=email.policy.default)
                        s_subj = decode_mime_header(smsg.get("Subject"))
                        s_date = decode_mime_header(smsg.get("Date"))
                        s_body = extract_plain_body(smsg)[:400]
                        entry = f"[GESENDET {s_date}] Betreff: {s_subj} | Inhalt: {s_body}"
                        if entry not in sent_snippets:
                            sent_snippets.append(entry)
    except Exception as e:
        sent_snippets.append(f"[Hinweis: Sent-Abruf fehlerhaft: {e}]")
    finally:
        imap.select("INBOX", readonly=True)
    return already_replied, sent_snippets

def search_local_context(db_path: str, sender_email: str, subject: str, body: str) -> str:
    if not os.path.exists(db_path):
        return "Keine lokale Datenbank gefunden."
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    tokens = set(re.findall(r"[A-Za-zÄÖÜäöüß0-9\-]{4,}", f"{subject} {body[:1200]}"))
    stop = {"hallo", "guten", "bitte", "danke", "viele", "grüße", "gruesse", "rechnung", "betrag", "email", "mail", "sehr", "geehrte", "herr", "frau", "über", "oder", "aber", "nicht", "haben", "wurde", "schon", "noch"}
    keywords = [t for t in tokens if t.lower() not in stop][:6]
    snippets = []
    if sender_email:
        for r in cur.execute("SELECT mail_date, sender, subject, substr(COALESCE(body_text,''),1,400) AS s FROM messages WHERE LOWER(sender) LIKE ? OR LOWER(body_text) LIKE ? ORDER BY mail_date DESC LIMIT 5", (f"%{sender_email.lower()}%", f"%{sender_email.lower()}%")).fetchall():
            snippets.append(f"[Mail {r['mail_date']}] Von: {r['sender']} | Betreff: {r['subject']} | Auszug: {r['s']}")
    for kw in keywords:
        for a in cur.execute("SELECT a.mail_date, a.category, a.filename, a.summary, substr(COALESCE(a.extracted_text,''),1,300) AS txt, m.sender, m.subject FROM attachments a LEFT JOIN messages m ON m.msg_key=a.msg_key WHERE a.filename LIKE ? OR a.summary LIKE ? OR a.extracted_text LIKE ? ORDER BY a.mail_date DESC LIMIT 2", (f"%{kw}%", f"%{kw}%", f"%{kw}%")).fetchall():
            entry = f"[Beleg {a['mail_date']}] {a['category']} | {a['filename']} | Betreff: {a['subject']} | Summary: {a['summary'] or ''} | Text: {a['txt']}"
            if entry not in snippets:
                snippets.append(entry)
    conn.close()
    return "\n".join(snippets[:10]) if snippets else "Keine passenden frueheren Mails oder Belege gefunden."

def call_llm(api_base: str, model: str, sys_p: str, usr_p: str, temp: float = 0.1) -> str:
    req = urllib.request.Request(
        f"{api_base.rstrip('/')}/chat/completions",
        data=json.dumps({"model": model, "temperature": temp, "messages": [{"role": "system", "content": sys_p}, {"role": "user", "content": usr_p}]}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))["choices"][0]["message"]["content"].strip()

def build_draft(user_email: str, orig_msg: email.message.Message, reply_text: str, evidence: str) -> email.message.EmailMessage:
    orig_from = decode_mime_header(orig_msg.get("From"))
    orig_to = decode_mime_header(orig_msg.get("Reply-To")) or orig_from
    orig_subj = decode_mime_header(orig_msg.get("Subject")) or "(ohne Betreff)"
    orig_date = decode_mime_header(orig_msg.get("Date"))
    orig_id = (orig_msg.get("Message-ID") or "").strip()
    orig_refs = (orig_msg.get("References") or "").strip()
    quoted = "\n".join(f"> {l}" for l in extract_plain_body(orig_msg).splitlines())
    attr = f"Am {orig_date} schrieb {orig_from}:" if orig_date else f"{orig_from} schrieb:"
    note = f"[KI-Hinweis aus deinen Belegen/Mails: {evidence}]\n\n" if evidence else ""
    draft = email.message.EmailMessage(policy=email.policy.default)
    draft["From"] = user_email
    draft["To"] = orig_to
    draft["Subject"] = orig_subj if orig_subj.lower().startswith("re:") else f"Re: {orig_subj}"
    draft["Date"] = email.utils.formatdate(localtime=True)
    if orig_id:
        draft["In-Reply-To"] = orig_id
        draft["References"] = f"{orig_refs} {orig_id}".strip()
    draft.set_content(f"{note}{reply_text.strip()}\n\n{attr}\n{quoted}\n", subtype="plain", charset="utf-8")
    return draft

def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--env", default="/volume1/docker/studio-agent/workspace/.mail-reply.env")
    p.add_argument("--db", default="/volume1/docker/studio-agent/workspace/.mail-index/mail_index.sqlite")
    p.add_argument("--state-db", default="/volume1/docker/studio-agent/workspace/.mail-index/reply_state.sqlite")
    p.add_argument("--api-base", default="http://192.168.178.126:1234/v1")
    p.add_argument("--model", default="google/gemma-4-e4b")
    p.add_argument("--days", type=int, default=5)
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    load_env(args.env)
    user = os.environ.get("IMAP_USER", "londondenver@gmail.com")
    pw = os.environ.get("IMAP_PASS", "")
    if not pw:
        raise SystemExit("Fehler: IMAP_PASS fehlt in .mail-reply.env")

    st = sqlite3.connect(args.state_db)
    st.execute("CREATE TABLE IF NOT EXISTS processed_replies (message_id TEXT PRIMARY KEY, subject TEXT, sender TEXT, needs_reply INTEGER, reason TEXT, created_at TEXT)")
    st.commit()

    since_str = (datetime.now() - timedelta(days=args.days)).strftime("%d-%b-%Y")
    imap = imaplib.IMAP4_SSL(os.environ.get("IMAP_HOST", "imap.gmail.com"))
    imap.login(user, pw)
    try:
        drafts_box = find_drafts_mailbox(imap)
        sent_box = find_sent_mailbox(imap)
        print(f"Verbunden als {user} | Drafts: {drafts_box} | Sent: {sent_box}")
        imap.select("INBOX", readonly=True)
        _, data = imap.search(None, f'(SINCE "{since_str}")')
        nums = (data[0].split() if data and data[0] else [])[-args.limit:]
        for num in reversed(nums):
            _, mdata = imap.fetch(num, "(BODY.PEEK[])")
            orig = email.message_from_bytes(mdata[0][1], policy=email.policy.default)
            msg_id = (orig.get("Message-ID") or f"uid-{num.decode()}").strip()
            sender = decode_mime_header(orig.get("From"))
            subj = decode_mime_header(orig.get("Subject"))
            date_s = decode_mime_header(orig.get("Date"))
            if user.lower() in sender.lower():
                continue
            if not args.dry_run and st.execute("SELECT 1 FROM processed_replies WHERE message_id=?", (msg_id,)).fetchone():
                continue
            _, s_addr = email.utils.parseaddr(sender)
            body = extract_plain_body(orig)
            print(f"\nPruefe: '{subj}' von {sender}")
            skip, bot_r = is_obvious_newsletter_or_automated(orig, s_addr, body)
            if skip:
                print(f"  -> [Filter] Uebersprungen: {bot_r}")
                continue
            local_ctx, extra_terms = search_local_deep(args.db, subj, body)
            already_replied_exact, sent_hits = search_sent_deep(imap, sent_box, s_addr, subj, body, msg_id, extra_terms, decode_mime_header, extract_plain_body)
            if already_replied_exact:
                print("  -> [Sent-Check] Bereits per E-Mail beantwortet, uebersprungen.")
                continue
            prev_rep = bool(sent_hits) or has_previously_replied(args.db, s_addr, subj)
            named = addresses_user_by_name(body, subj)
            if not prev_rep and not named:
                print("  -> [Filter] Uebersprungen: Neue Mail ohne fruehere Antwort und ohne Namensnennung")
                continue
            ctx = ("=== GESENDET ===\n" + "\n".join(sent_hits) + "\n\n=== LOKAL ===\n" + local_ctx).strip()
            t_raw = call_llm(
                args.api_base, args.model,
                "Stufe 1 Triage fuer Arnulf Tian. Antworte NUR als JSON: {\"needs_reply\": bool, \"has_concrete_question\": bool, \"reason\": str, \"evidence_summary\": str}. Werbung/Newsletter/reine Infos -> false. Wenn previously_replied=false -> nur true bei konkreter Frage + Namensnennung.",
                f"previously_replied={prev_rep}, named_user={named}\nVon: {sender}\nBetreff: {subj}\nText:\n{body[:2800]}\n\nDB-Kontext:\n{ctx[:3000]}", 0.1
            )
            m_json = re.search(r"\{.*\}", t_raw, re.DOTALL)
            tri = json.loads(m_json.group(0)) if m_json else {"needs_reply": False, "reason": "Kein JSON"}
            needs = bool(tri.get("needs_reply")) and (prev_rep or bool(tri.get("has_concrete_question", True)))
            reason = str(tri.get("reason") or "")
            evid = str(tri.get("evidence_summary") or "")
            print(f"  -> [Stufe 1] prev={prev_rep} | named={named} | needs_reply={needs} | {reason}")
            if needs:
                r_txt = call_llm(
                    args.api_base, args.model,
                    "Stufe 2 Antwortentwurf im Namen von Arnulf Tian. Schreibe natuerlich in der Sprache der Mail, nutze gefundene Zahlungs-/Beleghinweise sachlich, ohne Platzhalter, mit passendem Gruss (z.B. 'Viele Grüße\\nArnulf'). Nur reiner Antworttext ohne Zitat.",
                    f"Von: {sender}\nBetreff: {subj}\nText:\n{body[:2500]}\n\nBelege/Hinweise: {evid}\nKontext:\n{ctx[:2000]}", 0.35
                )
                reconcile = call_llm(
                    args.api_base, args.model,
                    "Stufe 1.5 Fakten- & Nachrechnungs-Check (KEIN Brieftext, keine Anrede!). Liste NUR stichpunktartig auf: 1) Geforderter Betrag & Einzelpositionen (INV-...), 2) Gefundene Zahlungen/Belege von Arnulf (Datum, Betrag, Rechnung), 3) Offene Differenz, 4) Empfohlene PDF-Anhaenge. Max 8 Zeilen.",
                    f"Mail:\n{body[:1800]}\n\nKontext:\n{ctx[:8000]}",
                    0.1
                )
                print("  -> [Stufe 1.5 Nachrechnung] " + reconcile.replace("\n", " ")[:220])
                r_txt = call_llm(
                    args.api_base, args.model,
                    "Stufe 2 Antwortentwurf im Namen von Arnulf Tian in EXAKT derselben Sprache wie die eingehende Mail (z.B. Englisch bei englischer Mail). Nutze die Fakten aus der Nachrechnung (Rechnungsnummern, Betraege, bereits gesendete Zahlungsbelege, Bitte um Klaerung/Ledger). Kein Zitat, kein Platzhalter.",
                    f"Von: {sender}\nBetreff: {subj}\nText:\n{body[:1800]}\n\nNachrechnung:\n{reconcile}",
                    0.25
                )
                draft = build_draft(user, orig, r_txt, f"{evid}\n\nNachrechnung & Belege:\n{reconcile}")
                if args.dry_run:
                    print("  -> [Stufe 2 DRY-RUN] Entwurf:\n" + "-" * 40 + "\n" + draft.get_content()[:700])
                else:
                    print("  -> Gespeichert:", imap.append(drafts_box, "\\Draft", None, draft.as_bytes()))
            if not args.dry_run:
                st.execute("INSERT OR REPLACE INTO processed_replies VALUES (?,?,?,?,?,?)", (msg_id, subj, sender, int(needs), reason, datetime.now().isoformat()))
                st.commit()
    finally:
        imap.logout()
        st.close()

if __name__ == "__main__":
    main()
