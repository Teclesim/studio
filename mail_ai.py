#!/usr/bin/env python3
import argparse
import html
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import urllib.request

ALLOWED_CATEGORIES = {"versicherung", "vermietung", "finanzen", "einkauf", "sonstiges"}

CATEGORY_ICONS = {
    "versicherung": "🛡️",
    "vermietung": "🏠",
    "finanzen": "💰",
    "einkauf": "🛒",
    "sonstiges": "📎",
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


def normalize_category(raw_cat: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_-]+", "", (raw_cat or "").lower().strip())
    mapping = {
        "versicherungen": "versicherung",
        "insurance": "versicherung",
        "miete": "vermietung",
        "immobilien": "vermietung",
        "rechnung": "finanzen",
        "rechnungen": "finanzen",
        "steuern": "finanzen",
        "steuer": "finanzen",
        "bestellung": "einkauf",
        "shopping": "einkauf",
    }
    cat = mapping.get(cleaned, cleaned)
    return cat if cat in ALLOWED_CATEGORIES else "sonstiges"


def extract_year(mail_date: str) -> str:
    m = re.match(r"^(\d{4})", (mail_date or "").strip())
    return m.group(1) if m else "unbekannt"


def ensure_columns(conn: sqlite3.Connection) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(attachments)").fetchall()}
    if "category_path" not in cols:
        conn.execute("ALTER TABLE attachments ADD COLUMN category_path TEXT")
    if "tax_year" not in cols:
        conn.execute("ALTER TABLE attachments ADD COLUMN tax_year TEXT")
    if "year_category_path" not in cols:
        conn.execute("ALTER TABLE attachments ADD COLUMN year_category_path TEXT")
    conn.commit()


def place_file(stored_path_str: str, dest_dir: Path, mode: str) -> str:
    src = Path(stored_path_str)
    if not src.exists():
        return ""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if dest.exists():
        return str(dest)

    if mode == "link":
        try:
            os.link(src, dest)
            return str(dest)
        except OSError:
            shutil.copy2(src, dest)
            return str(dest)
    elif mode == "symlink":
        os.symlink(src, dest)
        return str(dest)
    else:
        shutil.copy2(src, dest)
        return str(dest)


def call_lm_studio(api_base: str, model: str, system_prompt: str, user_prompt: str) -> str:
    url = api_base.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer lm-studio",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"].strip()


def parse_json_block(text: str) -> dict:
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except Exception:
            pass
    return {"category": "sonstiges", "summary": text[:300]}


def cmd_classify(conn: sqlite3.Connection, args) -> None:
    ensure_columns(conn)
    cat_root = Path(args.category_root)
    yc_root = Path(args.year_category_root)

    rows = conn.execute(
        """
        SELECT a.id, a.mail_date, m.sender, m.subject, a.filename, a.stored_path,
               a.extracted_text, m.body_text
        FROM attachments a
        JOIN messages m ON m.msg_key = a.msg_key
        WHERE a.category IS NULL OR a.category = ''
           OR a.category_path IS NULL OR a.category_path = ''
           OR a.year_category_path IS NULL OR a.year_category_path = ''
        ORDER BY a.mail_date DESC
        LIMIT ?
        """,
        (args.limit,),
    ).fetchall()

    if not rows:
        print("Keine unklassifizierten oder unsortierten Anhaenge gefunden.")
        return

    sys_prompt = (
        "Du klassifizierst E-Mail-Anhaenge auf Deutsch (auch fuer Steuer- und Belegablage). "
        "Antworte ausschliesslich als JSON-Objekt mit genau zwei Feldern: "
        '{"category": "versicherung|vermietung|finanzen|einkauf|sonstiges", "summary": "Kurze Zusammenfassung in 1 Satz"}.'
    )

    for att_id, mail_date, sender, subject, filename, stored_path, att_text, body_text in rows:
        snippet = (att_text or body_text or "")[:2500]
        user_prompt = (
            f"Datum: {mail_date}\n"
            f"Absender: {sender}\n"
            f"Betreff: {subject}\n"
            f"Dateiname: {filename}\n"
            f"Textauszug:\n{snippet}"
        )
        raw = call_lm_studio(args.api_base, args.model, sys_prompt, user_prompt)
        parsed = parse_json_block(raw)
        cat = normalize_category(str(parsed.get("category", "sonstiges")))
        summary = str(parsed.get("summary", "")).strip()
        tax_year = extract_year(mail_date)

        cat_path = place_file(stored_path, cat_root / cat, args.link_mode)
        yc_path = place_file(stored_path, yc_root / tax_year / cat, args.link_mode)

        conn.execute(
            """
            UPDATE attachments
            SET category = ?, summary = ?, category_path = ?, tax_year = ?, year_category_path = ?
            WHERE id = ?
            """,
            (cat, summary, cat_path, tax_year, yc_path, att_id),
        )
        conn.commit()
        icon = CATEGORY_ICONS.get(cat, "📎")
        print(f"{icon} [{tax_year}/{cat}] {Path(stored_path).name} -> {yc_path or '(Quelle fehlt)'}")


