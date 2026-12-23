#!/usr/bin/env python3
import argparse
import email
import hashlib
import html
import re
import json
import math
import mimetypes
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs, unquote, urlencode, urlparse
import urllib.request

CATEGORY_META = {
    "versicherung": ("🛡️", "Versicherung"),
    "vermietung": ("🏠", "Vermietung"),
    "finanzen": ("💰", "Finanzen & Steuern"),
    "einkauf": ("🛒", "Einkauf"),
    "sonstiges": ("📎", "Sonstiges"),
}

FILE_ICONS = {
    ".pdf": "📕",
    ".jpg": "🖼️",
    ".jpeg": "🖼️",
    ".png": "🖼️",
    ".ics": "📅",
    ".csv": "📊",
    ".xlsx": "📊",
    ".txt": "📄",
}


def get_db_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def detect_account_expr(conn: sqlite3.Connection) -> str:
    m_cols = get_db_columns(conn, "messages")
    a_cols = get_db_columns(conn, "attachments")
    if "account" in m_cols:
        return "COALESCE(NULLIF(m.account, ''), 'unbekannt')"
    if "mailbox" in m_cols:
        return "COALESCE(NULLIF(m.mailbox, ''), 'unbekannt')"
    if "source" in m_cols:
        return "COALESCE(NULLIF(m.source, ''), 'unbekannt')"
    if "account" in a_cols:
        return "COALESCE(NULLIF(a.account, ''), 'unbekannt')"
    return (
        "CASE "
        "WHEN instr(a.stored_path, '_gmail') > 0 THEN "
        "substr(a.stored_path, instr(a.stored_path, '_gmail') + 1, "
        "instr(substr(a.stored_path, instr(a.stored_path, '_gmail') + 1), '_') - 1) "
        "ELSE 'standard' END"
    )


def build_file_url(stored_path: str, yc_path: str, attachments_root: Path) -> str:
    chosen = yc_path or stored_path
    if not chosen:
        return "#"
    p = Path(chosen)
    try:
        rel = p.relative_to(attachments_root)
        return "/files/" + "/".join(rel.parts)
    except ValueError:
        parts = p.parts
        if "mail-attachments" in parts:
            idx = parts.index("mail-attachments")
            return "/files/" + "/".join(parts[idx + 1 :])
        return "/files/" + p.name






AMOUNT_RE = re.compile(
    r"(?:(?:€|eur|chf|usd|\$)\s*)?(\d{1,3}(?:[.\s]\d{3})*(?:,\d{1,2})|\d+(?:[.,]\d{1,2})?)(?:\s*(?:€|eur|chf|usd|\$))?",
    re.IGNORECASE,
)

def parse_amount_input(raw: str) -> float | None:
    s = (raw or "").strip().replace("€", "").replace("EUR", "").replace("eur", "").replace(" ", "")
    if not s:
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        val = float(s)
        return val if val >= 0 else None
    except ValueError:
        return None


def format_eur_amount(val: float | None) -> str:
    if val is None:
        return ""
    return f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"

def extract_best_amount(*texts: str) -> float | None:
    joined = "\n".join(t for t in texts if t)
    if not joined:
        return None
    total_keywords = ("gesamt", "summe", "endbetrag", "rechnungsbetrag", "zahlbetrag", "gesamtpreis", "total")
    best_total: float | None = None
    best_any: float | None = None
    for m in AMOUNT_RE.finditer(joined):
        raw_num = m.group(1)
        full_match = m.group(0).lower()
        has_currency = any(tok in full_match for tok in ("€", "eur", "chf", "usd", "$"))
        val = parse_amount_input(raw_num)
        if val is None or val <= 0:
            continue
        # Reine vierstellige Zahlen ohne Waehrung und ohne Komma/Punkt sind oft Jahreszahlen/PLZ
        if not has_currency and "," not in raw_num and "." not in raw_num and len(raw_num) == 4 and 1900 <= int(val) <= 2100:
            continue
        ctx = joined[max(0, m.start() - 45):min(len(joined), m.end() + 45)].lower()
        if any(k in ctx for k in total_keywords):
            if best_total is None or val > best_total:
                best_total = val
        if best_any is None or val > best_any:
            best_any = val
    return best_total if best_total is not None else best_any


