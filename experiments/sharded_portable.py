"""T38: export local shards as portable MYCS3 and fan out in Node."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

from mycelium.store.sharding import ShardedDB

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/shard_portable_report.json"
NODE_SCRIPT = ROOT / "integrations/vant/demo/sharded-portable.js"


def build_dataset(n=512, dim=64, clusters=12, seed=38):
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(clusters, dim))
    labels = rng.integers(0, clusters, size=n)
    vectors = centers[labels] + 0.3 * rng.normal(size=(n, dim))
    return [f"doc-{number:04d}" for number in range(n)], vectors


def main() -> None:
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("node is required for the T38 portable fanout check")
    keys, vectors = build_dataset()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        db = ShardedDB(root / "db", dim=vectors.shape[1], shards=4, compact=True)
        db.put_many(keys, vectors)
        start = time.perf_counter()
        manifest = db.export_portable(root / "portable")
        export_ms = (time.perf_counter() - start) * 1000

        queries = vectors[:24]
        query_path = root / "queries.json"
        query_path.write_text(json.dumps(queries.tolist()), encoding="utf-8")
        start = time.perf_counter()
        result = subprocess.run(
            [
                node,
                str(NODE_SCRIPT),
                "--manifest",
                str(root / "portable" / "manifest.json"),
                "--queries",
                str(query_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        node_total_ms = (time.perf_counter() - start) * 1000
        node_result = json.loads(result.stdout)

        start = time.perf_counter()
        python_results = [
            [match.key for match in db.search(query, k=10)] for query in queries
        ]
        python_search_ms = (time.perf_counter() - start) * 1000
        node_results = node_result["results"]
        recall = float(
            np.mean(
                [
                    len(set(node) & set(python)) / 10
                    for node, python in zip(node_results, python_results)
                ]
            )
        )
        top1_match = all(node[0] == python[0] for node, python in zip(node_results, python_results))
        files = list((root / "portable").glob("*.mycs"))
        size_mb = sum(path.stat().st_size for path in files) / (1024 * 1024)
        report = {
            "schema": "mycelium-shard-portable-report@1",
            "shards": manifest["shard_count"],
            "dim": manifest["dim"],
            "vectors": len(keys),
            "distribution": [entry["count"] for entry in manifest["shards"]],
            "code_nbytes": manifest["shards"][0]["code_nbytes"],
            "export_ms": round(export_ms, 2),
            "node_load_ms": node_result["load_ms"],
            "node_search_ms": node_result["search_ms"],
            "node_total_ms": round(node_total_ms, 2),
            "python_search_ms": round(python_search_ms, 3),
            "recall_at_10": round(recall, 4),
            "top1_match": top1_match,
            "keys_match": node_results == python_results,
            "portable_mb": round(size_mb, 4),
            "files": [path.name for path in sorted(files)],
            "spec_hash": manifest["spec_hash"],
        }
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
