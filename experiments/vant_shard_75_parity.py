"""T49: cross-language probe of a 7+5 E8 portable shard set.

Run from the repository root:

    python -m experiments.vant_shard_75_parity

Python builds a 4-shard database on the promotion lane
``e8.v1.d64.b8.q7.r5`` and exports it as a shard manifest plus four ``MYCS3``
files. Node loads the manifest through ``ShardedSnapshot`` and merges global
top-k. Python then re-reads every shard and the manifest, compares count, keys,
payloads, checksum, codec, and ``code_nbytes`` per shard plus the global top-k,
and rebuilds two malformed shard sets to confirm Node fails closed: a missing
shard, and a 6+5 shard swapped into the 7+5 set with its manifest ``sha256``,
``codec``, and ``code_nbytes`` updated. The second case proves the portable
shard lane guard rejects a mixed-lane set before search.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from mycelium.portable_reader import load_portable
from mycelium.store.sharding import ShardSpec, ShardedDB

ROOT = Path(__file__).resolve().parent.parent
NODE_PROBE = ROOT / "integrations/vant/demo/sharded-parity-75.js"
REPORT = ROOT / "labs/reports/vant_shard_75_parity.json"

DIM = 64
COUNT = 128
SHARDS = 4
BASE_BITS = 7
RESIDUAL_BITS = 5
TOP_K = 10
SEED = 49
LANE = f"e8.v1.d{DIM}.b8.q{BASE_BITS}.r{RESIDUAL_BITS}"
DEFAULT_LANE = f"e8.v1.d{DIM}.b8.q6.r{RESIDUAL_BITS}"


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_json(payload) -> str:
    data = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha256_bytes(data)


def _sha256_file(path) -> str:
    return _sha256_bytes(Path(path).read_bytes())


def merge_top(snapshots, vector, limit: int = TOP_K):
    matches = []
    for snapshot in snapshots:
        matches.extend(snapshot.nearest(vector, limit))
    matches.sort(key=lambda match: (match.distance, match.key))
    return matches[:limit]


def build_dataset(n: int = COUNT, dim: int = DIM, clusters: int = 8, seed: int = SEED):
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(clusters, dim))
    labels = rng.integers(0, clusters, size=n)
    vectors = centers[labels] + 0.4 * rng.normal(size=(n, dim))
    keys = [f"shard-doc-{number:04d}" for number in range(n)]
    payloads = [{"i": number, "cluster": int(labels[number])} for number in range(n)]
    return keys, vectors, payloads


def build_queries(vectors):
    queries = [
        {"name": f"row-{number:03d}", "vector": vectors[number].tolist()}
        for number in (0, 17, 63, 111)
    ]
    queries.append(
        {"name": "mid-000-017", "vector": ((vectors[0] + vectors[17]) / 2).tolist()}
    )
    rng = np.random.default_rng(SEED + 1)
    queries.append(
        {"name": "jitter-063", "vector": (vectors[63] + 0.1 * rng.normal(size=DIM)).tolist()}
    )
    return queries


def run_node(manifest_path: Path, queries_path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            "node",
            str(NODE_PROBE),
            "--manifest",
            str(manifest_path),
            "--queries",
            str(queries_path),
            "--top-k",
            str(TOP_K),
        ],
        capture_output=True,
        text=True,
    )


def read_shard(path: Path) -> dict:
    snapshot = load_portable(path, apply_delta=False)
    return {
        "count": snapshot.count,
        "codec": snapshot.codec.codec_id,
        "base_bits": int(snapshot.manifest.get("base_bits", 0)),
        "residual_bits": int(snapshot.manifest.get("residual_bits", 0)),
        "code_nbytes": snapshot.code_nbytes,
        "file_bytes": path.stat().st_size,
        "file_sha256": _sha256_file(path),
        "codes_sha256": _sha256_bytes(b"".join(snapshot.codes)),
        "keys_sha256": _sha256_json(snapshot.keys()),
        "payloads_sha256": _sha256_json(snapshot.payloads),
        "keys": snapshot.keys(),
        "payloads": snapshot.payloads,
    }


def main() -> None:
    if shutil.which("node") is None:
        raise RuntimeError("node is required for the T49 shard parity probe")
    keys, vectors, payloads = build_dataset()
    queries = build_queries(vectors)
    checks: dict[str, bool] = {}
    notes: list[str] = []

    with tempfile.TemporaryDirectory(prefix="mycelium-shard-75-") as temporary:
        work = Path(temporary)
        queries_path = work / "queries.json"
        queries_path.write_text(json.dumps(queries), encoding="utf-8")

        db = ShardedDB(
            work / "db",
            dim=DIM,
            shards=SHARDS,
            compact=True,
            compact_codec="packed-residual-e8",
            compact_bits=BASE_BITS,
            residual_bits=RESIDUAL_BITS,
        )
        db.put_many(keys, vectors, payloads)
        start = time.perf_counter()
        manifest = db.export_portable(work / "portable")
        export_ms = round((time.perf_counter() - start) * 1000, 2)

        snapshots = [
            load_portable(work / "portable" / entry["file"], apply_delta=False)
            for entry in manifest["shards"]
        ]
        python_matches = [merge_top(snapshots, query["vector"]) for query in queries]
        python_top = [[match.key for match in matches] for matches in python_matches]
        python_distances = [
            [match.distance for match in matches] for matches in python_matches
        ]
        live_top = [
            [match.key for match in db.search(query["vector"], k=TOP_K)]
            for query in queries
        ]
        recall_vs_live = float(
            np.mean(
                [
                    len(set(portable) & set(live)) / TOP_K
                    for portable, live in zip(python_top, live_top)
                ]
            )
        )
        self_distances = []
        for number in (0, 111):
            stored, _ = snapshots[db.shard_for(keys[number])].get(keys[number])
            self_distances.append(
                float(np.sum((np.asarray(stored) - vectors[number]) ** 2))
            )

        per_shard = []
        for entry in manifest["shards"]:
            path = work / "portable" / entry["file"]
            per_shard.append(
                {"id": entry["id"], "file": entry["file"], "python": read_shard(path)}
            )

        node_run = run_node(work / "portable" / "manifest.json", queries_path)
        if node_run.returncode != 0:
            raise RuntimeError(f"node probe failed: {node_run.stderr.strip()}")
        node = json.loads(node_run.stdout)
        for shard in per_shard:
            shard["node"] = node["shards"][shard["id"]]

        max_distance_delta = 0.0
        for python_ids, python_dist, node_entry in zip(
            python_top, python_distances, node["top_k"]
        ):
            checks.setdefault("top_k_ids_match", True)
            checks["top_k_ids_match"] &= python_ids == [hit["id"] for hit in node_entry["hits"]]
            for left, right in zip(python_dist, node_entry["hits"]):
                max_distance_delta = max(max_distance_delta, abs(left - right["distance"]))

        node_keys = [key for shard in node["shards"] for key in shard["keys"]]
        node_payloads = [item for shard in node["shards"] for item in shard["payloads"]]
        python_keys = [key for shard in per_shard for key in shard["python"]["keys"]]
        python_payloads = [
            item for shard in per_shard for item in shard["python"]["payloads"]
        ]

        checks.update(
            {
                "manifest_schema": manifest["schema"] == "mycelium-shard-portable@1",
                "manifest_spec_hash": manifest["spec_hash"]
                == ShardSpec.from_dict(manifest["spec"]).spec_hash(),
                "manifest_lane_is_7_plus_5": manifest["spec"]["dim"] == DIM
                and manifest["storage"].get("compact_bits") == BASE_BITS
                and manifest["storage"].get("residual_bits") == RESIDUAL_BITS
                and manifest["storage"].get("compact_codec") == "packed-residual-e8",
                "shard_count": manifest["shard_count"]
                == len(manifest["shards"])
                == SHARDS
                == node["shard_count"],
                "count": len(keys) == db.__len__() == node["count"] == sum(
                    shard["python"]["count"] for shard in per_shard
                ),
                "distribution_matches": [
                    entry["count"] for entry in manifest["shards"]
                ]
                == [shard["python"]["count"] for shard in per_shard]
                == [shard["count"] for shard in node["shards"]],
                "keys": sorted(node_keys) == sorted(python_keys) == db.keys(),
                "keys_ordered": node_keys == python_keys,
                "payloads": node_payloads == python_payloads,
                "keys_sha256": _sha256_json(node_keys) == _sha256_json(python_keys),
                "payloads_sha256": _sha256_json(node_payloads)
                == _sha256_json(python_payloads),
                "codec": all(
                    shard["python"]["codec"] == "packed-residual-e8" == shard["node"]["codec"]
                    for shard in per_shard
                ),
                "code_nbytes_101": all(
                    shard["python"]["code_nbytes"] == 101 == shard["node"]["code_nbytes"]
                    for shard in per_shard
                ),
                "checksum_sha256": all(
                    shard["node"]["checksum"] == "sha256" for shard in per_shard
                ),
                "file_sha256_matches_manifest": all(
                    shard["python"]["file_sha256"]
                    == shard["node"]["file_sha256"]
                    == shard["node"]["manifest_sha256"]
                    for shard in per_shard
                ),
                "codes_sha256": all(
                    shard["python"]["codes_sha256"] == shard["node"]["codes_sha256"]
                    for shard in per_shard
                ),
                "file_bytes": all(
                    shard["python"]["file_bytes"] == shard["node"]["file_bytes"]
                    for shard in per_shard
                ),
                "global_keys": node["count"] == len(db.keys()),
                "self_decode_distance": max(self_distances) < 0.05,
            }
        )
        checks["top_k_distance"] = max_distance_delta < 1e-4

        missing = work / "missing"
        shutil.copytree(work / "portable", missing)
        missing_shard = manifest["shards"][2]["file"]
        (missing / missing_shard).unlink()
        missing_run = run_node(missing / "manifest.json", queries_path)
        broken_missing = {
            "removed": missing_shard,
            "rejected": missing_run.returncode != 0,
            "error": missing_run.stderr.strip().splitlines()[-1] if missing_run.stderr else "",
            "python_per_shard_still_reads": read_shard(
                missing / manifest["shards"][0]["file"]
            )["count"]
            == manifest["shards"][0]["count"],
        }

        default_db = ShardedDB(
            work / "db65",
            dim=DIM,
            shards=SHARDS,
            compact=True,
            compact_codec="packed-residual-e8",
            compact_bits=6,
            residual_bits=RESIDUAL_BITS,
        )
        default_db.put_many(keys, vectors, payloads)
        default_manifest = default_db.export_portable(work / "portable65")
        wrong_lane = work / "wrong-lane"
        shutil.copytree(work / "portable", wrong_lane)
        swapped = default_manifest["shards"][2]
        shutil.copyfile(work / "portable65" / swapped["file"], wrong_lane / swapped["file"])
        swapped_manifest = json.loads(
            (wrong_lane / "manifest.json").read_text(encoding="utf-8")
        )
        swapped_manifest["shards"][2].update(
            {
                "sha256": _sha256_file(wrong_lane / swapped["file"]),
                "codec": swapped["codec"],
                "code_nbytes": swapped["code_nbytes"],
            }
        )
        (wrong_lane / "manifest.json").write_text(
            json.dumps(swapped_manifest, indent=2) + "\n", encoding="utf-8"
        )
        wrong_run = run_node(wrong_lane / "manifest.json", queries_path)
        broken_wrong_lane = {
            "swapped": swapped["file"],
            "declared_codec": swapped["codec"],
            "declared_code_nbytes": swapped["code_nbytes"],
            "rejected": wrong_run.returncode != 0,
            "error": wrong_run.stderr.strip().splitlines()[0] if wrong_run.stderr else "",
        }
        if wrong_run.returncode == 0:
            wrong = json.loads(wrong_run.stdout)
            recalled = sum(
                len(set(python) & set(mixed)) / TOP_K
                for python, mixed in zip(python_top, wrong["top_k_ids"])
            ) / len(python_top)
            broken_wrong_lane.update(
                {
                    "loaded": True,
                    "codecs_seen": sorted({shard["codec"] for shard in wrong["shards"]}),
                    "code_nbytes_seen": sorted(
                        {shard["code_nbytes"] for shard in wrong["shards"]}
                    ),
                    "recall_at_10": round(float(recalled), 4),
                }
            )
            notes.append(
                "Node accepted a shard set that mixes a 6+5 shard into a 7+5 manifest; "
                "per-shard codec and manifest lane metadata are not cross-checked."
            )
        checks["mixed_lane_rejected"] = broken_wrong_lane["rejected"]

        portable_files = sorted((work / "portable").glob("*.mycs"))
        report = {
            "schema": "mycelium-shard-75-parity@1",
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "agent": "mycelium-vant-bridge",
            "contract": "shard",
            "lane": LANE,
            "base_bits": BASE_BITS,
            "residual_bits": RESIDUAL_BITS,
            "dim": DIM,
            "shards": SHARDS,
            "vectors": len(keys),
            "top_k": TOP_K,
            "seed": SEED,
            "manifest": {
                "schema": manifest["schema"],
                "spec_hash": manifest["spec_hash"],
                "storage": manifest["storage"],
            },
            "distribution": [entry["count"] for entry in manifest["shards"]],
            "portable_bytes": sum(path.stat().st_size for path in portable_files),
            "export_ms": export_ms,
            "python": {
                "count": len(db.keys()),
                "dim": db.dim,
                "shard_count": db.spec.shards,
                "codec": per_shard[0]["python"]["codec"],
                "code_nbytes": per_shard[0]["python"]["code_nbytes"],
                "top_k_ids": python_top,
                "live_top_k_ids": live_top,
                "recall_vs_live": round(recall_vs_live, 4),
                "max_self_distance": round(max(self_distances), 9),
                "keys_sha256": _sha256_json(python_keys),
                "payloads_sha256": _sha256_json(python_payloads),
            },
            "node": {
                "count": node["count"],
                "dim": node["dim"],
                "shard_count": node["shard_count"],
                "codec": node["shards"][0]["codec"],
                "code_nbytes": node["shards"][0]["code_nbytes"],
                "load_ms": node["load_ms"],
                "search_ms": node["search_ms"],
                "top_k_ids": node["top_k_ids"],
                "keys_sha256": _sha256_json(node_keys),
                "payloads_sha256": _sha256_json(node_payloads),
            },
            "per_shard": [
                {
                    "id": shard["id"],
                    "file": shard["file"],
                    "python": {
                        field: shard["python"][field]
                        for field in (
                            "count",
                            "codec",
                            "base_bits",
                            "residual_bits",
                            "code_nbytes",
                            "file_bytes",
                            "file_sha256",
                            "codes_sha256",
                            "keys_sha256",
                            "payloads_sha256",
                        )
                    },
                    "node": {
                        field: shard["node"][field]
                        for field in shard["node"]
                        if field not in ("keys", "payloads")
                    },
                }
                for shard in per_shard
            ],
            "match": {
                "top_k_ids": checks["top_k_ids_match"],
                "top_k_max_distance_delta": round(max_distance_delta, 9),
                "count": checks["count"],
                "keys": checks["keys"],
                "checksum": checks["file_sha256_matches_manifest"],
                "codec": checks["codec"],
                "code_nbytes": checks["code_nbytes_101"],
            },
            "checks": checks,
            "broken": {
                "missing_shard": broken_missing,
                "wrong_lane": broken_wrong_lane,
            },
            "notes": notes,
            "limits": [
                "Synthetic clustered fixture, one seed (49); not real embeddings.",
                "Python has no portable-shard manifest reader; per-shard reads are "
                "VERIFIED with load_portable and the manifest checks are computed here.",
                "Node does not write the 7+5 lane; this probe is read/fanout only.",
            ],
        }
        report["verdict"] = (
            "parity"
            if all(checks.values())
            and broken_missing["rejected"]
            and broken_wrong_lane["rejected"]
            else "drift"
        )
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))

        assert report["verdict"] == "parity"
        assert not [name for name, ok in checks.items() if not ok]
        assert broken_missing["rejected"]
        assert "missing shard" in broken_missing["error"].lower()
        assert broken_wrong_lane["rejected"]
        assert "lane mismatch" in broken_wrong_lane["error"].lower()


if __name__ == "__main__":
    main()
