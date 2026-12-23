#!/bin/bash
set -u

DB_PATH="/workspace/.mail-index/mail_index.sqlite"
ATTACHMENTS_DIR="/workspace/mail-attachments"
TEST_PORT=8081
SCRIPT_FILE="/workspace/mail-tools/mail_web.py"
SERVER_PID=""

cleanup() {
    if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
        echo -e "\n[CLEANUP] Stopping test server (PID: $SERVER_PID)..."
        kill "$SERVER_PID" 2>/dev/null || true
        wait "$SERVER_PID" 2>/dev/null || true
    fi
    echo "[CLEANUP] Done."
}
trap cleanup EXIT SIGINT SIGTERM

echo "======================================================="
echo "Starting mail_web.py Self-Test Suite (Port $TEST_PORT)"
echo "======================================================="

echo -e "\n[STEP 1/4] Compiling $SCRIPT_FILE..."
if python3 -m py_compile "$SCRIPT_FILE" >/dev/null 2>&1; then
    echo "OK: Compilation successful."
else
    echo "ERROR: Failed to compile $SCRIPT_FILE."
    exit 1
fi

echo -e "\n[STEP 2/4] Starting test server on http://127.0.0.1:$TEST_PORT..."
python3 -B "$SCRIPT_FILE" --db "$DB_PATH" --attachments-dir "$ATTACHMENTS_DIR" --port "$TEST_PORT" >/tmp/mail_web_selftest.log 2>&1 &
SERVER_PID=$!
sleep 3

if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    echo "ERROR: Test server failed to start. Log:"
    tail -n 20 /tmp/mail_web_selftest.log
    exit 1
fi
echo "OK: Test server running (PID: $SERVER_PID)."

check_endpoint() {
    local path="$1"
    local expected="$2"
    local code body
    body=$(curl -sS -m 15 -w "\n%{http_code}" "http://127.0.0.1:${TEST_PORT}${path}")
    code=$(printf '%s' "$body" | tail -n1)
    echo -n "  -> $path : "
    if [ "$code" -eq "$expected" ] && ! printf '%s' "$body" | grep -q "UnboundLocalError"; then
        echo "OK (HTTP $code)"
    else
        echo "FAIL (expected $expected, got $code)"
    fi
}

echo -e "\n[STEP 3/4] Running HTTP checks..."
check_endpoint "/" 200
check_endpoint "/?account=london" 200
check_endpoint "/?date_from=2024-01-01&date_to=2024-12-31" 200
check_endpoint "/?tax_year=2023" 200

echo -e "\n[STEP 4/4] Done."
