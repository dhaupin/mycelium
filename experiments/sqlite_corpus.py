"""Validate the SQLite/D1 SQ0 corpus and write a planning receipt.

    python -m experiments.sqlite_corpus
    python -m experiments.sqlite_corpus --json

SQ0 is corpus collection, not execution. This runner validates the corpus and
the planned, implemented, and unsupported lists; it never opens a store or
claims a passing SQL corpus. SQ1 and later gates are implemented separately,
and the executable corpus is run with
``python -m experiments.sql_corpus --dialect sqlite``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from experiments.sql_corpus import load_corpus
from mycelium_ext.adapters.sql.dialect import DIALECTS

ROOT = Path(__file__).resolve().parents[1]
CORPUS_PATH = ROOT / "sql/corpus/sqlite/corpus.json"
PLANNED_PATH = ROOT / "sql/corpus/sqlite/planned.json"
UNSUPPORTED_PATH = ROOT / "sql/corpus/sqlite/unsupported.json"
IMPLEMENTED_PATH = ROOT / "sql/corpus/sqlite/implemented.json"
RECEIPT_PATH = ROOT / "labs/data/sqlite_corpus_plan.json"
FORMAT = "mycelium-sqlite-corpus-plan@1"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_features(path: Path, *, statuses: set[str] | None = None) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1:
        raise ValueError(f"{path.name} version must be 1")
    if data.get("dialect") != "sqlite":
        raise ValueError(f"{path.name} dialect must be sqlite")
    features = data.get("features")
    if not isinstance(features, list):
        raise ValueError(f"{path.name} features must be a list")
    ids = set()
    for feature in features:
        feature_id = feature.get("id")
        if not isinstance(feature_id, str) or not feature_id:
            raise ValueError(f"{path.name} feature ids must be non-empty strings")
        if feature_id in ids:
            raise ValueError(f"{path.name} duplicate feature id: {feature_id}")
        ids.add(feature_id)
        if not isinstance(feature.get("reason"), str) or not feature["reason"]:
            raise ValueError(f"{path.name} feature {feature_id} needs a reason")
        if statuses is not None:
            if feature.get("status") not in statuses:
                raise ValueError(
                    f"{path.name} feature {feature_id} status must be one of "
                    f"{sorted(statuses)}"
                )
        else:
            if not isinstance(feature.get("gate"), str) or not feature["gate"]:
                raise ValueError(f"{path.name} feature {feature_id} needs a gate")
            if not feature.get("sql") and not feature.get("http"):
                raise ValueError(
                    f"{path.name} feature {feature_id} needs sql or http"
                )
    return features


def plan() -> dict:
    corpus = load_corpus(CORPUS_PATH, "sqlite", allow_planned=True)
    planned = _load_features(PLANNED_PATH)
    unsupported = _load_features(
        UNSUPPORTED_PATH, statuses={"later", "never"}
    )
    implemented_features = _load_features(
        IMPLEMENTED_PATH, statuses={"done"}
    )
    steps = sum(len(case["steps"]) for case in corpus["cases"])
    gates = Counter(feature["gate"] for feature in planned)
    statuses = Counter(feature["status"] for feature in unsupported)
    implemented = "sqlite" in DIALECTS
    def gate_number(gate: str) -> int:
        return int(gate[2:]) if gate.startswith("SQ") and gate[2:].isdigit() else 10**9

    next_gate = min(gates, key=gate_number) if gates else "done"
    return {
        "format": FORMAT,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dialect": "sqlite",
        "implemented": implemented,
        "next_gate": next_gate if implemented else "SQ1",
        "corpus": str(CORPUS_PATH.relative_to(ROOT)),
        "corpus_sha256": _sha256(CORPUS_PATH),
        "cases": {"total": len(corpus["cases"]), "steps": steps},
        "case_ids": [case["id"] for case in corpus["cases"]],
        "planned": {
            "path": str(PLANNED_PATH.relative_to(ROOT)),
            "sha256": _sha256(PLANNED_PATH),
            "total": len(planned),
            "by_gate": dict(sorted(gates.items())),
            "features": planned,
        },
        "implemented_features": {
            "path": str(IMPLEMENTED_PATH.relative_to(ROOT)),
            "sha256": _sha256(IMPLEMENTED_PATH),
            "total": len(implemented_features),
            "features": implemented_features,
        },
        "unsupported": {
            "path": str(UNSUPPORTED_PATH.relative_to(ROOT)),
            "sha256": _sha256(UNSUPPORTED_PATH),
            "total": len(unsupported),
            "by_status": dict(sorted(statuses.items())),
            "features": unsupported,
        },
        "notes": corpus.get("notes", {}),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=RECEIPT_PATH)
    parser.add_argument("--no-write", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    receipt = plan()
    if not args.no_write:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    if args.json:
        print(json.dumps(receipt, indent=2, sort_keys=True))
    else:
        print(
            f"sqlite SQ0: {receipt['cases']['total']} cases, "
            f"{receipt['cases']['steps']} steps, "
            f"{receipt['planned']['total']} planned, "
            f"{receipt['implemented_features']['total']} implemented, "
            f"{receipt['unsupported']['total']} unsupported"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
