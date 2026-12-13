#!/usr/bin/env bash
# Exercise web/functions/api/lanes/validate.js and receipts.js through a real local
# Cloudflare Pages runtime (wrangler + workerd). Local only: no Cloudflare
# account, no network, no KV binding by default. Set SMOKE_KV=1 to restart
# wrangler with a local `--kv MYCELIUM_LANE_EDGE_KV` namespace and walk the receipt
# store. Set SMOKE_DENYLIST=1 to also walk the 3-failure denylist path, which
# needs two 60s cooldown waits.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT="${PORT:-8788}"
BASE="http://127.0.0.1:${PORT}"
ROUTE="$BASE/api/lanes/validate"
RECEIPT_ROUTE="$BASE/api/lanes/receipts"
SUBMISSION="${SUBMISSION:-labs/data/lane_submission_example.json}"
RECEIPT="${RECEIPT:-labs/data/browser_receipt_example.json}"
LOG="${TMPDIR:-/tmp}/mycelium-edge-preview-${PORT}.log"
BIG="$(mktemp)"
TOOBIG="$(mktemp)"
BODY_FILE="$(mktemp)"
PERSIST=""
WR_PID=""

cleanup() {
  if [ -n "$WR_PID" ] && kill -0 "$WR_PID" 2>/dev/null; then
    kill "$WR_PID" 2>/dev/null
    wait "$WR_PID" 2>/dev/null
  fi
  rm -f "$BIG" "$TOOBIG" "$BODY_FILE"
  [ -n "$PERSIST" ] && rm -rf "$PERSIST"
}
trap cleanup EXIT

failures=0
check() { # name expected actual [body-pattern]
  local name="$1" expected="$2" actual="$3" pattern="${4:-}"
  if [ "$actual" = "$expected" ] && { [ -z "$pattern" ] || grep -q "$pattern" "$BODY_FILE"; }; then
    printf 'PASS %-34s %s\n' "$name" "$actual"
  else
    printf 'FAIL %-34s got %s want %s body=%s\n' "$name" "$actual" "$expected" "$(cat "$BODY_FILE")"
    failures=$((failures + 1))
  fi
}

request() { # curl args -> writes body to $BODY_FILE, prints status code
  curl -s -o "$BODY_FILE" -w '%{http_code}' "$@"
}

WRANGLER_VERSION="$(node -p "require('./node_modules/wrangler/package.json').version")"
echo "wrangler: $WRANGLER_VERSION"
echo "node:     $(node --version)"
echo "log:      $LOG"

(cd web && ../node_modules/.bin/wrangler pages dev dist --port "$PORT") >"$LOG" 2>&1 &
WR_PID=$!

ready=""
for _ in $(seq 1 120); do
  if ! kill -0 "$WR_PID" 2>/dev/null; then
    echo "wrangler exited before becoming ready"; tail -20 "$LOG"; exit 1
  fi
  if [ "$(curl -s -o /dev/null -w '%{http_code}' "$ROUTE")" = "200" ]; then
    ready=1; break
  fi
  sleep 0.5
done
if [ -z "$ready" ]; then
  echo "local Pages server did not answer on $ROUTE"; tail -20 "$LOG"; exit 1
fi
echo "ready:    $ROUTE"
echo

python3 -c "open('$BIG','w').write('{\"x\":\"' + 'a'*70000 + '\"}')"
python3 -c "open('$TOOBIG','w').write('{\"x\":\"' + 'a'*300000 + '\"}')"

check "static / (web/dist/index.html)" 200 "$(request "$BASE/")"
check "static /lanes" 200 "$(request -L "$BASE/lanes")"
check "GET /api/lanes/validate" 200 "$(request "$ROUTE")" '"status":"ready"'
check "POST valid submission" 200 \
  "$(request -X POST "$ROUTE" -H 'content-type: application/json' \
    -H 'cf-connecting-ip: 198.51.100.10' --data @"$SUBMISSION")" '"status":"measured"'
check "POST again (60s cooldown)" 429 \
  "$(request -X POST "$ROUTE" -H 'content-type: application/json' \
    -H 'cf-connecting-ip: 198.51.100.10' --data @"$SUBMISSION")" '"error":"cooldown"'
