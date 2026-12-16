"""T42c: evaluate promotion evidence without changing the default lane.

Run: python -m experiments.lane_promotion_gate
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from experiments.lane_vote_packet import (
    load as load_vote_packet,
    maintainer_decision_ready,
    maintainer_signoff_ready,
    real_votes_ready,
    signoff_ready,
)
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = "e8.v1.d64.b8.q6.r5"
CANDIDATE = "e8.v1.d64.b8.q7.r5"
OUT = ROOT / "labs/data/lane_gate.json"


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def evaluate(root: Path = ROOT) -> dict:
    real = _read(root / "labs/data/lane_real_report.json")
    second = _read(root / "labs/data/lane_second_corpus.json")
    node = _read(root / "labs/data/lane_node_conformance.json")
    packet = load_vote_packet(root / "labs/data/lane_vote_packet.json")
    shard = _read(root / "labs/reports/vant_shard_75_parity.json")
    migration = root / "docs/MIGRATION.md"

    gates = {
        "lane_spec": LaneSpec.from_lane_id(CANDIDATE).lane_id() == CANDIDATE,
        "python_conformance": real.get("passed", 0) > 0
        and real.get("failed") == 0,
        "first_corpus": second.get("candidates", 0) > 0
        and second.get("failed") == 0,
        "second_corpus": second.get("schema") == "mycelium-lane-second-corpus@1"
        and second.get("passed", 0) > 0
        and second.get("failed") == 0
        and second.get("proposal", {}).get("candidate", {}).get("lane_id")
        == CANDIDATE,
        "node_conformance": node.get("lane") == CANDIDATE
        and bool(node.get("node_top_matches"))
        and bool(node.get("node_reads_7_5")),
        "sharded_portable": shard.get("lane") == CANDIDATE
        and shard.get("verdict") == "parity"
        and bool(shard.get("checks", {}).get("mixed_lane_rejected")),
        "migration_note": migration.exists()
        and "not authorized" in migration.read_text(encoding="utf-8").lower(),
        "real_votes": real_votes_ready(packet),
        "maintainer_decision": maintainer_decision_ready(packet),
        "maintainer_signoff": maintainer_signoff_ready(packet),
        "community_signoff": signoff_ready(packet),
    }
    evidence_ready = all(
        gates[name]
        for name in (
            "lane_spec",
            "python_conformance",
            "first_corpus",
            "second_corpus",
            "node_conformance",
            "sharded_portable",
            "migration_note",
        )
    )
    decision_ready = gates["real_votes"] or gates["maintainer_decision"]
    return {
        "schema": "mycelium-lane-gate@1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "default": DEFAULT,
        "candidate": CANDIDATE,
        "gates": gates,
        "evidence_ready": evidence_ready,
        "ready_for_binding": evidence_ready
        and decision_ready
        and gates["maintainer_signoff"],
        "binding": bool(packet.get("binding")),
        "default_changed": bool(packet.get("default_changed")),
        "decision": packet.get("decision"),
        "note": (
            "Evidence gates can clear without authorizing a default change. "
            "A community tally or a maintainer decision is read from the T52 "
            "packet; the T41 panel is a labeled simulation."
        ),
        "evidence": {
            "first_corpus": "labs/data/lane_real_report.json",
            "second_corpus": "labs/data/lane_second_corpus.json",
            "node_conformance": "labs/data/lane_node_conformance.json",
            "sharded_portable": "labs/reports/vant_shard_75_parity.json",
            "migration": "docs/MIGRATION.md",
            "votes": "labs/data/lane_vote_packet.json",
            "votes_simulation": "labs/data/lane_promotion_vote.json",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    report = evaluate()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
