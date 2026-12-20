"""Versioned, content-addressed task manifest for the opt-in browser grid."""

from __future__ import annotations

import hashlib
import json

from experiments.lane_sweep import generate_specs

TASK_SCHEMA = "mycelium-lane-task@1"
TASK_ID = "local-synthetic-56"
HIGH_RECALL_TASK_ID = "local-synthetic-62"
HIGH_RECALL_LANES = 62
MANIFEST_VERSION = "1"
CORPUS = {"dim": 64, "train": 192, "queries": 64, "seed": 39, "runs": 1}
MAX_RUNS = 10


def build_task_manifest(enabled: bool = True) -> dict:
    manifest = {
        "schema": TASK_SCHEMA,
        "task_id": TASK_ID,
        "manifest_version": MANIFEST_VERSION,
        "enabled": bool(enabled),
        "network": False,
        "verification": "trusted-local",
        "corpus": dict(CORPUS),
        "lanes": [spec.lane_id() for spec in generate_specs(CORPUS["dim"])],
        "runs": {"min": 1, "max": MAX_RUNS},
        "note": "Data-only task. Submit a receipt only after explicit opt-in.",
    }
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    manifest["manifest_sha256"] = hashlib.sha256(canonical).hexdigest()
    return manifest
