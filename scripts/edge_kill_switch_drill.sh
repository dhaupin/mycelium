#!/usr/bin/env bash
# Verify the live Pages receipt-store kill switch. Set LANE_GRID_ENABLED=false in
# the Pages production environment and redeploy, then run:
#   npm run drill:edge:kill
# After restoring the variable, run:
#   EXPECT=enabled npm run drill:edge:kill
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

BASE="${BASE:-https://mycelium.creadev.org}"
RECEIPT="${RECEIPT:-labs/data/browser_receipt_example.json}"
RECEIPT_ID="${RECEIPT_ID:-d2ddc4cc0677e55895b74ff4797e3dbb}"
EXPECT="${EXPECT:-disabled}"
BODY="$(mktemp)"
failures=0

cleanup() { rm -f "$BODY"; }
trap cleanup EXIT

request() {
  curl -sS -o "$BODY" -w '%{http_code}' "$@"
}

check() {
  local name="$1" expected="$2" actual="$3" assertion="${4:-}"
  if [ "$actual" = "$expected" ] && { [ -z "$assertion" ] || python3 -c "$assertion" <"$BODY"; }; then
    printf 'PASS %-36s %s\n' "$name" "$actual"
  else
    printf 'FAIL %-36s got %s want %s body=%s\n' "$name" "$actual" "$expected" "$(cat "$BODY")"
    failures=$((failures + 1))
  fi
}

# Pages can briefly serve the previous deployment from an old isolate after a
# redeploy. Poll until the requested state is visible before asserting.
wait_get() {
  local assertion="$1"
  LAST_CODE=000
  for _ in $(seq 1 30); do
    LAST_CODE="$(request "$BASE/api/lanes/receipts")"
    if [ "$LAST_CODE" = 200 ] && python3 -c "$assertion" <"$BODY"; then
      return 0
    fi
    sleep 2
  done
  return 1
}

wait_post_disabled() {
  LAST_CODE=000
  for _ in $(seq 1 30); do
    LAST_CODE="$(request -X POST "$BASE/api/lanes/receipts" -H 'content-type: application/json' --data @"$RECEIPT")"
    if [ "$LAST_CODE" = 503 ] && python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["error"]=="grid disabled"' <"$BODY"; then
      return 0
    fi
    sleep 2
  done
  return 1
}

echo "base:   $BASE"
echo "expect: $EXPECT"

case "$EXPECT" in
  disabled)
    wait_get 'import json,sys; d=json.load(sys.stdin); assert d["status"]=="disabled" and d["enabled"] is False'
    check "GET readiness (disabled)" 200 "$LAST_CODE" \
      'import json,sys; d=json.load(sys.stdin); assert d["status"]=="disabled" and d["enabled"] is False'
    wait_post_disabled
    check "POST receipt (503)" 503 "$LAST_CODE" \
      'import json,sys; d=json.load(sys.stdin); assert d["error"]=="grid disabled"'
    check "GET existing receipt (read still works)" 200 \
      "$(request "$BASE/api/lanes/receipts?id=$RECEIPT_ID")" \
      'import json,sys; d=json.load(sys.stdin); assert d["status"]=="found"'
    ;;
  enabled)
    wait_get 'import json,sys; d=json.load(sys.stdin); assert d["status"]=="ready" and d["enabled"] is True and d["kv_bound"] is True'
    check "GET readiness (enabled)" 200 "$LAST_CODE" \
      'import json,sys; d=json.load(sys.stdin); assert d["status"]=="ready" and d["enabled"] is True and d["kv_bound"] is True'
    ;;
  *)
    echo "EXPECT must be enabled or disabled" >&2
    exit 2
    ;;
esac

echo
if [ "$failures" -eq 0 ]; then
  echo "RESULT: pass (live Pages kill switch, $EXPECT)"
else
  echo "RESULT: $failures failure(s)"; exit 1
fi
