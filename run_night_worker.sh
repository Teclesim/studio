#!/usr/bin/env bash
set -u

BASE_DIR="/volume1/docker/studio-agent/workspace"
TOOLS_DIR="/volume1/docker/studio-agent/workspace/mail-tools"
DB="/volume1/docker/studio-agent/workspace/.mail-index/mail_index.sqlite"
OUT_DIR="/volume1/docker/studio-agent/workspace/mail-attachments/12m"
LOG="/volume1/docker/studio-agent/workspace/.night-worker.log"
ENV_FILE="/volume1/docker/studio-agent/workspace/.mail-reply.env"
SENT_ACCOUNTS_JSON="/volume1/docker/studio-agent/workspace/.mail-sync/sent-accounts.json"

API_BASE="${API_BASE:-http://192.168.178.126:1234/v1}"
MODEL="${MODEL:-google/gemma-4-e4b}"
CLASSIFY_LIMIT="${CLASSIFY_LIMIT:-10}"
DAYS_WINDOWS=(365 730 1460)
MAILDIRS=(
  "/volume1/docker/studio-agent/workspace/mail-inbox-10"
  "/volume1/docker/studio-agent/workspace/mail-inbox"
  "/volume1/docker/studio-agent/workspace/mail-inbox-2"
  "/volume1/docker/studio-agent/workspace/mail-inbox-3"
  "/volume1/docker/studio-agent/workspace/mail-inbox-4"
  "/volume1/docker/studio-agent/workspace/mail-inbox-5"
)

mkdir -p "$(dirname "$DB")" "$OUT_DIR" "$(dirname "$LOG")"

echo "=== START NIGHT WORKER $(date '+%F %T') ===" >> "$LOG"

count_open_attachments() {
  python3 - "$DB" << 'PY' 2>/dev/null || echo 0
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
cnt = conn.execute(
    "SELECT COUNT(*) FROM attachments WHERE category IS NULL OR TRIM(category) = '' OR category = 'None'"
).fetchone()[0]
conn.close()
print(cnt)
PY
}

classify_loop() {
  while true; do
    local left
    left="$(count_open_attachments)"
    echo "[$(date '+%F %T')] Offene Anhaenge: $left" >> "$LOG"
    if [ "$left" -le 0 ]; then
      break
    fi
    python3 "$TOOLS_DIR/mail_ai.py" \
      --db "$DB" \
      --api-base "$API_BASE" \
      --model "$MODEL" \
      classify --limit "$CLASSIFY_LIMIT" >> "$LOG" 2>&1 || sleep 10
  done
}

run_sent_ingest() {
  local days_win="$1"
  echo "[$(date '+%F %T')] Ingest Sent (days=$days_win)" >> "$LOG"
  if [ -s "$SENT_ACCOUNTS_JSON" ]; then
    python3 "$TOOLS_DIR/mail_ingest_sent.py" \
      --db "$DB" \
      --out-dir "$OUT_DIR" \
      --env-file "$ENV_FILE" \
      --days "$days_win" \
      --accounts-json "$(cat "$SENT_ACCOUNTS_JSON")" >> "$LOG" 2>&1 || true
  elif [ -f "$ENV_FILE" ]; then
    python3 "$TOOLS_DIR/mail_ingest_sent.py" \
      --db "$DB" \
      --out-dir "$OUT_DIR" \
      --env-file "$ENV_FILE" \
      --days "$days_win" >> "$LOG" 2>&1 || true
  else
    echo "[$(date '+%F %T')] Sent-Ingest uebersprungen (keine sent-accounts.json und keine .mail-reply.env)" >> "$LOG"
  fi
}

for days_win in "${DAYS_WINDOWS[@]}"; do
  for mdir in "${MAILDIRS[@]}"; do
    [ -d "$mdir" ] || continue
    acc="$(basename "$mdir")"
    echo "[$(date '+%F %T')] Ingest $mdir (account=$acc, days=$days_win)" >> "$LOG"
    python3 "$TOOLS_DIR/mail_ingest.py" \
      --maildir "$mdir" \
      --account "$acc" \
      --out-dir "$OUT_DIR" \
      --days "$days_win" \
      --db "$DB" >> "$LOG" 2>&1 || true
    classify_loop
  done

  run_sent_ingest "$days_win"
  classify_loop
done

echo "=== DONE NIGHT WORKER $(date '+%F %T') ===" >> "$LOG"