def cmd_ask(conn: sqlite3.Connection, args) -> None:
    ensure_columns(conn)
    where = []
    params = []
    if args.year:
        where.append("COALESCE(a.tax_year, substr(a.mail_date, 1, 4)) = ?")
        params.append(str(args.year).strip())
    if args.category:
        where.append("LOWER(a.category) = ?")
        params.append(normalize_category(args.category))
    if args.search:
        where.append("(m.subject LIKE ? OR m.sender LIKE ? OR a.filename LIKE ? OR a.extracted_text LIKE ? OR m.body_text LIKE ?)")
        like = f"%{args.search}%"
        params.extend([like, like, like, like, like])

    clause = ("WHERE " + " AND ".join(where)) if where else ""
    rows = conn.execute(
        f"""
        SELECT a.mail_date, COALESCE(a.tax_year, substr(a.mail_date, 1, 4)) AS yr,
               m.sender, m.subject, a.filename, a.category, a.year_category_path,
               a.summary, a.extracted_text, m.body_text
        FROM attachments a
        JOIN messages m ON m.msg_key = a.msg_key
        {clause}
        ORDER BY a.mail_date DESC
        LIMIT ?
        """,
        (*params, args.limit),
    ).fetchall()

    if not rows:
        print("Keine passenden Eintraege in der Datenbank gefunden.")
        return

    context_blocks = []
    for idx, (mail_date, yr, sender, subject, filename, cat, yc_path, summary, att_text, body_text) in enumerate(rows, 1):
        excerpt = (att_text or body_text or "")[:1200]
        context_blocks.append(
            f"[{idx}] Datum: {mail_date[:10]} | Jahr: {yr} | Kategorie: {cat or 'unbekannt'} | "
            f"Absender: {sender} | Betreff: {subject} | Anhang: {filename} | Ablage: {yc_path or '-'}\n"
            f"Kurzinfo: {summary or '-'}\nInhalt: {excerpt}"
        )

    sys_prompt = (
        "Du beantwortest Fragen zu E-Mails, Rechnungen und Anhaengen praezise auf Deutsch anhand der gelieferten Treffer. "
        "Formatiere deine Antwort als uebersichtliches Markdown mit passenden Icons "
        "(🛡️ Versicherung, 🏠 Vermietung, 💰 Finanzen/Steuern, 🛒 Einkauf, 📎 Sonstiges) "
        "und klickbaren Markdown-Links zu den Dateien."
    )
    user_prompt = f"Frage: {args.question}\n\nRelevante E-Mails/Anhaenge:\n" + "\n---\n".join(context_blocks)
    answer = call_lm_studio(args.api_base, args.model, sys_prompt, user_prompt)
    print(answer)


def md_link_to_html(md_link: str) -> str:
    m = re.match(r"^\[([^\]]+)\]\(([^)]+)\)$", md_link.strip())
    if not m:
        return html.escape(md_link)
    label, href = m.group(1), m.group(2)
    return f'<a href="{html.escape(href, quote=True)}">{html.escape(label)}</a>'