check "POST non-JSON (415)" 415 \
  "$(request -X POST "$ROUTE" -H 'content-type: text/plain' --data '{}')"
check "POST >64 KiB body (413)" 413 \
  "$(request -X POST "$ROUTE" -H 'content-type: application/json' --data @"$BIG")" '"error":"payload too large"'
check "GET /api/lanes/receipts (no KV)" 200 "$(request "$RECEIPT_ROUTE")" '"status":"degraded"'
check "POST receipt without KV (503)" 503 \
  "$(request -X POST "$RECEIPT_ROUTE" -H 'content-type: application/json' \
    --data @"$RECEIPT")" '"error":"receipt store unavailable"'
check "POST receipt >256 KiB (413)" 413 \
  "$(request -X POST "$RECEIPT_ROUTE" -H 'content-type: application/json' \
    --data @"$TOOBIG")" '"error":"payload too large"'

if [ "${SMOKE_KV:-0}" = "1" ]; then
  echo
  echo "KV binding path: restart wrangler with --kv MYCELIUM_LANE_EDGE_KV"
  kill "$WR_PID" 2>/dev/null
  wait "$WR_PID" 2>/dev/null
  KV_PORT=$((PORT + 1))
  KV_ROUTE="http://127.0.0.1:${KV_PORT}/api/lanes/receipts"
  PERSIST="$(mktemp -d)"
  (cd web && ../node_modules/.bin/wrangler pages dev dist --port "$KV_PORT" --kv MYCELIUM_LANE_EDGE_KV \
    --persist-to "$PERSIST") >"$LOG" 2>&1 &
  WR_PID=$!
  ready=""
  for _ in $(seq 1 120); do
    if ! kill -0 "$WR_PID" 2>/dev/null; then
      echo "wrangler exited before becoming ready"; tail -20 "$LOG"; exit 1
    fi
    if [ "$(curl -s -o /dev/null -w '%{http_code}' "$KV_ROUTE")" = "200" ]; then
      ready=1; break
    fi
    sleep 0.5
  done
  if [ -z "$ready" ]; then
    echo "KV preview did not answer on $KV_ROUTE"; tail -20 "$LOG"; exit 1
  fi
  check "GET receipts (KV bound)" 200 "$(request "$KV_ROUTE")" '"kv_bound":true'
  check "POST receipt (KV)" 200 \
    "$(request -X POST "$KV_ROUTE" -H 'content-type: application/json' \
      --data @"$RECEIPT")" '"duplicate":false'
  check "POST receipt again (idempotent)" 200 \
    "$(request -X POST "$KV_ROUTE" -H 'content-type: application/json' \
      --data @"$RECEIPT")" '"duplicate":true'
  check "GET receipt by id" 200 \
    "$(request "$KV_ROUTE?id=d2ddc4cc0677e55895b74ff4797e3dbb")" '"status":"found"'
  check "GET unknown receipt id (404)" 404 \
    "$(request "$KV_ROUTE?id=00000000000000000000000000000000")"
fi

if [ "${SMOKE_DENYLIST:-0}" = "1" ]; then
  echo
  echo "denylist path: three failed validations on one client key, 61s apart"
  for attempt in 1 2 3; do
    status="$(request -X POST "$ROUTE" -H 'content-type: application/json' \
      -H 'cf-connecting-ip: 198.51.100.77' --data '{not json')"
    check "failed validation #$attempt" 400 "$status" '"error":"invalid JSON"'
    if [ "$attempt" -lt 3 ]; then sleep 61; fi
  done
  check "4th request (denylisted)" 403 \
    "$(request -X POST "$ROUTE" -H 'content-type: application/json' \
      -H 'cf-connecting-ip: 198.51.100.77' --data '{not json')" '"error":"client denied"'
fi

echo
if [ "$failures" -eq 0 ]; then
  echo "RESULT: pass (local Pages runtime, wrangler $WRANGLER_VERSION)"
else
  echo "RESULT: $failures failure(s)"; exit 1
fi
