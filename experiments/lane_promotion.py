"""T41: dry-run the lane promotion vote.

This is a deterministic synthetic panel, not a real community vote. It exists to
exercise the proposal, evidence, ballot, dissent, and quorum mechanics.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYNTHETIC = ROOT / "labs/data/lane_sweep_report.json"
SYNTHETIC_SCORES = ROOT / "labs/data/lane_scores.jsonl"
REAL = ROOT / "labs/data/lane_real_report.json"
OUT = ROOT / "labs/data/lane_promotion_vote.json"
SCHEMA = "mycelium-lane-promotion-vote@1"
DEFAULT_LANE = "e8.v1.d64.b8.q6.r5"
CHALLENGER_LANE = "e8.v1.d64.b8.q7.r5"

PERSONAS = {
    "hobbyist": {
        "weight": 0.18,
        "weights": {"bytes": 0.45, "mse": 0.10, "recall": 0.15, "migration": 0.30},
        "voice": "local laptop and small archive",
    },
    "edge-maintainer": {
        "weight": 0.17,
        "weights": {"bytes": 0.50, "mse": 0.10, "recall": 0.10, "migration": 0.30},
        "voice": "free-tier and cache budget",
    },
    "release-maintainer": {
        "weight": 0.16,
        "weights": {"bytes": 0.15, "mse": 0.10, "recall": 0.15, "migration": 0.60},
        "voice": "default migration and support burden",
    },
    "accuracy-reviewer": {
        "weight": 0.17,
        "weights": {"bytes": 0.10, "mse": 0.30, "recall": 0.50, "migration": 0.10},
        "voice": "retrieval quality on the holdout",
    },
    "agent-developer": {
        "weight": 0.17,
        "weights": {"bytes": 0.20, "mse": 0.20, "recall": 0.40, "migration": 0.20},
        "voice": "agent workflows and nested search",
    },
    "community-reviewer": {
        "weight": 0.15,
        "weights": {"bytes": 0.30, "mse": 0.20, "recall": 0.30, "migration": 0.20},
        "voice": "reproducibility and public evidence",
    },
}
VOTERS_PER_ROLE = 4


def metric(report: dict, lane_id: str, scores_path: Path | None = None) -> dict:
    for row in report.get("pareto", []):
        if row["lane_id"] == lane_id:
            return row["metrics"]
    for row in report.get("rows", []):
        if row["lane_id"] == lane_id:
            return row["metrics"]
    if scores_path and scores_path.exists():
        for line in scores_path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("lane_id") == lane_id and row.get("status") == "ok":
                return row["metrics"]
    raise KeyError(lane_id)


def load_lane(report: dict, lane_id: str, synthetic: bool) -> dict:
    metrics = metric(report, lane_id, SYNTHETIC_SCORES if synthetic else None)
    return {
        "lane_id": lane_id,
        "bytes": metrics["bytes_per_code"],
        "mse": metrics["mse"],
        "recall": metrics.get("recall_at_10", metrics.get("self_hit")),
        "synthetic_self_hit": metrics.get("self_hit"),
    }


def scale(value: float, low: float, high: float) -> float:
    if high <= low:
        return 1.0
    return (value - low) / (high - low)


def candidate_scores(default: dict, challenger: dict) -> dict:
    low_bytes, high_bytes = sorted((default["bytes"], challenger["bytes"]))
    low_mse, high_mse = sorted((default["mse"], challenger["mse"]))
    low_recall, high_recall = sorted((default["recall"], challenger["recall"]))

    def score(candidate: dict, migration: float) -> dict:
        return {
            "bytes": 1.0 - scale(candidate["bytes"], low_bytes, high_bytes),
            "mse": 1.0 - scale(candidate["mse"], low_mse, high_mse),
            "recall": scale(candidate["recall"], low_recall, high_recall),
            "migration": migration,
        }

    return {
        "default": score(default, 1.0),
        "challenger": score(challenger, 0.5),
    }


def simulate_votes(default: dict, challenger: dict, seed: int = 41) -> list[dict]:
    rng = random.Random(seed)
    scores = candidate_scores(default, challenger)
    votes = []
    for role, persona in PERSONAS.items():
        for number in range(1, VOTERS_PER_ROLE + 1):
            weights = {
                key: max(0.01, value * (0.75 + 0.5 * rng.random()))
                for key, value in persona["weights"].items()
            }
            total = sum(weights.values())
            weights = {key: value / total for key, value in weights.items()}
            utility = {
                candidate: sum(
                    weights[key] * scores[candidate][key] for key in weights
                )
                for candidate in ("default", "challenger")
            }
            winner = max(utility, key=utility.get)
            loser = "challenger" if winner == "default" else "default"
            gap = utility[winner] - utility[loser]
            confidence = round(min(0.99, 0.5 + gap), 3)
            if gap < 0.015:
                choice = "abstain"
            else:
                choice = f"promote-{CHALLENGER_LANE}" if winner == "challenger" else f"keep-{DEFAULT_LANE}"
            if choice.startswith("promote"):
                reason = (
                    f"real holdout recall +{challenger['recall'] - default['recall']:.1%}, "
                    f"MSE {challenger['mse']:.2e} vs {default['mse']:.2e}, for "
                    f"+{challenger['bytes'] - default['bytes']} B"
                )
            elif choice.startswith("keep"):
                reason = (
                    f"+{challenger['bytes'] - default['bytes']} B (+"
                    f"{(challenger['bytes'] / default['bytes'] - 1) * 100:.1f}%) and a "
                    "default migration are not justified by a small recall gain"
                )
            else:
                reason = "utility gap too small to recommend a default change"
            votes.append(
                {
                    "voter": f"{role}-{number:02d}",
                    "role": role,
                    "voice": persona["voice"],
                    "choice": choice,
                    "confidence": confidence,
                    "reason": reason,
                    "utility": {key: round(value, 4) for key, value in utility.items()},
                }
            )
    return votes


def tally(votes: list[dict]) -> dict:
    counts = {"keep": 0, "promote": 0, "abstain": 0}
    by_role: dict[str, dict[str, int]] = {}
    for vote in votes:
        key = "keep" if vote["choice"].startswith("keep") else "promote" if vote["choice"].startswith("promote") else "abstain"
        counts[key] += 1
        by_role.setdefault(vote["role"], {"keep": 0, "promote": 0, "abstain": 0})[key] += 1
    total = len(votes)
    quorum = 0.75
    return {
        "total": total,
        "counts": counts,
        "by_role": by_role,
        "quorum": quorum,
        "quorum_met": total > 0 and (total - counts["abstain"]) / total >= quorum,
        "weighted_result": "promote" if counts["promote"] > counts["keep"] else "keep" if counts["keep"] > counts["promote"] else "tie",
    }


def build_report() -> dict:
    synthetic = json.loads(SYNTHETIC.read_text(encoding="utf-8"))
    real = json.loads(REAL.read_text(encoding="utf-8"))
    default_syn = load_lane(synthetic, DEFAULT_LANE, True)
    challenger_syn = load_lane(synthetic, CHALLENGER_LANE, True)
    default_real = load_lane(real, DEFAULT_LANE, False)
    challenger_real = load_lane(real, CHALLENGER_LANE, False)
    votes = simulate_votes(default_real, challenger_real)
    result = tally(votes)
    proposal = {
        "id": "lane-default-e8-6-5-to-7-5",
        "from": DEFAULT_LANE,
        "to": CHALLENGER_LANE,
        "scope": "new collections only; existing collections stay readable",
        "byte_delta": challenger_real["bytes"] - default_real["bytes"],
        "byte_delta_pct": round((challenger_real["bytes"] / default_real["bytes"] - 1) * 100, 2),
        "recall_delta": round(challenger_real["recall"] - default_real["recall"], 6),
        "mse_delta": round(challenger_real["mse"] - default_real["mse"], 12),
        "evidence": [
            "labs/data/lane_real_report.json",
            "labs/data/lane_sweep_report.json",
            "docs/PROMOTION.md",
        ],
    }
    return {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "simulation": True,
        "binding": False,
        "classifier": "deterministic-local-panel-v1",
        "jev": {
            "available": bool(os.environ.get("JEV_API_KEY")),
            "used": False,
            "note": "No JEV_API_KEY/typesafe-sdk in this environment; this is a Jev-shaped local choice simulation.",
        },
        "proposal": proposal,
        "evidence": {
            "synthetic": {"default": default_syn, "challenger": challenger_syn},
            "real": {"default": default_real, "challenger": challenger_real},
        },
        "ballot": {
            "voters": len(votes),
            "voter_source": "synthetic role panel; not real community members",
            "options": [f"keep-{DEFAULT_LANE}", f"promote-{CHALLENGER_LANE}", "abstain"],
        },
        "votes": votes,
        "tally": result,
        "recommendation": f"promote-{CHALLENGER_LANE}" if result["weighted_result"] == "promote" else f"keep-{DEFAULT_LANE}",
        "authority": "advisory; not a default change",
        "objections": [
            "The T41 holdout was 300 queries from one text corpus; T42b later added a second real corpus and larger holdout, and T42a recorded Node conformance.",
            "The challenger adds 8 B/code (+8.6%) and changes the new-collection default.",
            "This ballot is synthetic; no real community roster or ballot exists, and T225 recorded a maintainer decision to keep 6+5.",
        ],
        "next_gates": [
            "A future default change needs a new recorded decision and a release; the current maintainer decision keeps 6+5.",
            "A future community vote needs four distinct real people and conflict-of-interest disclosure (nominate through the lane_vote_nomination issue template).",
            "Keep existing collections on 6+5; migration remains not authorized (docs/MIGRATION.md).",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if OUT.exists() and not args.force:
        print(f"{OUT} exists; use --force to rewrite")
        return
    report = build_report()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
    print(json.dumps({
        "recommendation": report["recommendation"],
        "simulation": report["simulation"],
        "tally": report["tally"]["counts"],
        "quorum_met": report["tally"]["quorum_met"],
        "sha256": digest,
    }, indent=2))


if __name__ == "__main__":
    main()
