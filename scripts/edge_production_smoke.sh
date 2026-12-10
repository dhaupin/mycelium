#!/usr/bin/env bash
# Exercise the live Pages receipt store: readiness, a bounded write, idempotency,
# readback, and a missing id. Production only; no Cloudflare credentials needed.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

BASE="${BASE:-https://mycelium.creadev.org}"
RECEIPT="${RECEIPT:-labs/data/browser_receipt_example.json}"
RECEIPT_ID="${RECEIPT_ID:-d2ddc4cc0677e55895b74ff4797e3dbb}"
BODY="$(mktemp)"
failures=0

cleanup() { rm -f "$BODY"; }
trap cleanup EXIT

request() { # curl args -> writes body to $BODY, prints status code
  curl -sS -o "$BODY" -w '%{http_code}' "$@"
}

check() { # name expected actual [python assertion]
  local name="$1" expected="$2" actual="$3" assertion="${4:-}"
  if [ "$actual" = "$expected" ] && { [ -z "$assertion" ] || python3 -c "$assertion" <"$BODY"; }; then
    printf 'PASS %-36s %s\n' "$name" "$actual"
  else
    printf 'FAIL %-36s got %s want %s body=%s\n' "$name" "$actual" "$expected" "$(cat "$BODY")"
    failures=$((failures + 1))
  fi
}

echo "base:    $BASE"
echo "receipt: $RECEIPT"

check "GET readiness" 200 "$(request "$BASE/api/lanes/receipts")" \
  'import json,sys; d=json.load(sys.stdin); assert d["status"]=="ready" and d["kv_bound"] is True and d["enabled"] is True'

first="$(request -X POST "$BASE/api/lanes/receipts" -H 'content-type: application/json' --data @"$RECEIPT")"
check "POST receipt" 200 "$first" \
  'import json,sys; d=json.load(sys.stdin); assert d["status"]=="stored" and d["schema"]=="mycelium-lane-receipt@1" and d["receipt_id"]=="d2ddc4cc0677e55895b74ff4797e3dbb" and d["duplicate"] in (False, True)'

check "POST receipt again (idempotent)" 200 \
  "$(request -X POST "$BASE/api/lanes/receipts" -H 'content-type: application/json' --data @"$RECEIPT")" \
  'import json,sys; d=json.load(sys.stdin); assert d["status"]=="stored" and d["duplicate"] is True'

check "GET receipt by id" 200 \
  "$(request "$BASE/api/lanes/receipts?id=$RECEIPT_ID")" \
  'import json,sys; d=json.load(sys.stdin); assert d["status"]=="found" and d["receipt_id"]=="d2ddc4cc0677e55895b74ff4797e3dbb"'

check "GET unknown receipt id (404)" 404 \
  "$(request "$BASE/api/lanes/receipts?id=00000000000000000000000000000000")" \
  'import json,sys; d=json.load(sys.stdin); assert d["error"]=="receipt not found"'

echo
if [ "$failures" -eq 0 ]; then
  echo "RESULT: pass (live Pages receipt store)"
else
  echo "RESULT: $failures failure(s)"; exit 1
fi
