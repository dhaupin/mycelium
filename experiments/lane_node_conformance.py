"""T42a: prove Node reads the 7+5 E8 lane, not just 6+5.

Run: python -m experiments.lane_node_conformance
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

from mycelium.db import MyceliumDB
from mycelium.portable import read_manifest

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/lane_node_conformance.json"
SNAPSHOT_JS = ROOT / "integrations/vant/lib/mycelium-snapshot.js"
DIM = 64
COUNT = 256
BASE_BITS = 7
RESIDUAL_BITS = 5


def main() -> None:
    rng = np.random.default_rng(42)
    vectors = rng.normal(size=(COUNT, DIM))
    keys = [f"node-{index:03d}" for index in range(COUNT)]
    payloads = [{"i": index} for index in range(COUNT)]
    with tempfile.TemporaryDirectory(prefix="mycelium-node-75-") as temporary:
        work = Path(temporary)
        db_path = work / "lane.npz"
        portable = work / "lane.mycs"
        query_path = work / "query.json"
        query_path.write_text(json.dumps(vectors[0].tolist()))
        db = MyceliumDB.open(
            db_path,
            dim=DIM,
            compact=True,
            compact_codec="packed-residual-e8",
            compact_bits=BASE_BITS,
            residual_bits=RESIDUAL_BITS,
            auto_flush=False,
        )
        db.put_many(keys, vectors, payloads)
        export = db.export_portable(portable)
        manifest = read_manifest(portable)
        python_top = db.search(vectors[0], k=1)[0].key
        db.close()
        node_script = """
const fs = require('fs');
const { MyceliumSnapshot } = require(process.argv[1]);
(async () => {
  const query = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
  const started = Date.now();
  const snapshot = await MyceliumSnapshot.load(process.argv[2]);
  const hits = snapshot.search(query, 1);
  console.log(JSON.stringify({
    codec: snapshot.codec,
    count: snapshot.count,
    code_nbytes: snapshot.codeNbytes,
    checksum: snapshot.checksum,
    load_ms: Date.now() - started,
    top: hits[0] ? hits[0].id : null
  }));
})();
"""
        started = time.perf_counter()
        node = subprocess.run(
            ["node", "-e", node_script, str(SNAPSHOT_JS), str(portable), str(query_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        node_result = json.loads(node.stdout)
        report = {
            "schema": "mycelium-lane-node-conformance@1",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "lane": "e8.v1.d64.b8.q7.r5",
            "base_bits": BASE_BITS,
            "residual_bits": RESIDUAL_BITS,
            "dim": DIM,
            "count": COUNT,
            "code_nbytes": manifest["code_nbytes"],
            "file_mb": export["file_mb"],
            "python_top": python_top,
            "node": node_result,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
            "node_top_matches": node_result["top"] == python_top,
            "node_reads_7_5": node_result["code_nbytes"] == manifest["code_nbytes"] == 101,
        }
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