def export_html_report(out_md: Path, rows: list[tuple], link_style: str, link_base: str = "") -> Path:
    html_path = out_md.with_suffix(".html")
    grouped: dict[tuple[str, str], list[tuple]] = {}
    for row in rows:
        yr = row[1] or "unbekannt"
        cat = normalize_category(row[6] or "sonstiges")
        grouped.setdefault((yr, cat), []).append(row)

    sections_html: list[str] = []
    for (yr, cat), items in grouped.items():
        cat_icon = CATEGORY_ICONS.get(cat, "📎")
        trs: list[str] = []
        for mail_date, _, sender, subject, filename, stored_path, _, yc_path, summary, _ in items:
            ext = Path(filename).suffix.lower()
            f_icon = FILE_ICONS.get(ext, "📄")
            link_md = format_file_link(stored_path, yc_path, out_md, link_style, link_base)
            link_html = md_link_to_html(link_md)
            clean_sender = html.escape((sender or "-").strip())
            clean_subj = html.escape((subject or "-").strip())
            clean_sum = html.escape((summary or "Noch nicht klassifiziert").strip())
            trs.append(
                f"<tr>"
                f"<td class=\"date\">{html.escape(mail_date[:10])}</td>"
                f"<td class=\"file\">{f_icon} {link_html}</td>"
                f"<td><strong>{clean_sender}</strong><br><span class=\"subj\">{clean_subj}</span></td>"
                f"<td>{clean_sum}</td>"
                f"</tr>"
            )
        sections_html.append(
            f"<section class=\"group\">"
            f"<h2>📅 Steuerjahr {html.escape(yr)} — {cat_icon} {html.escape(cat.capitalize())} "
            f"<span class=\"badge\">{len(items)}</span></h2>"
            f"<table>"
            f"<thead><tr><th>Datum</th><th>Datei</th><th>Absender &amp; Betreff</th><th>KI-Inhaltsangabe</th></tr></thead>"
            f"<tbody>{''.join(trs)}</tbody>"
            f"</table>"
            f"</section>"
        )

    doc = f"""<!DOCTYPE html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Beleg- &amp; Anhangs-Uebersicht</title>
  <style>
    :root {{
      --bg: #f6f8fa;
      --card: #ffffff;
      --text: #1f2328;
      --muted: #57606a;
      --border: #d0d7de;
      --accent: #0969da;
      --pill: #eef2f6;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 24px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.45;
    }}
    .container {{ max-width: 1160px; margin: 0 auto; }}
    .header {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 20px 24px;
      margin-bottom: 20px;
    }}
    .header h1 {{ margin: 0 0 12px 0; font-size: 1.5rem; }}
    .legend {{ display: flex; flex-wrap: wrap; gap: 10px; font-size: 0.9rem; }}
    .legend-item {{ background: var(--pill); border-radius: 999px; padding: 5px 12px; }}
    .group {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 18px 20px;
      margin-bottom: 18px;
    }}
    .group h2 {{
      margin: 0 0 12px 0;
      font-size: 1.15rem;
      display: flex;
      align-items: center;
      gap: 8px;
    }}
    .badge {{
      background: var(--pill);
      color: var(--muted);
      font-size: 0.8rem;
      font-weight: 600;
      padding: 2px 8px;
      border-radius: 999px;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{
      padding: 10px 12px;
      border-top: 1px solid var(--border);
      text-align: left;
      vertical-align: top;
    }}
    th {{ background: var(--pill); border-top: none; font-weight: 600; }}
    td.date {{ white-space: nowrap; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.85rem; }}
    td.file {{ word-break: break-word; max-width: 260px; }}
    .subj {{ color: var(--muted); font-size: 0.86rem; }}
    a {{ color: var(--accent); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    @media print {{
      body {{ background: #fff; padding: 0; }}
      .group, .header {{ border: none; box-shadow: none; padding: 10px 0; }}
    }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>🗂️ Beleg- &amp; Anhangs-Uebersicht</h1>
      <div class="legend">
        <span class="legend-item">🛡️ <strong>Versicherung</strong></span>
        <span class="legend-item">🏠 <strong>Vermietung</strong></span>
        <span class="legend-item">💰 <strong>Finanzen &amp; Steuern</strong></span>
        <span class="legend-item">🛒 <strong>Einkauf</strong></span>
        <span class="legend-item">📎 <strong>Sonstiges</strong></span>
      </div>
    </div>
    {''.join(sections_html)}
  </div>
</body>
</html>
"""
    html_path.write_text(doc, encoding="utf-8")
    try:
        os.chmod(html_path, 0o664)
    except OSError:
        pass
    print(f"HTML-Report erstellt: {html_path}")
    return html_path


