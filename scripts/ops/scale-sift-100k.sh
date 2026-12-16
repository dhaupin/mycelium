#!/usr/bin/env bash
# Official SIFT 100k regression profile. Set MYCELIUM_SIFT_DATA to the HDF5,
# or pass the HDF5 as the first argument.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DATA_DIR="${MYCELIUM_SIFT_DATA:-${1:-}}"
if [[ -z "$DATA_DIR" ]]; then
  echo "usage: MYCELIUM_SIFT_DATA=/data/sift-128-euclidean.hdf5 $0  (or: $0 /data/sift-128-euclidean.hdf5)" >&2
  exit 2
fi
WORK_DIR="${MYCELIUM_AUDIT_DIR:-$HOME/.local/share/mycelium/audit}"
PYTHON_BIN="${PYTHON:-python3}"
exec "$PYTHON_BIN" "$ROOT/scripts/ops/audit.py" --work-dir "$WORK_DIR" \
  scale --profile sift100k --data-dir "$DATA_DIR"
