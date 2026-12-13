"""T129 receipt: binary payload-index state is smaller than JSON."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from mycelium.payload_index import PayloadIndex, candidate_keys
from mycelium.store.kv import _payload_digest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "labs/data/payload_index_state.json"
COUNT = 10_000
WHERE = {"$and": [{"bucket": 1}, {"i": {"$gte": 5_000}}]}


def _payloads() -> list[dict]:
    return [
        {
            "bucket": index % 8,
            "i": index,
            "source": "even" if index % 2 == 0 else "odd",
        }
        for index in range(COUNT)
    ]


def build(output: Path) -> dict:
    keys = [f"k{index:05d}" for index in range(COUNT)]
    payloads = _payloads()
    index = PayloadIndex(keys, payloads)
    digest = _payload_digest(keys, payloads)
    state = index.to_state()
    state["payload_sha256"] = digest
    json_bytes = len(
        json.dumps(state, allow_nan=False, separators=(",", ":")).encode("utf-8")
    )
    binary = index.to_binary(keys, digest)
    restored = PayloadIndex.from_binary(keys, binary, payload_sha256=digest)
    checks = {
        "round_trip": restored.stats() == index.stats(),
        "candidates_match": candidate_keys(WHERE, restored)
        == candidate_keys(WHERE, index),
        "binary_smaller": len(binary) < json_bytes,
    }
    if not all(checks.values()):
        raise RuntimeError(f"payload index state receipt check failed: {checks}")
    report = {
        "schema": "mycelium-payload-index-state@1",
        "generated": datetime.now(timezone.utc).isoformat(),
        "count": COUNT,
        "where": WHERE,
        "json_bytes": json_bytes,
        "binary_bytes": len(binary),
        "saved_bytes": json_bytes - len(binary),
        "saved_percent": round(100 * (1 - len(binary) / json_bytes), 2),
        "stats": index.stats(),
        "checks": checks,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    report = build(args.output)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
