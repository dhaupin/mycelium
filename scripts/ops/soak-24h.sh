#!/usr/bin/env bash
# Local durable 24-hour soak runner. Override the directory for your host.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORK_DIR="${MYCELIUM_AUDIT_DIR:-$HOME/.local/share/mycelium/audit}"
PYTHON_BIN="${PYTHON:-python3}"
exec "$PYTHON_BIN" "$ROOT/scripts/ops/audit.py" --work-dir "$WORK_DIR" \
  soak --level 24h --resume "$@"