def format_file_link(
    stored_path: str,
    yc_path: str,
    out_md: Path,
    link_style: str,
    link_base: str = "",
) -> str:
    chosen = yc_path or stored_path
    if not chosen:
        return "-"
    p = Path(chosen)
    if link_style == "url" and link_base:
        base = link_base.rstrip("/")
        parts = p.parts
        if "mail-attachments" in parts:
            idx = parts.index("mail-attachments")
            sub = "/".join(parts[idx + 1 :])
            return f"[{p.name}]({base}/{sub})"
        return f"[{p.name}]({base}/{p.name})"
    if link_style == "relative":
        try:
            rel = os.path.relpath(p, out_md.parent)
            return f"[{p.name}]({rel.replace(os.sep, '/')})"
        except Exception:
            pass
    return f"[{p.name}](file://{p.as_posix()})"


def cmd_report(conn: sqlite3.Connection, args) -> None:
    ensure_columns(conn)
    out_md = Path(args.out)
    out_md.parent.mkdir(parents=True, exist_ok=True)

    where = []
    params = []
    if args.year:
        where.append("COALESCE(a.tax_year, substr(a.mail_date, 1, 4)) = ?")
        params.append(str(args.year).strip())
    if args.category:
        where.append("LOWER(a.category) = ?")
        params.append(normalize_category(args.category))
    if args.only_classified:
        where.append("a.category IS NOT NULL AND a.category != ''")

    clause = ("WHERE " + " AND ".join(where)) if where else ""
    rows = conn.execute(
        f"""
        SELECT a.mail_date, COALESCE(a.tax_year, substr(a.mail_date, 1, 4)) AS yr,
               m.sender, m.subject, a.filename, a.stored_path, a.category,
               a.year_category_path, a.summary, a.size_bytes
        FROM attachments a
        JOIN messages m ON m.msg_key = a.msg_key
        {clause}
        ORDER BY yr DESC, a.category ASC, a.mail_date DESC
        LIMIT ?
        """,
        (*params, args.limit),
    ).fetchall()

    if not rows:
        print("Keine Eintraege fuer den Report gefunden.")
        return

    lines = [
        "# 🗂️ Beleg- & Anhangs-Uebersicht",
        "",
        "| Legende | Kategorie |",
        "| :--- | :--- |",
        "| 🛡️ | **Versicherung** (Policen, Beitraege, Schadensfaelle) |",
        "| 🏠 | **Vermietung** (Ferienwohnung, Abrechnungen, Mietkorrespondenz) |",
        "| 💰 | **Finanzen & Steuern** (Rechnungen, Kontoauszuege, Belege) |",
        "| 🛒 | **Einkauf** (Bestellungen, AGB, Widerruf, Marktplatz) |",
        "| 📎 | **Sonstiges** (Bilder, Kalender, allgemeine Anhaenge) |",
        "",
        "---",
        "",
    ]

    grouped: dict[tuple[str, str], list[tuple]] = {}
    for row in rows:
        yr = row[1] or "unbekannt"
        cat = normalize_category(row[6] or "sonstiges")
        grouped.setdefault((yr, cat), []).append(row)

    for (yr, cat), items in grouped.items():
        cat_icon = CATEGORY_ICONS.get(cat, "📎")
        lines.append(f"## 📅 Steuerjahr {yr} — {cat_icon} {cat.capitalize()} ({len(items)})")
        lines.append("")
        lines.append("| Datum | Datei | Absender & Betreff | KI-Inhaltsangabe |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for mail_date, _, sender, subject, filename, stored_path, _, yc_path, summary, size_bytes in items:
            ext = Path(filename).suffix.lower()
            f_icon = FILE_ICONS.get(ext, "📄")
            link_md = format_file_link(stored_path, yc_path, out_md, args.link_style, getattr(args, 'link_base', ''))
            clean_sender = (sender or "-").replace("|", "/").replace("\n", " ").strip()
            clean_subj = (subject or "-").replace("|", "/").replace("\n", " ").strip()
            clean_sum = (summary or "_Noch nicht klassifiziert_").replace("|", "/").replace("\n", " ").strip()
            lines.append(
                f"| `{mail_date[:10]}` | {f_icon} {link_md} | **{clean_sender}**<br>{clean_subj} | {clean_sum} |"
            )
        lines.append("")

    out_md.write_text("\n".join(lines), encoding="utf-8")
    try:
        os.chmod(out_md, 0o664)
    except OSError:
        pass
    print(f"Markdown-Report erstellt: {out_md} ({len(rows)} Eintraege)")
    html_out = export_html_report(out_md, rows, args.link_style, getattr(args, 'link_base', ''))
    if getattr(args, "pdf", False):
        if shutil.which("weasyprint"):
            subprocess.run(["weasyprint", str(html_out), str(out_md.with_suffix(".pdf"))], check=False)
            if out_md.with_suffix(".pdf").exists():
                print(f"PDF erstellt (weasyprint): {out_md.with_suffix('.pdf')}")
        else:
            export_pdf_if_requested(out_md, True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Stufe 2: LM Studio Klassifizierung, Ablage & Markdown-Report")
    parser.add_argument("--db", default="/workspace/.mail-index/mail_index.sqlite")
    parser.add_argument("--category-root", default="/workspace/mail-attachments/nach-kategorie")
    parser.add_argument("--year-category-root", default="/workspace/mail-attachments/nach-jahr-und-kategorie")
    parser.add_argument("--link-mode", choices=["link", "copy", "symlink"], default="link")
    parser.add_argument("--api-base", default="http://192.168.178.126:1234/v1")
    parser.add_argument("--model", default="google/gemma-4-e4b")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cls = sub.add_parser("classify", help="Unklassifizierte Anhaenge per LM Studio einordnen")
    p_cls.add_argument("--limit", type=int, default=10)

    p_ask = sub.add_parser("ask", help="Frage an die indexierten Mails/Anhaenge stellen")
    p_ask.add_argument("question", help="Deine Frage in Klartext")
    p_ask.add_argument("--year", default="")
    p_ask.add_argument("--category", default="")
    p_ask.add_argument("--search", default="")
    p_ask.add_argument("--limit", type=int, default=15)

    p_rep = sub.add_parser("report", help="Uebersichtlichen Markdown-Report mit Icons & Dateilinks erzeugen")
    p_rep.add_argument("--out", default="/workspace/mail-tools/beleg-report.md")
    p_rep.add_argument("--year", default="")
    p_rep.add_argument("--category", default="")
    p_rep.add_argument("--only-classified", action="store_true")
    p_rep.add_argument("--link-style", choices=["relative", "file", "url"], default="relative")
    p_rep.add_argument("--link-base", default="", help="Basis-URL oder Pfad fuer --link-style url")
    p_rep.add_argument("--pdf", action="store_true", help="Zusaetzlich PDF neben der Markdown-Datei erzeugen")
    p_rep.add_argument("--limit", type=int, default=100)

    args = parser.parse_args()
    conn = sqlite3.connect(args.db)
    try:
        if args.cmd == "classify":
            cmd_classify(conn, args)
        elif args.cmd == "ask":
            cmd_ask(conn, args)
        elif args.cmd == "report":
            cmd_report(conn, args)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
