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
HIGH_RECALL_EVIDENCE = ROOT / "labs/data/high_recall_lane_evidence_t278_631v2.json"
HIGH_RECALL_OUT = ROOT / "labs/data/high_recall_gate_t278_631v2.json"
HIGH_RECALL_GATE_NAMES = (
    "lane_spec",
    "python_conformance",
    "real_embeddings",
    "sift_corpus",
    "node_conformance",
    "sharded_portable",
    "mutations_rejected",
    "opt_in_only",
    "default_unchanged",
    "migration_note",
)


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
    signoff_for_path = (
        gates["community_signoff"] if gates["real_votes"] else gates["maintainer_signoff"]
    )
    return {
        "schema": "mycelium-lane-gate@1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "default": DEFAULT,
        "candidate": CANDIDATE,
        "gates": gates,
        "evidence_ready": evidence_ready,
        "ready_for_binding": evidence_ready
        and decision_ready
        and signoff_for_path,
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


def _default_lane_unchanged(root: Path) -> bool:
    path = root / "labs/data/lane_default.json"
    if not path.is_file():
        return False
    try:
        default = _read(path)
    except (OSError, ValueError):
        return False
    return (
        default.get("codec") == "packed-residual-e8"
        and default.get("base_bits") == 6
        and default.get("residual_bits") == 5
        and default.get("example_lane_id") == DEFAULT
    )


def _sift_metadata_ok(corpora: dict) -> bool:
    if not isinstance(corpora, dict):
        return False
    meta = corpora.get("sift")
    if meta is None:
        for key, value in corpora.items():
            if "sift" in str(key).lower():
                meta = value
                break
    if not isinstance(meta, dict):
        return False
    source = " ".join(
        str(meta.get(key, ""))
        for key in ("source", "name", "dataset", "description")
    ).lower()
    try:
        dim = int(meta.get("dim", 0))
    except (TypeError, ValueError):
        dim = 0
    return "sift" in source and dim == 128


def _corpus_entry_ok(by_corpus: dict, corpus: str, config_id: str) -> bool:
    table = by_corpus.get(corpus) if isinstance(by_corpus, dict) else None
    entry = table.get(config_id) if isinstance(table, dict) else None
    if not isinstance(entry, dict):
        return False
    try:
        n_queries = int(entry.get("n_queries", 0) or 0)
    except (TypeError, ValueError):
        n_queries = 0
    return entry.get("status") == "ok" and n_queries > 0


def _dim64_bytes(rows: list, by_corpus: dict, lane_id: str, config_id: str):
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("lane_id") != lane_id or row.get("opt_in") is not True:
            continue
        spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
        dim = spec.get("dim", row.get("dim"))
        if dim not in (None, 64):
            continue
        metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
        if metrics.get("bytes_per_code") is not None:
            return metrics["bytes_per_code"]
    table = by_corpus.get("20newsgroups") if isinstance(by_corpus, dict) else None
    entry = table.get(config_id) if isinstance(table, dict) else None
    if isinstance(entry, dict) and entry.get("bytes_per_vector") is not None:
        return entry["bytes_per_vector"]
    return None


def evaluate_high_recall(
    root: Path = ROOT, evidence_path: Path | None = None
) -> dict:
    """Evaluate opt-in high-recall evidence without binding a default change."""
    path = Path(evidence_path) if evidence_path is not None else HIGH_RECALL_EVIDENCE
    evidence = _read(path)
    configs = evidence.get("configs") if isinstance(evidence.get("configs"), list) else []
    rows = evidence.get("rows") if isinstance(evidence.get("rows"), list) else []
    by_corpus = evidence.get("by_corpus") if isinstance(evidence.get("by_corpus"), dict) else {}
    corpora = evidence.get("corpora") if isinstance(evidence.get("corpora"), dict) else {}
    conformance = (
        evidence.get("conformance")
        if isinstance(evidence.get("conformance"), dict)
        else {}
    )
    by_lane_conf = (
        conformance.get("by_lane")
        if isinstance(conformance.get("by_lane"), dict)
        else {}
    )
    migration = root / "docs/MIGRATION.md"
    migration_ok = migration.exists() and (
        "not authorized" in migration.read_text(encoding="utf-8").lower()
    )
    default_ok = _default_lane_unchanged(root)
    conf_passed = conformance.get("passed") is True
    sift_meta_ok = _sift_metadata_ok(corpora)

    candidates: dict[str, dict] = {}
    for config in configs:
        if not isinstance(config, dict):
            continue
        lane_id = str(config.get("lane_id") or "")
        config_id = str(config.get("id") or lane_id)
        kernel = str(config.get("kernel") or "")
        codec = str(config.get("codec") or "")
        base_bits = config.get("base_bits")
        residual_bits = config.get("residual_bits")
        try:
            spec = LaneSpec.from_lane_id(lane_id)
            lane_spec_ok = (
                spec.lane_id() == lane_id
                and spec.kernel == kernel
                and spec.base_bits == int(base_bits)
                and spec.residual_bits == int(residual_bits)
            )
        except (KeyError, TypeError, ValueError):
            lane_spec_ok = False

        lane_conf = by_lane_conf.get(lane_id) or by_lane_conf.get(config_id) or {}
        checks = lane_conf.get("checks") if isinstance(lane_conf, dict) else {}
        if not isinstance(checks, dict):
            checks = {}
        has_lane_conf = isinstance(lane_conf, dict) and bool(lane_conf)
        row_opt_in = any(
            isinstance(row, dict)
            and row.get("lane_id") == lane_id
            and row.get("opt_in") is True
            for row in rows
        )
        gates = {
            "lane_spec": lane_spec_ok,
            "python_conformance": conf_passed
            and has_lane_conf
            and bool(checks.get("python_roundtrip")),
            "real_embeddings": all(
                _corpus_entry_ok(by_corpus, corpus, config_id)
                for corpus in ("20newsgroups", "digits")
            ),
            "sift_corpus": sift_meta_ok
            and _corpus_entry_ok(by_corpus, "sift", config_id),
            "node_conformance": conf_passed
            and conformance.get("python_node_parity") is True
            and bool(lane_conf.get("passed"))
            and bool(checks.get("node_parity")),
            "sharded_portable": conf_passed
            and conformance.get("sharded_portable") is True
            and bool(checks.get("sharded_portable")),
            "mutations_rejected": conf_passed
            and conformance.get("mutations_rejected") is True
            and bool(checks.get("mutations_rejected")),
            "opt_in_only": row_opt_in and lane_id != DEFAULT,
            "default_unchanged": default_ok,
            "migration_note": migration_ok,
        }
        missing = [name for name in HIGH_RECALL_GATE_NAMES if not gates[name]]
        evidence_ready = not missing
        candidates[lane_id or config_id] = {
            "lane_id": lane_id,
            "kernel": kernel,
            "codec": codec,
            "base_bits": base_bits,
            "residual_bits": residual_bits,
            "bytes_per_vector_dim64": _dim64_bytes(
                rows, by_corpus, lane_id, config_id
            ),
            "gates": gates,
            "evidence_ready": evidence_ready,
            "default_change_requested": False,
            "ready_for_binding": False,
            "recommendation": "opt_in" if evidence_ready else "hold",
            "missing_gates": missing,
        }

    try:
        evidence_rel = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        evidence_rel = str(path)
    aggregate_gates = {
        name: bool(candidates)
        and all(candidate["gates"][name] for candidate in candidates.values())
        for name in HIGH_RECALL_GATE_NAMES
    }
    all_ready = bool(candidates) and all(
        candidate["evidence_ready"] for candidate in candidates.values()
    )
    return {
        "schema": "mycelium-high-recall-gate@1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "task_key": "T278-CORE-631V2",
        "default": DEFAULT,
        "default_unchanged": default_ok,
        "binding": False,
        "default_changed": False,
        "all_evidence_ready": all_ready,
        "gates": aggregate_gates,
        "lane_ids": list(candidates),
        "candidates": candidates,
        "note": (
            "Opt-in evidence gate for high-recall lanes. Passing evidence does "
            "not promote a default or bind a vote; the default 6+5 lane is "
            "unchanged and no default-change decision exists."
        ),
        "evidence": {
            "high_recall": evidence_rel,
            "migration": "docs/MIGRATION.md",
            "default_lane": "labs/data/lane_default.json",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument(
        "--high-recall",
        action="store_true",
        help="evaluate opt-in high-recall evidence without changing default",
    )
    parser.add_argument(
        "--evidence",
        type=Path,
        default=None,
        help="high-recall evidence JSON path",
    )
    args = parser.parse_args()
    if args.evidence is not None and not args.high_recall:
        parser.error("--evidence requires --high-recall")
    if args.high_recall:
        report = evaluate_high_recall(evidence_path=args.evidence)
        out = args.out or HIGH_RECALL_OUT
    else:
        report = evaluate()
        out = args.out or OUT
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