def build_search_cache_key(
    params: dict[str, list[str]],
    q_text: str,
    date_from: str,
    date_to: str,
    sort_by: str,
    per_page: int,
    page: int,
    amount_min: str = "",
    amount_max: str = "",
) -> str:
    payload = {
        "q": q_text.strip(),
        "date_from": date_from.strip(),
        "date_to": date_to.strip(),
        "amount_min": amount_min.strip(),
        "amount_max": amount_max.strip(),
        "sort": sort_by,
        "per_page": per_page,
        "page": page,
        "account": sorted(params.get("account", [])),
        "category": sorted(c.lower() for c in params.get("category", [])),
        "unclassified": params.get("unclassified", [""])[0] == "1",
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def get_cached_search(conn: sqlite3.Connection, cache_key: str) -> tuple[int, list[dict], str] | None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS search_cache (
            cache_key TEXT PRIMARY KEY,
            total_rows INTEGER NOT NULL,
            items_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    row = conn.execute(
        "SELECT total_rows, items_json, created_at FROM search_cache WHERE cache_key = ?",
        (cache_key,),
    ).fetchone()
    if not row:
        return None
    try:
        loaded = json.loads(row[1])
        if isinstance(loaded, list):
            return int(row[0]), loaded, str(row[2] or "")
    except Exception:
        return None
    return None


def save_cached_search(conn: sqlite3.Connection, cache_key: str, total_rows: int, items: list[dict]) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS search_cache (
            cache_key TEXT PRIMARY KEY,
            total_rows INTEGER NOT NULL,
            items_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        INSERT INTO search_cache (cache_key, total_rows, items_json, created_at)
        VALUES (?, ?, ?, datetime('now', 'localtime'))
        ON CONFLICT(cache_key) DO UPDATE SET
            total_rows = excluded.total_rows,
            items_json = excluded.items_json,
            created_at = datetime('now', 'localtime')
        """,
        (cache_key, int(total_rows), json.dumps(items, ensure_ascii=False)),
    )
    conn.commit()


def build_ai_cache_key(model: str, params: dict[str, list[str]], q_text: str, date_from: str, date_to: str) -> str:
    payload = {
        "model": model,
        "q": q_text.strip(),
        "date_from": date_from.strip(),
        "date_to": date_to.strip(),
        "account": sorted(params.get("account", [])),
        "category": sorted(c.lower() for c in params.get("category", [])),
        "unclassified": params.get("unclassified", [""])[0] == "1",
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def get_or_compute_ai_answer(
    db_path: Path,
    api_base: str,
    model: str,
    params: dict[str, list[str]],
    q_text: str,
    date_from: str,
    date_to: str,
    items: list[dict],
    force_refresh: bool = False,
) -> tuple[str, bool, str]:
    cache_key = build_ai_cache_key(model, params, q_text, date_from, date_to)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_cache (
                cache_key TEXT PRIMARY KEY,
                model TEXT NOT NULL,
                query_text TEXT NOT NULL,
                filter_json TEXT NOT NULL,
                answer_text TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()
        if not force_refresh:
            row = conn.execute(
                "SELECT answer_text, created_at FROM ai_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if row and row[0]:
                return row[0], True, str(row[1] or "")

        ai_text = ask_lm_studio(api_base, model, q_text, items)
        filter_json = json.dumps(
            {
                "date_from": date_from,
                "date_to": date_to,
                "account": sorted(params.get("account", [])),
                "category": sorted(params.get("category", [])),
                "unclassified": params.get("unclassified", [""])[0] == "1",
            },
            ensure_ascii=False,
        )
        conn.execute(
            """
            INSERT INTO ai_cache (cache_key, model, query_text, filter_json, answer_text, created_at)
            VALUES (?, ?, ?, ?, ?, datetime('now', 'localtime'))
            ON CONFLICT(cache_key) DO UPDATE SET
                answer_text = excluded.answer_text,
                filter_json = excluded.filter_json,
                created_at = datetime('now', 'localtime')
            """,
            (cache_key, model, q_text, filter_json, ai_text),
        )
        conn.commit()
        return ai_text, False, ""
    finally:
        conn.close()


def format_ai_output_html(ai_text: str, items: list[dict], attachments_root: Path) -> str:
    esc = html.escape(ai_text or "")
    esc = re.sub(r"^###\s+(.+)$", r"<h4 style=\"margin:14px 0 6px 0;font-size:1rem;\">\1</h4>", esc, flags=re.MULTILINE)
    esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
    esc = esc.replace("\n", "<br>")

    source_chips = []
    for idx, it in enumerate(items[:15], 1):
        mk = (it.get("msg_key") or "").strip()
        fname = (it.get("filename") or "Anhang").strip()
        furl = build_file_url(it.get("stored_path") or "", it.get("yc_path") or "", attachments_root)
        mail_href = "/mail?" + urlencode({"msg_key": mk}) if mk else ""
        parts = [f"<span style=\"font-weight:700;color:#334155;\">[{idx}]</span>"]
        if mail_href:
            parts.append(
                f"<a href=\"{html.escape(mail_href, quote=True)}\" target=\"_blank\" "
                f"style=\"display:inline-block;padding:2px 8px;border-radius:999px;background:#e2e8f0;"
                f"color:#0f172a;font-size:0.75rem;font-weight:600;text-decoration:none;white-space:nowrap;\">"
                f"✉️ Original-Mail</a>"
            )
        if furl:
            parts.append(
                f"<a href=\"{html.escape(furl, quote=True)}\" target=\"_blank\" "
                f"style=\"display:inline-block;padding:2px 8px;border-radius:999px;background:#dbeafe;"
                f"color:#1e40af;font-size:0.75rem;font-weight:600;text-decoration:none;white-space:nowrap;\">"
                f"📎 {html.escape(fname[:36])}</a>"
            )
        source_chips.append(
            "<span style=\"display:inline-flex;align-items:center;gap:4px;margin:3px 6px 3px 0;\">"
            + "".join(parts)
            + "</span>"
        )

    sources_block = ""
    if source_chips:
        sources_block = (
            "<div style=\"margin-top:14px;padding-top:10px;border-top:1px solid #bfdbfe;\">"
            "<div style=\"font-size:0.78rem;font-weight:700;color:#1e3a8a;margin-bottom:6px;\">"
            "Quellen aus dieser Treffer-Auswahl (Original-Mail &amp; Anhang):</div>"
            "<div style=\"display:flex;flex-wrap:wrap;align-items:center;\">"
            + "".join(source_chips)
            + "</div></div>"
        )
    return esc + sources_block


def ask_lm_studio(api_base: str, model: str, question: str, rows: list[dict]) -> str:
    if not rows:
        return "Keine Treffer vorhanden, die an LM Studio übergeben werden könnten."
    blocks = []
    for idx, r in enumerate(rows[:15], 1):
        excerpt = (r.get("extracted_text") or r.get("body_text") or "")[:1100]
        blocks.append(
            f"[{idx}] Datum: {r['mail_date'][:10]} | Konto: {r['account']} | "
            f"Kategorie: {r['category']} | Absender: {r['sender']} | "
            f"Betreff: {r['subject']} | Anhang: {r['filename']}\n"
            f"Kurzinfo: {r['summary'] or '-'}\nTextauszug: {excerpt}"
        )
    sys_prompt = (
        "Du wertest gefilterte E-Mails und Rechnungs-/Beleg-Anhänge für Steuer- und Arbeitszwecke auf Deutsch aus. "
        "Antworte klar strukturiert in kurzen Absätzen oder Aufzählungspunkten und nenne zu jeder Aussage "
        "Datum, Konto, Absender und Anhangsnamen."
    )
    user_prompt = f"Frage / Suchauftrag: {question}\n\nGefundene Belege:\n" + "\n---\n".join(blocks)
    payload = {
        "model": model,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    req = urllib.request.Request(
        api_base.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer lm-studio"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"].strip()


def render_page(
    db_path: Path,
    attachments_root: Path,
    api_base: str,
    model: str,
    params: dict[str, list[str]],
) -> str:
    conn = sqlite3.connect(str(db_path))
    try:
        acc_expr = detect_account_expr(conn)
        a_cols = get_db_columns(conn, "attachments")
        has_yc = "year_category_path" in a_cols
        has_cat = "category" in a_cols
        has_sum = "summary" in a_cols

        acc_rows = conn.execute(
            f"SELECT DISTINCT {acc_expr} AS acc FROM attachments a "
            f"JOIN messages m ON m.msg_key = a.msg_key "
            f"UNION "
            f"SELECT DISTINCT {acc_expr} AS acc FROM messages m "
            f"LEFT JOIN attachments a ON m.msg_key = a.msg_key"
        ).fetchall()
        accounts = sorted({str(r[0]).strip() for r in acc_rows if r[0] and str(r[0]).strip()})
        m_cols_yr = get_db_columns(conn, "messages")
        a_cols_yr = get_db_columns(conn, "attachments")
        yr_queries = []
        if "mail_date" in a_cols_yr:
            yr_queries.append("SELECT DISTINCT substr(mail_date, 1, 4) AS yr FROM attachments WHERE length(mail_date) >= 4")
        if "mail_date" in m_cols_yr:
            yr_queries.append("SELECT DISTINCT substr(mail_date, 1, 4) AS yr FROM messages WHERE length(mail_date) >= 4")
        if "tax_year" in a_cols_yr:
            yr_queries.append("SELECT DISTINCT CAST(tax_year AS TEXT) AS yr FROM attachments WHERE tax_year IS NOT NULL")
        yr_set = set()
        for q_yr in yr_queries:
            for (yr_val,) in conn.execute(q_yr).fetchall():
                if yr_val and str(yr_val).strip().isdigit() and 1990 <= int(str(yr_val).strip()) <= 2035:
                    yr_set.add(str(yr_val).strip())
        years = sorted(yr_set, reverse=True)

        selected_accounts = params.get("account", [])
        selected_cats = params.get("category", [])
        include_unclassified = params.get("unclassified", ["1" if not params else ""])[0] == "1"
        q_text = (params.get("q", [""])[0]).strip()
        ai_mode = params.get("ai", ["0"])[0] == "1"
        date_from = (params.get("date_from", [""])[0]).strip()
        date_to = (params.get("date_to", [""])[0]).strip()
        amount_min = (params.get("amount_min", [""])[0]).strip()
        amount_max = (params.get("amount_max", [""])[0]).strip()
        amt_min_val = parse_amount_input(amount_min)
        amt_max_val = parse_amount_input(amount_max)
        sort_by = params.get("sort", ["date_desc"])[0]
        try:
            per_page = max(5, min(200, int(params.get("per_page", ["25"])[0])))
        except ValueError:
            per_page = 25
        try:
            page = max(1, int(params.get("page", ["1"])[0]))
        except ValueError:
            page = 1

        where = []
        sql_params: list = []

        if selected_accounts:
            placeholders = ",".join("?" for _ in selected_accounts)
            where.append(f"({acc_expr}) IN ({placeholders})")
            sql_params.extend(selected_accounts)

        if selected_cats and has_cat:
            cat_conds = []
            norm_cats = [c.lower() for c in selected_cats]
            placeholders = ",".join("?" for _ in norm_cats)
            cat_conds.append(f"LOWER(COALESCE(a.category, '')) IN ({placeholders})")
            sql_params.extend(norm_cats)
            if include_unclassified:
                cat_conds.append("(a.category IS NULL OR a.category = '')")
            where.append("(" + " OR ".join(cat_conds) + ")")
        elif not include_unclassified and has_cat:
            where.append("(a.category IS NOT NULL AND a.category != '')")

        if date_from:
            where.append("substr(a.mail_date, 1, 10) >= ?")
            sql_params.append(date_from)
        if date_to:
            where.append("substr(a.mail_date, 1, 10) <= ?")
            sql_params.append(date_to)

        if q_text:
            for token in q_text.split():
                like = f"%{token}%"
                sum_col = "COALESCE(a.summary, '')" if has_sum else "''"
                where.append(
                    f"(m.subject LIKE ? OR m.sender LIKE ? OR a.filename LIKE ? "
                    f"OR a.extracted_text LIKE ? OR m.body_text LIKE ? OR {sum_col} LIKE ?)"
                )
                sql_params.extend([like, like, like, like, like, like])

        where_sql = ("WHERE " + " AND ".join(where)) if where else ""

        sort_map = {
            "date_desc": "a.mail_date DESC",
            "date_asc": "a.mail_date ASC",
            "file_asc": "a.filename ASC",
            "sender_asc": "m.sender ASC",
            "cat_asc": "COALESCE(a.category, 'zzz') ASC, a.mail_date DESC",
        }
        order_sql = sort_map.get(sort_by, "a.mail_date DESC")

        force_refresh_search = params.get("refresh_search", [""])[0] == "1" or params.get("refresh_ai", [""])[0] == "1"
        s_cache_key = build_search_cache_key(params, q_text, date_from, date_to, sort_by, per_page, page, amount_min, amount_max)
        cached_search = None if force_refresh_search else get_cached_search(conn, s_cache_key)

        if cached_search is not None:
            total_rows, items, search_cached_at = cached_search
            search_from_cache = True
            total_pages = max(1, math.ceil(total_rows / per_page))
        if "offset" not in locals():
            offset = (max(1, min(page, total_pages)) - 1) * per_page if "total_pages" in locals() else (page - 1) * per_page
            total_pages = max(1, int(locals().get('total_pages') or 1))
            if page > total_pages:
                page = total_pages
        else:
            search_from_cache = False
            search_cached_at = ""
            total_rows = conn.execute(
                f"SELECT COUNT(*) FROM attachments a JOIN messages m ON m.msg_key = a.msg_key {where_sql}",
                sql_params,
            ).fetchone()[0]

            total_pages = max(1, math.ceil(total_rows / per_page))
            if page > total_pages:
                page = total_pages
            offset = (page - 1) * per_page

            cat_sel = "COALESCE(NULLIF(a.category, ''), 'unbekannt')" if has_cat else "'unbekannt'"
            yc_sel = "COALESCE(a.year_category_path, '')" if has_yc else "''"
            sum_sel = "COALESCE(a.summary, '')" if has_sum else "''"

            raw_rows = conn.execute(
                f"""
                SELECT a.mail_date, {acc_expr} AS acc, m.sender, m.subject,
                       a.filename, a.stored_path, {cat_sel} AS cat, {yc_sel} AS yc_path,
                       {sum_sel} AS summary, a.extracted_text, m.body_text, a.size_bytes, m.msg_key
                FROM attachments a
                JOIN messages m ON m.msg_key = a.msg_key
                {where_sql}
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?
                """,
                (*sql_params, per_page, offset),
            ).fetchall()

            items = [
                {
                    "mail_date": r[0] or "",
                    "account": r[1] or "standard",
                    "sender": r[2] or "-",
                    "subject": r[3] or "-",
                    "filename": r[4] or "datei",
                    "stored_path": r[5] or "",
                    "category": (r[6] or "unbekannt").lower(),
                    "yc_path": r[7] or "",
                    "summary": r[8] or "",
                    "extracted_text": r[9] or "",
                    "body_text": r[10] or "",
                    "size_bytes": r[11] or 0,
                    "msg_key": r[12] or "",
                }
                for r in raw_rows
            ]
            if amt_min_val is not None or amt_max_val is not None:
                filtered_items = []
                for it in items:
                    det_amt = extract_best_amount(it.get("summary", ""), it.get("extracted_text", ""), it.get("subject", ""), it.get("body_text", ""))
                    if det_amt is None:
                        continue
                    if amt_min_val is not None and det_amt < amt_min_val:
                        continue
                    if amt_max_val is not None and det_amt > amt_max_val:
                        continue
                    it["detected_amount"] = det_amt
                    filtered_items.append(it)
                items = filtered_items
                total_rows = len(items)
                total_pages = max(1, math.ceil(total_rows / per_page))
                if page > total_pages:
                    page = total_pages
                offset = (page - 1) * per_page
                items = items[offset : offset + per_page]
            save_cached_search(conn, s_cache_key, total_rows, items)
    finally:
        conn.close()

    ai_answer_html = ""
    force_refresh = params.get("refresh_ai", ["0"])[0] == "1"
    if ai_mode and q_text:
        try:
            ai_text, from_cache, cached_at = get_or_compute_ai_answer(
                db_path, api_base, model, params, q_text, date_from, date_to, items, force_refresh=force_refresh
            )
            ai_formatted = format_ai_output_html(ai_text, items, attachments_root)
            ai_answer_html = f"""
            <div class="ai-box">
              <div class="ai-title">🤖 KI-Auswertung (LM Studio · {html.escape(model)})</div>
              <div class="ai-body">{ai_formatted}</div>
            </div>
            """
        except Exception as exc:
            ai_answer_html = f"""
            <div class="ai-box ai-error">
              <div class="ai-title">⚠️ LM Studio nicht erreichbar</div>
              <div class="ai-body">{html.escape(str(exc))}</div>
            </div>
            """

    acc_checks = []
    for acc in accounts:
        checked = "checked" if (not selected_accounts or acc in selected_accounts) else ""
        acc_checks.append(
            f'<label class="chip"><input type="checkbox" name="account" value="{html.escape(acc)}" {checked}> '
            f'📧 {html.escape(acc)}</label>'
        )

    cat_checks = []
    for key, (icon, label) in CATEGORY_META.items():
        checked = "checked" if (not selected_cats or key in selected_cats) else ""
        cat_checks.append(
            f'<label class="chip"><input type="checkbox" name="category" value="{key}" {checked}> '
            f'{icon} {html.escape(label)}</label>'
        )
    uncls_checked = "checked" if include_unclassified else ""
    cat_checks.append(
        f'<label class="chip chip-muted"><input type="checkbox" name="unclassified" value="1" {uncls_checked}> '
        f'❔ Unklassifiziert</label>'
    )

    year_btns = [
        f'<button type="button" class="btn-year" onclick="setYear(\'{yr}\')">{yr}</button>'
        for yr in years[:8]
    ]

    def norm_stack_key(item: dict) -> str:
        subj = re.sub(r"^(?:re|aw|fwd|fw|wg)\s*:\s*", "", (item.get("subject") or "").strip(), flags=re.IGNORECASE)
        subj = re.sub(r"\s+", " ", subj).strip().lower()
        return subj or (item.get("msg_key") or f"id:{id(item)}")

    def render_single_row(it: dict, extra_badge: str = "") -> str:
        cat = it["category"]
        c_icon, c_label = CATEGORY_META.get(cat, ("❔", cat.capitalize()))
        ext = Path(it["filename"]).suffix.lower()
        f_icon = FILE_ICONS.get(ext, "📄")
        url = build_file_url(it["stored_path"], it["yc_path"], attachments_root)
        kb = max(1, round((it["size_bytes"] or 0) / 1024))
        summary_txt = it["summary"] or (it["extracted_text"][:180].strip() + "…" if it["extracted_text"] else "—")
        mail_href = "/mail?" + urlencode({"msg_key": it["msg_key"]}) if it.get("msg_key") else ""
        mail_link = (
            f' <a href="{html.escape(mail_href, quote=True)}" target="_blank" '
            f'style="display:inline-block;margin-left:6px;padding:2px 8px;border-radius:999px;'
            f'background:#e2e8f0;color:#0f172a;font-size:0.76rem;font-weight:600;'
            f'text-decoration:none;white-space:nowrap;vertical-align:middle;">✉️ Original-Mail</a>'
            if mail_href else ""
        )
        return (
            "<tr>"
            f"<td class='mono'>{html.escape(it['mail_date'][:10])}</td>"
            f"<td><span class='tag-acc'>{html.escape(it['account'])}</span></td>"
            f"<td><span class='tag-cat'>{c_icon} {html.escape(c_label)}</span></td>"
            f"<td class='file-col'>{f_icon} <a href='{html.escape(url, quote=True)}' target='_blank'>"
            f"{html.escape(it['filename'])}</a> <span class='size'>({kb} KB)</span>{mail_link}</td>"
            f"<td><strong>{html.escape(it['sender'])}</strong>{extra_badge}<br>"
            f"<span class='muted'>{html.escape(it['subject'])}</span></td>"
            f"<td>{html.escape(summary_txt)}</td>"
            "</tr>"
        )

    stacks, stack_idx = [], {}
    if 'items' not in locals() or items is None:
        items = []
    for it in items:
        sk = norm_stack_key(it)
        if sk not in stack_idx:
            stack_idx[sk] = len(stacks)
            stacks.append([])
        stacks[stack_idx[sk]].append(it)

    rows_html = []
    for grp in stacks:
        head = grp[0]
        if len(grp) == 1:
            rows_html.append(render_single_row(head))
        else:
            badge = f' <span class="tag-acc" style="background:#dbeafe;color:#1e40af;">📚 Stack ({len(grp)})</span>'
            rows_html.append(render_single_row(head, extra_badge=badge))
            sub_rows = "".join(render_single_row(sub) for sub in grp[1:])
            rows_html.append(
                "<tr><td colspan='6' style='background:#f8fafc;padding:6px 12px;'>"
                f"<details><summary style='cursor:pointer;font-size:0.85rem;color:#334155;'>"
                f"Weitere {len(grp) - 1} E-Mail(s)/Anhang im Stack anzeigen</summary>"
                f"<table style='width:100%;margin-top:8px;border-collapse:collapse;'>{sub_rows}</table>"
                "</details></td></tr>"
            )
    if not rows_html:
        rows_html.append("<tr><td colspan='6' class='empty'>Keine passenden Belege oder Anhänge gefunden.</td></tr>")

    def page_link(target_p: int, label: str, active: bool = False, disabled: bool = False) -> str:
        if disabled:
            return f"<span class='pg disabled'>{html.escape(label)}</span>"
        q_copy = {k: list(v) for k, v in params.items()}
        q_copy["page"] = [str(target_p)]
        href = "/?" + urlencode(q_copy, doseq=True)
        cls = "pg active" if active else "pg"
        return f"<a class='{cls}' href='{html.escape(href, quote=True)}'>{html.escape(label)}</a>"

    pg_items = [page_link(page - 1, "« Zurück", disabled=(page <= 1))]
    window_start = max(1, page - 2)
    window_end = min(total_pages, page + 2)
    if window_start > 1:
        pg_items.append(page_link(1, "Seite 1", active=(page == 1)))
        if window_start > 2:
            pg_items.append("<span class='pg-dots'>…</span>")
    for p_num in range(window_start, window_end + 1):
        pg_items.append(page_link(p_num, f"Seite {p_num}", active=(p_num == page)))
    if window_end < total_pages:
        if window_end < total_pages - 1:
            pg_items.append("<span class='pg-dots'>…</span>")
        pg_items.append(page_link(total_pages, f"Seite {total_pages}", active=(page == total_pages)))
    pg_items.append(page_link(page + 1, "Weiter »", disabled=(page >= total_pages)))

    def sel_opt(val: str, current: str, text: str) -> str:
        s = "selected" if val == current else ""
        return f"<option value='{val}' {s}>{html.escape(text)}</option>"

    if "per_page" not in locals():
        per_page = 25
    if "total_rows" not in locals():
        total_rows = len(items) if "items" in locals() else 0
    if "total_pages" not in locals():
        total_pages = max(1, math.ceil(total_rows / max(1, per_page)))
    if "page" not in locals():
        page = 1
    if "offset" not in locals():
        offset = (max(1, min(page, total_pages)) - 1) * per_page
    return f"""<!DOCTYPE html>
<html lang="de">
<head>
  <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2064%2064%22%3E%0A%20%20%3Cdefs%3E%0A%20%20%20%20%3ClinearGradient%20id%3D%22bg%22%20x1%3D%220%22%20y1%3D%220%22%20x2%3D%221%22%20y2%3D%221%22%3E%0A%20%20%20%20%20%20%3Cstop%20offset%3D%220%25%22%20stop-color%3D%22%231d4ed8%22%2F%3E%0A%20%20%20%20%20%20%3Cstop%20offset%3D%22100%25%22%20stop-color%3D%22%237c3aed%22%2F%3E%0A%20%20%20%20%3C%2FlinearGradient%3E%0A%20%20%3C%2Fdefs%3E%0A%20%20%3Crect%20x%3D%224%22%20y%3D%224%22%20width%3D%2256%22%20height%3D%2256%22%20rx%3D%2214%22%20fill%3D%22url%28%23bg%29%22%2F%3E%0A%20%20%3Crect%20x%3D%2213%22%20y%3D%2220%22%20width%3D%2238%22%20height%3D%2226%22%20rx%3D%224%22%20fill%3D%22%23ffffff%22%2F%3E%0A%20%20%3Cpath%20d%3D%22M14%2021%20L32%2035%20L50%2021%22%20fill%3D%22none%22%20stroke%3D%22%231e3a8a%22%20stroke-width%3D%223.5%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%2F%3E%0A%20%20%3Ccircle%20cx%3D%2248%22%20cy%3D%2217%22%20r%3D%2210%22%20fill%3D%22%23fbbf24%22%2F%3E%0A%20%20%3Cpath%20d%3D%22M48%2011%20L49.6%2015.4%20L54%2017%20L49.6%2018.6%20L48%2023%20L46.4%2018.6%20L42%2017%20L46.4%2015.4%20Z%22%20fill%3D%22%231e1b4b%22%2F%3E%0A%3C%2Fsvg%3E">
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Beleg- &amp; Anhangs-Suche · Steuer &amp; Archiv</title>
  <style>
    :root {{
      --bg: #f4f6f9; --card: #ffffff; --text: #1e293b; --muted: #64748b;
      --border: #cbd5e1; --primary: #0f62fe; --primary-hover: #0043ce;
      --pill: #f1f5f9; --ai-bg: #eef6ff; --ai-border: #93c5fd;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 20px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background: var(--bg); color: var(--text); line-height: 1.45;
    }}
    .wrap {{ max-width: 1320px; margin: 0 auto; }}
    .topbar {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; margin-bottom: 16px; }}
    .topbar h1 {{ margin: 0; font-size: 1.45rem; }}
    .breadcrumb {{ font-size: 0.88rem; color: var(--muted); }}
    .card {{
      background: var(--card); border: 1px solid var(--border); border-radius: 12px;
      padding: 18px 20px; margin-bottom: 18px; box-shadow: 0 1px 2px rgba(0,0,0,0.03);
    }}
    .section-label {{
      font-size: 0.82rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
      color: var(--muted); margin-bottom: 8px; display: flex; align-items: center; gap: 10px;
    }}
    .mini-link {{ font-size: 0.78rem; font-weight: 500; text-transform: none; color: var(--primary); cursor: pointer; text-decoration: underline; }}
    .chips {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }}
    .chip {{
      display: inline-flex; align-items: center; gap: 6px; background: var(--pill);
      border: 1px solid var(--border); border-radius: 999px; padding: 5px 12px; font-size: 0.88rem; cursor: pointer;
    }}
    .chip:hover {{ border-color: var(--primary); }}
    .chip-muted {{ opacity: 0.85; }}
    .grid-controls {{ display: grid; grid-template-columns: 2fr 1fr 1fr 1fr 0.8fr; gap: 12px; align-items: end; }}
    @media (max-width: 960px) {{ .grid-controls {{ grid-template-columns: 1fr 1fr; }} }}
    .field label {{ display: block; font-size: 0.82rem; font-weight: 600; margin-bottom: 4px; color: var(--muted); }}
    input[type="text"], input[type="date"], select {{
      width: 100%; padding: 9px 11px; border: 1px solid var(--border); border-radius: 8px; font-size: 0.92rem; background: #fff;
    }}
    .year-bar {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 10px; }}
    .btn-year {{ border: 1px solid var(--border); background: var(--pill); border-radius: 6px; padding: 3px 9px; font-size: 0.8rem; cursor: pointer; }}
    .btn-year:hover {{ border-color: var(--primary); color: var(--primary); }}
    .actions {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; margin-top: 16px; padding-top: 14px; border-top: 1px solid var(--border); }}
    .btn-primary {{ background: var(--primary); color: #fff; border: none; border-radius: 8px; padding: 10px 18px; font-size: 0.95rem; font-weight: 600; cursor: pointer; }}
    .btn-primary:hover {{ background: var(--primary-hover); }}
    .btn-reset {{ color: var(--muted); text-decoration: none; font-size: 0.88rem; margin-left: 12px; }}
    .ai-toggle {{ display: inline-flex; align-items: center; gap: 8px; font-size: 0.9rem; font-weight: 600; cursor: pointer; }}
    .ai-box {{ background: var(--ai-bg); border: 1px solid var(--ai-border); border-radius: 10px; padding: 14px 18px; margin-bottom: 18px; }}
    .ai-error {{ background: #fef2f2; border-color: #fca5a5; }}
    .ai-title {{ font-weight: 700; margin-bottom: 6px; }}
    .results-head {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.9rem; }}
    th, td {{ padding: 10px; border-top: 1px solid var(--border); text-align: left; vertical-align: top; }}
    th {{ background: var(--pill); border-top: none; font-weight: 600; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; white-space: nowrap; font-size: 0.84rem; }}
    .tag-acc {{ background: #e2e8f0; border-radius: 6px; padding: 2px 7px; font-size: 0.8rem; font-weight: 600; white-space: nowrap; }}
    .tag-cat {{ background: var(--pill); border: 1px solid var(--border); border-radius: 999px; padding: 2px 9px; font-size: 0.8rem; white-space: nowrap; }}
    .file-col {{ max-width: 260px; word-break: break-word; }}
    .size {{ color: var(--muted); font-size: 0.78rem; }}
    .muted {{ color: var(--muted); font-size: 0.84rem; }}
    a {{ color: var(--primary); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .empty {{ text-align: center; padding: 28px; color: var(--muted); }}
    .pagination {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-top: 16px; }}
    .pg {{ padding: 6px 11px; border: 1px solid var(--border); border-radius: 7px; background: #fff; font-size: 0.86rem; color: var(--text); }}
    .pg.active {{ background: var(--primary); color: #fff; border-color: var(--primary); font-weight: 600; }}
    .pg.disabled {{ opacity: 0.45; pointer-events: none; }}
    .pg-dots {{ color: var(--muted); padding: 0 4px; }}
  </style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <h1>🗂️ Beleg- &amp; Anhangs-Suche</h1>
    <div class="breadcrumb">Archiv &rsaquo; Filter &amp; KI-Abfrage &rsaquo; <strong>Seite {page} von {total_pages}</strong> ({total_rows} Treffer)</div>
  </div>

  <form method="get" action="/" class="card">
    <div class="section-label">
      1. E-Mail-Konten auswählen
      <span class="mini-link" onclick="toggleGroup('account', true)">Alle</span>
      <span class="mini-link" onclick="toggleGroup('account', false)">Keine</span>
    </div>
    <div class="chips">{''.join(acc_checks) or '<span class="muted">Keine Konten gefunden</span>'}</div>

    <div class="section-label">
      2. Themen &amp; Kategorien
      <span class="mini-link" onclick="toggleGroup('category', true)">Alle</span>
      <span class="mini-link" onclick="toggleGroup('category', false)">Keine</span>
    </div>
    <div class="chips">{''.join(cat_checks)}</div>

    <div class="grid-controls">
      <div class="field">
        <label for="q">3. Stichwort oder Frage (z. B. Versicherung, Müller, Schreiner, Rechnung)</label>
        <input type="text" id="q" name="q" value="{html.escape(q_text)}" placeholder="Stichwort oder Frage eingeben…">
      </div>
      <div class="field">
        <label for="date_from">4. Von Datum</label>
        <input type="date" id="date_from" name="date_from" value="{html.escape(date_from)}">
      </div>
      <div class="field">
        <label for="date_to">Bis Datum</label>
        <input type="date" id="date_to" name="date_to" value="{html.escape(date_to)}">
      </div>
      <div class="field">
        <label for="amount_min">Betrag von (€)</label>
        <input type="text" id="amount_min" name="amount_min" placeholder="z.B. 50,00" value="{html.escape(amount_min)}" style="width:110px;">
      </div>
      <div class="field">
        <label for="amount_max">Betrag bis (€)</label>
        <input type="text" id="amount_max" name="amount_max" placeholder="z.B. 500,00" value="{html.escape(amount_max)}" style="width:110px;">
      </div>
      <div class="field">
        <label for="sort">Sortierung</label>
        <select id="sort" name="sort" style="min-width:240px;">
          {sel_opt("date_desc", sort_by, "Datum (neueste zuerst)")}
          {sel_opt("date_asc", sort_by, "Datum (älteste zuerst)")}
          {sel_opt("cat_asc", sort_by, "Kategorie (A–Z)")}
          {sel_opt("sender_asc", sort_by, "Absender (A–Z)")}
          {sel_opt("file_asc", sort_by, "Dateiname (A–Z)")}
        </select>
      </div>
      <div class="field">
        <label for="per_page">Treffer / Seite</label>
        <select id="per_page" name="per_page">
          {sel_opt("10", str(per_page), "10")}
          {sel_opt("25", str(per_page), "25")}
          {sel_opt("50", str(per_page), "50")}
          {sel_opt("100", str(per_page), "100")}
        </select>
      </div>
    </div>

    <div class="year-bar">
      <label for="tax_year_select" class="muted" style="margin:0;">Steuerjahr:</label>
      <select id="tax_year_select" onchange="onYearSelectChange(this)" style="width:auto;padding:4px 8px;font-size:0.84rem;">
        <option value="">Alle Jahre / frei</option>
        <option value="2026">2026</option>
        <option value="2025">2025</option>
        <option value="2024">2024</option>
        <option value="2023">2023</option>
        <option value="2022">2022</option>
        <option value="2021">2021</option>
        <option value="2020">2020</option>
        <option value="2016">2016</option>
      </select>
      <span class="muted">Schnellwahl:</span>
      <span class="muted">Steuerjahr-Schnellwahl:</span>
      {''.join(year_btns)}
      <button type="button" class="btn-year" onclick="clearDates()">Zeitraum leeren</button>
    </div>

    <div class="actions">
      <div>
        <button type="submit" class="btn-primary">🔍 Suchen &amp; Filtern</button>
        <a href="/" class="btn-reset">Filter zurücksetzen</a>
      </div>
      <label class="ai-toggle">
        <input type="checkbox" name="ai" value="1" {'checked' if ai_mode else ''}>
        🤖 Zusätzlich KI-Antwort über LM Studio erzeugen
      </label>
    </div>
  </form>

  {ai_answer_html}

  <div class="card">
    <div class="results-head">
    <div><strong>{total_rows} Treffer</strong> · Anzeige {offset + 1 if total_rows else 0}–{min(offset + per_page, total_rows)}</div>
      <div class="pagination">{''.join(pg_items)}</div>
    </div>
    <div style="overflow-x:auto;">
      <table>
        <thead>
          <tr>
            <th>Datum</th>
            <th>Konto</th>
            <th>Kategorie</th>
            <th>Anhang (Klick öffnet Datei)</th>
            <th>Absender &amp; Betreff</th>
            <th>Inhaltsangabe / Textauszug</th>
          </tr>
        </thead>
        <tbody>
          {''.join(rows_html)}
        </tbody>
      </table>
    </div>
    <div class="pagination">{''.join(pg_items)}</div>
  </div>
</div>

<script>
function toggleGroup(name, state) {{
  document.querySelectorAll('input[name="' + name + '"]').forEach(el => {{
    el.checked = state;
  }});
}}
function setYear(yr) {{
  const f = document.getElementById('date_from');
  const t = document.getElementById('date_to');
  const sel = document.getElementById('tax_year_select');
  if (sel) sel.value = yr;
  if (!yr) {{
    f.value = '';
    t.value = '';
  }} else {{
    f.value = yr + '-01-01';
    t.value = yr + '-12-31';
  }}
  f.form.submit();
}}
function onYearSelectChange(sel) {{
  setYear(sel.value);
}}
function clearDates() {{
  setYear('');
}}
</script>
</body>
</html>
"""



def resolve_raw_mail_path(raw_path: str):
    if not raw_path:
        return None
    cand = Path(raw_path)
    if not cand.is_file() and raw_path.startswith("/workspace/"):
        cand = Path("/volume1/docker/studio-agent/workspace") / raw_path[len("/workspace/"):]
    resolved = cand.resolve()
    roots = [Path("/workspace").resolve(), Path("/volume1/docker/studio-agent/workspace").resolve()]
    if resolved.is_file() and any(r in resolved.parents for r in roots):
        return resolved
    return None


def run_server(args) -> None:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    db_path = Path(args.db).resolve()
    att_root = Path(args.attachments_dir).resolve()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            path = unquote(parsed.path)

            if path == "/mail":
                mk = (parse_qs(parsed.query).get("msg_key", [""])[0] or "").strip()
                conn = sqlite3.connect(str(db_path))
                conn.row_factory = sqlite3.Row
                try:
                    m_row = conn.execute("SELECT * FROM messages WHERE msg_key = ?", (mk,)).fetchone() if mk else None
                    a_rows = conn.execute("SELECT * FROM attachments WHERE msg_key = ? ORDER BY id ASC", (mk,)).fetchall() if mk else []
                finally:
                    conn.close()
                if not m_row:
                    self.send_error(404, "Nachricht nicht gefunden")
                    return
                raw_p = str(m_row["raw_path"] or "")
                raw_file = resolve_raw_mail_path(raw_p)
                raw_link = ""
                html_part = ""
                text_part = m_row["body_text"] or ""
                if raw_file is not None:
                    raw_href = "/raw?" + urlencode({"msg_key": mk})
                    raw_link = (
                        f'<p><a href="{html.escape(raw_href, quote=True)}" target="_blank" '
                        f'style="display:inline-block;padding:4px 10px;border-radius:999px;background:#e2e8f0;'
                        f'color:#0f172a;text-decoration:none;font-size:0.85rem;font-weight:600;">'
                        f'📄 Originaldatei (.eml)</a> <code style="font-size:0.8rem;">{html.escape(raw_p)}</code></p>'
                    )
                    try:
                        parsed_msg = email.message_from_bytes(raw_file.read_bytes())
                        html_chunks, txt_chunks = [], []
                        if parsed_msg.is_multipart():
                            for part in parsed_msg.walk():
                                ctype = part.get_content_type()
                                disp = (part.get("Content-Disposition") or "").lower()
                                if "attachment" in disp:
                                    continue
                                payload = part.get_payload(decode=True)
                                if payload is None:
                                    continue
                                decoded = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                                if ctype == "text/html":
                                    html_chunks.append(decoded)
                                elif ctype == "text/plain":
                                    txt_chunks.append(decoded)
                        else:
                            payload = parsed_msg.get_payload(decode=True)
                            if payload is not None:
                                decoded = payload.decode(parsed_msg.get_content_charset() or "utf-8", errors="replace")
                                if parsed_msg.get_content_type() == "text/html":
                                    html_chunks.append(decoded)
                                else:
                                    txt_chunks.append(decoded)
                        if html_chunks:
                            html_part = "\n<hr>\n".join(html_chunks)
                        if txt_chunks:
                            text_part = "\n\n".join(txt_chunks)
                    except Exception:
                        pass

                att_lis = [
                    f'<li><a href="{html.escape(build_file_url(ar["stored_path"] or "", ar["year_category_path"] or "", att_root), quote=True)}" target="_blank">{html.escape(ar["filename"] or "Anhang")}</a> — {html.escape(ar["category"] or "unklassifiziert")}</li>'
                    for ar in a_rows
                ]
                att_html = "<ul>" + "".join(att_lis) + "</ul>" if att_lis else "<p>Keine Anhänge verknüpft.</p>"
                subj_esc = html.escape(m_row["subject"] or "(Kein Betreff)")

                if html_part:
                    body_section = (
                        '<div style="margin-bottom:10px;display:flex;gap:8px;">'
                        '<button type="button" id="btn-fmt" onclick="showTab(\'fmt\')" style="padding:5px 12px;border-radius:999px;border:1px solid #0f172a;background:#0f172a;color:#fff;cursor:pointer;">Formatiert (HTML)</button>'
                        '<button type="button" id="btn-txt" onclick="showTab(\'txt\')" style="padding:5px 12px;border-radius:999px;border:1px solid #94a3b8;background:#fff;color:#0f172a;cursor:pointer;">Nur Text</button>'
                        '</div>'
                        f'<div id="view-fmt"><iframe sandbox="allow-same-origin" srcdoc="{html.escape(html_part, quote=True)}" '
                        f'style="width:100%;min-height:540px;border:1px solid #cbd5e1;border-radius:8px;background:#fff;"></iframe></div>'
                        f'<div id="view-txt" style="display:none;"><pre>{html.escape(text_part or "(Kein Textinhalt)")}</pre></div>'
                        '<script>function showTab(t){'
                        'document.getElementById("view-fmt").style.display=t==="fmt"?"block":"none";'
                        'document.getElementById("view-txt").style.display=t==="txt"?"block":"none";'
                        '}</script>'
                    )
                else:
                    body_section = f"<pre>{html.escape(text_part or '(Kein Textinhalt gespeichert)')}</pre>"

                html_out = (
                    "<!DOCTYPE html><html lang=\"de\"><head><meta charset=\"utf-8\">"
                    f"<title>{subj_esc}</title>"
                    "<style>body{font-family:system-ui,sans-serif;max-width:1040px;margin:24px auto;padding:0 16px;background:#f8fafc;color:#0f172a}"
                    ".box{background:#fff;border:1px solid #cbd5e1;border-radius:10px;padding:18px;margin-bottom:16px}"
                    "pre{white-space:pre-wrap;word-wrap:break-word;background:#f1f5f9;padding:14px;border-radius:8px;font-size:0.9rem}</style></head>"
                    "<body><p><a href=\"/\">← Zurück zur Suche</a></p>"
                    f"<div class=\"box\"><h2>{subj_esc}</h2>"
                    f"<p><strong>Von:</strong> {html.escape(m_row['sender'] or '-')}<br>"
                    f"<strong>Datum:</strong> {html.escape(m_row['mail_date'] or '-')}<br>"
                    f"<strong>Konto:</strong> {html.escape(m_row['account'] or '-')}</p>{raw_link}</div>"
                    f"<div class=\"box\"><h3>Anhänge</h3>{att_html}</div>"
                    f"<div class=\"box\"><h3>Nachrichteninhalt</h3>{body_section}</div>"
                    "</body></html>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html_out)))
                self.end_headers()
                self.wfile.write(html_out)
                return

            if path == "/raw":
                mk = (parse_qs(parsed.query).get("msg_key", [""])[0] or "").strip()
                conn = sqlite3.connect(str(db_path))
                try:
                    r = conn.execute("SELECT raw_path FROM messages WHERE msg_key = ?", (mk,)).fetchone() if mk else None
                finally:
                    conn.close()
                cand = resolve_raw_mail_path(r[0]) if (r and r[0]) else None
                if cand is not None:
                    data = cand.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "message/rfc822")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self.send_error(404, "Originaldatei nicht verfügbar")
                return

            if path == "/" or path == "/index.html":
                params = parse_qs(parsed.query)
                body = render_page(db_path, att_root, args.api_base, args.model, params).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            rel_str = ""
            if path.startswith("/files/"):
                rel_str = path[len("/files/") :]
            elif path.startswith("/12m/") or path.startswith("/nach-jahr-und-kategorie/") or path.startswith("/nach-kategorie/"):
                rel_str = path.lstrip("/")

            if rel_str:
                candidate = (att_root / rel_str).resolve()
                if att_root in candidate.parents and candidate.is_file():
                    ctype, _ = mimetypes.guess_type(str(candidate))
                    data = candidate.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", ctype or "application/octet-stream")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return

            self.send_error(404, "Nicht gefunden")

        def log_message(self, fmt, *msg_args):
            pass

    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    print(f"Beleg-Web-App laeuft auf http://{args.bind}:{args.port} (DB: {db_path})", flush=True)
    server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="Lokale Web-Suchmaske fuer E-Mail-Anhaenge & KI-Abfragen")
    parser.add_argument("--db", default="/volume1/docker/studio-agent/workspace/.mail-index/mail_index.sqlite")
    parser.add_argument("--attachments-dir", default="/volume1/docker/studio-agent/workspace/mail-attachments")
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--api-base", default="http://192.168.178.126:1234/v1")
    parser.add_argument("--model", default="google/gemma-4-e4b")
    args = parser.parse_args()
    run_server(args)


if __name__ == "__main__":
    main()


# --- Schritt 4: Ampel, kompakte Konto-Labels & Sent-Filter ---
ACCOUNT_SHORT_LABELS = {
    "gmail": "London",
    "gmail-sent": "London",
    "londondenver@gmail.com": "London",
    "gmail2": "Arnulf",
    "gmail2-sent": "Arnulf",
    "arnulftian@gmail.com": "Arnulf",
    "gmail3": "Riddon",
    "gmail3-sent": "Riddon",
    "riddonwoods@gmail.com": "Riddon",
    "gmail4": "Bureau",
    "gmail4-sent": "Bureau",
    "bureautian@gmail.com": "Bureau",
    "gmail5": "Panorama",
    "gmail5-sent": "Panorama",
    "panoramaseafront@gmail.com": "Panorama",
    "gmail10": "Samsung",
    "gmail10-sent": "Samsung",
    "samsung160228@gmail.com": "Samsung",
    "mail-inbox": "London",
    "mail-inbox-2": "Arnulf",
    "mail-inbox-3": "Riddon",
    "mail-inbox-4": "Bureau",
    "mail-inbox-5": "Panorama",
    "mail-inbox-10": "Samsung",
}

def short_account_label(acc: str) -> str:
    key = (acc or "").strip().lower()
    if key in ACCOUNT_SHORT_LABELS:
        return ACCOUNT_SHORT_LABELS[key]
    base = key.split("@", 1)[0].replace("-sent", "")
    return (base[:8].capitalize() if base else "Konto")

def is_sent_account(acc: str) -> bool:
    return "sent" in (acc or "").strip().lower()

def get_web_ampel(db_file: str) -> tuple[str, str, str]:
    import shutil, sqlite3, urllib.request
    reds, yellows = [], []
    p = Path(db_file)
    if not p.exists():
        reds.append("DB fehlt")
    else:
        wal_mb = Path(f"{p}-wal").stat().st_size / (1024 * 1024) if Path(f"{p}-wal").exists() else 0.0
        if wal_mb > 100.0:
            yellows.append(f"WAL {wal_mb:.0f} MB")
        try:
            conn = sqlite3.connect(str(p), timeout=5.0)
            conn.execute("PRAGMA busy_timeout = 5000;")
            conn.execute("SELECT 1 FROM attachments LIMIT 1").fetchone()
            conn.close()
        except Exception as exc:
            reds.append(f"DB: {exc}")
    try:
        with urllib.request.urlopen("http://192.168.178.126:1234/v1/models", timeout=1.5) as r:
            if r.status != 200:
                reds.append("LM Studio HTTP")
    except Exception:
        reds.append("LM Studio offline")
    try:
        free_gb = shutil.disk_usage(str(p.parent if p.parent.exists() else Path("/"))).free / (1024 ** 3)
        if free_gb < 10.0:
            reds.append(f"Speicher {free_gb:.1f} GB")
    except Exception:
        pass
    if reds:
        return "ROT", "#dc2626", "; ".join(reds)
    if yellows:
        return "GELB", "#d97706", "; ".join(yellows)
    return "GRUEN", "#16a34a", "Alle Dienste & DB stabil"

def render_ampel_and_filter_bar(db_file: str, selected_shorts: list[str], include_sent: bool) -> str:
    import html as _html
    ampel, color, detail = get_web_ampel(db_file)
    all_shorts = ["London", "Samsung", "Arnulf", "Riddon", "Bureau", "Panorama"]
    active = set(selected_shorts) if selected_shorts else set(all_shorts)
    cbs = "".join(
        f'<label style="margin-right:10px;cursor:pointer;">'
        f'<input type="checkbox" name="acc_short" value="{_html.escape(s)}" {"checked" if s in active else ""}> '
        f'{_html.escape(s)}</label>'
        for s in all_shorts
    )
    sent_cb = (
        f'<label style="margin-left:8px;font-weight:600;cursor:pointer;">'
        f'<input type="checkbox" name="include_sent" value="1" {"checked" if include_sent else ""}> '
        f'Gesendete (Sent) einbeziehen</label>'
    )
    return (
        f'<div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;'
        f'gap:10px;padding:10px 14px;margin-bottom:12px;border:1px solid #cbd5e1;border-radius:8px;background:#f8fafc;">'
        f'<div style="display:flex;align-items:center;gap:8px;">'
        f'<span style="background:{color};color:#fff;padding:3px 9px;border-radius:6px;font-weight:700;font-size:12px;">'
        f'AMPEL: {_html.escape(ampel)}</span>'
        f'<span style="font-size:12px;color:#334155;">{_html.escape(detail)}</span>'
        f'</div>'
        f'<form method="get" style="display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin:0;font-size:13px;">'
        f'{cbs}{sent_cb}'
        f'<button type="submit" style="margin-left:8px;padding:4px 10px;border-radius:6px;border:1px solid #94a3b8;background:#fff;cursor:pointer;">Filter anwenden</button>'
        f'</form></div>'
    )
# --- Ende Schritt 4 ---


# --- Pro-Konto Sent-Filter & Richtungs-Badge ---
ALL_SHORT_ACCOUNTS = ["London", "Samsung", "Arnulf", "Riddon", "Bureau", "Panorama"]

def account_direction_badge(acc: str) -> str:
    import html as _html
    raw = _html.escape(acc or "")
    if is_sent_account(acc):
        return f'<span title="{raw}" style="display:inline-block;padding:1px 6px;border-radius:4px;font-size:11px;font-weight:600;background:#e0f2fe;color:#0369a1;">&#8599; Sent</span>'
    return f'<span title="{raw}" style="display:inline-block;padding:1px 6px;border-radius:4px;font-size:11px;font-weight:600;background:#f1f5f9;color:#475569;">&#8601; In</span>'

def build_account_sent_where(selected_shorts: list[str], sent_shorts: list[str]) -> tuple[str, list]:
    active = set(selected_shorts) if selected_shorts else set(ALL_SHORT_ACCOUNTS)
    sent_active = set(sent_shorts)
    clauses = []
    params = []
    for raw_acc, short_lbl in ACCOUNT_SHORT_LABELS.items():
        if short_lbl not in active:
            continue
        is_s = is_sent_account(raw_acc)
        if is_s and short_lbl not in sent_active:
            continue
        clauses.append("LOWER(COALESCE(account, '')) = ?")
        params.append(raw_acc.lower())
    if not clauses:
        return "1=0", []
    return "(" + " OR ".join(clauses) + ")", params

def render_per_account_sent_bar(db_file: str, selected_shorts: list[str], sent_shorts: list[str]) -> str:
    import html as _html
    ampel, color, detail = get_web_ampel(db_file)
    active = set(selected_shorts) if selected_shorts else set(ALL_SHORT_ACCOUNTS)
    sent_active = set(sent_shorts)

    groups = []
    for s in ALL_SHORT_ACCOUNTS:
        es = _html.escape(s)
        acc_chk = "checked" if s in active else ""
        sent_chk = "checked" if s in sent_active else ""
        groups.append(
            f'<span style="display:inline-flex;align-items:center;gap:6px;padding:3px 8px;border:1px solid #cbd5e1;border-radius:6px;background:#fff;">'
            f'<label style="cursor:pointer;font-weight:600;"><input type="checkbox" name="acc_short" value="{es}" {acc_chk}> {es}</label>'
            f'<label style="cursor:pointer;font-size:12px;color:#0369a1;" title="Gesendete Mails fuer {es} anzeigen">'
            f'<input type="checkbox" name="sent_acc" value="{es}" {sent_chk}> Sent</label>'
            f'</span>'
        )

    return (
        f'<div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;'
        f'gap:10px;padding:10px 14px;margin-bottom:12px;border:1px solid #cbd5e1;border-radius:8px;background:#f8fafc;">'
        f'<div style="display:flex;align-items:center;gap:8px;">'
        f'<span style="background:{color};color:#fff;padding:3px 9px;border-radius:6px;font-weight:700;font-size:12px;">'
        f'AMPEL: {_html.escape(ampel)}</span>'
        f'<span style="font-size:12px;color:#334155;">{_html.escape(detail)}</span>'
        f'</div>'
        f'<form method="get" style="display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:0;font-size:13px;">'
        f'{"".join(groups)}'
        f'<button type="submit" style="padding:4px 10px;border-radius:6px;border:1px solid #64748b;background:#0f172a;color:#fff;cursor:pointer;">Anwenden</button>'
        f'</form></div>'
    )
# --- Ende Pro-Konto Sent-Filter ---
