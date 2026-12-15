import re, sqlite3, imaplib, email.message

def extract_amounts_and_refs(text: str) -> tuple[list[str], list[str]]:
    amounts = list(dict.fromkeys(m.replace(",", ".") for m in re.findall(r"\b\d{1,3}(?:[.,]\d{3})*[.,]\d{2}\b", text)))
    refs = list(dict.fromkeys(re.sub(r"\s+", "-", m.upper()) for m in re.findall(r"\b(?:INV|RE|RG|BILL|INVOICE)[-\s#]?\d{2,}\b", text, flags=re.I)))
    return amounts[:8], refs[:8]

def get_attachment_names(msg: email.message.Message, decode_fn) -> list[str]:
    names = []
    for part in (msg.walk() if msg.is_multipart() else [msg]):
        fn = part.get_filename()
        if fn:
            names.append(decode_fn(fn))
    return names

def search_sent_deep(imap: imaplib.IMAP4_SSL, sent_box: str, sender_addr: str, subject: str, body: str, orig_msg_id: str, extra_terms: list[str], decode_fn, body_fn) -> tuple[bool, list[str]]:
    already_replied = False
    hits = {}
    try:
        if imap.select(sent_box, readonly=True)[0] != "OK":
            return False, []
        if orig_msg_id:
            t_id, d_id = imap.search(None, f'(HEADER "In-Reply-To" "{orig_msg_id}")')
            if t_id == "OK" and d_id and d_id[0]:
                already_replied = True
        amounts, refs = extract_amounts_and_refs(f"{subject} {body}")
        queries = ([f'(TO "{sender_addr}")'] if sender_addr else []) + [f'(TEXT "{r}")' for r in refs] + [f'(TEXT "{a.split(".")[0]}")' for a in amounts if len(a.split(".")[0]) >= 2]
        for term in extra_terms[:8]:
            clean = re.sub(r"[^A-Za-z0-9._@-]", "", term)
            if len(clean) >= 4:
                queries.append(f'(TEXT "{clean}")')
        nums = set()
        for q in dict.fromkeys(queries):
            try:
                t_q, d_q = imap.search(None, q)
                if t_q == "OK" and d_q and d_q[0]:
                    nums.update(d_q[0].split()[-10:])
            except Exception:
                pass
        for num in sorted(nums, key=lambda x: int(x), reverse=True)[:20]:
            _, mdata = imap.fetch(num, "(BODY.PEEK[])")
            if not mdata or not mdata[0]:
                continue
            smsg = email.message_from_bytes(mdata[0][1], policy=email.policy.default)
            if orig_msg_id and (orig_msg_id in (smsg.get("In-Reply-To") or "") or orig_msg_id in (smsg.get("References") or "")):
                already_replied = True
            atts = get_attachment_names(smsg, decode_fn)
            att_txt = f" | Anhaenge: {', '.join(atts)}" if atts else ""
            hits[num] = f"[GESENDET {decode_fn(smsg.get('Date'))}] An: {decode_fn(smsg.get('To'))} | Betreff: {decode_fn(smsg.get('Subject'))}{att_txt}\n  {body_fn(smsg)[:800]}"
    except Exception as e:
        hits[b"0"] = f"[Hinweis: Sent-Abruf fehlerhaft: {e}]"
    finally:
        imap.select("INBOX", readonly=True)
    return already_replied, list(hits.values())

def search_local_deep(db_path: str, subject: str, body: str) -> tuple[str, list[str]]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    amounts, refs = extract_amounts_and_refs(f"{subject} {body}")
    stop = {"hallo", "guten", "bitte", "danke", "dear", "please", "thank", "regards", "overdue", "appear", "could", "would"}
    words = [w for w in re.findall(r"[A-Za-zÄÖÜäöüß0-9\-]{5,}", f"{subject} {body[:1200]}") if w.lower() not in stop]
    terms = list(dict.fromkeys(refs + [a.replace(".", ",") for a in amounts] + amounts + words[:6]))
    snips, extra = [], list(refs)
    for t in terms[:10]:
        for r in cur.execute("SELECT mail_date, sender, subject, substr(COALESCE(body_text,''),1,600) AS s FROM messages WHERE sender LIKE ? OR subject LIKE ? OR body_text LIKE ? ORDER BY mail_date DESC LIMIT 3", (f"%{t}%", f"%{t}%", f"%{t}%")).fetchall():
            entry = f"[MAIL {r['mail_date']}] Von: {r['sender']} | Betreff: {r['subject']} | {r['s']}"
            if entry not in snips:
                snips.append(entry)
                extra.extend(extract_amounts_and_refs(f"{r['subject']} {r['s']}")[1])
        for a in cur.execute("SELECT a.mail_date, a.filename, a.summary, substr(COALESCE(a.extracted_text,''),1,1200) AS txt, m.sender, m.subject FROM attachments a LEFT JOIN messages m ON m.msg_key=a.msg_key WHERE a.filename LIKE ? OR a.summary LIKE ? OR a.extracted_text LIKE ? ORDER BY a.mail_date DESC LIMIT 3", (f"%{t}%", f"%{t}%", f"%{t}%")).fetchall():
            entry = f"[BELEG {a['mail_date']}] Datei: {a['filename']} | Von: {a['sender']} | {a['summary'] or ''}\n  {a['txt']}"
            if entry not in snips:
                snips.append(entry)
                extra.extend(extract_amounts_and_refs(f"{a['summary'] or ''} {a['txt']}")[1])
    for ref in list(dict.fromkeys(extra))[:6]:
        if ref in terms:
            continue
        for a in cur.execute("SELECT a.mail_date, a.filename, substr(COALESCE(a.extracted_text,''),1,800) AS txt, m.sender FROM attachments a LEFT JOIN messages m ON m.msg_key=a.msg_key WHERE a.filename LIKE ? OR a.summary LIKE ? OR a.extracted_text LIKE ? ORDER BY a.mail_date DESC LIMIT 2", (f"%{ref}%", f"%{ref}%", f"%{ref}%")).fetchall():
            entry = f"[BELEG {a['mail_date']}] Datei: {a['filename']} | Von: {a['sender']} | {a['txt']}"
            if entry not in snips:
                snips.append(entry)
    conn.close()
    return ("\n".join(snips[:16]) if snips else "Keine lokalen Belege gefunden."), list(dict.fromkeys(extra + words[:3]))
