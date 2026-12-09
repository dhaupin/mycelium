"""T26: create E8 and D4 databases, export both, and read both by lane."""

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
REPORT = ROOT / "labs/data/lane_report.json"
SNAPSHOT_JS = ROOT / "integrations/vant/lib/mycelium-snapshot.js"
DIM = 64
COUNT = 256


def main() -> None:
    rng = np.random.default_rng(26)
    vectors = rng.normal(size=(COUNT, DIM))
    keys = [f"lane-{index:03d}" for index in range(COUNT)]
    payloads = [{"i": index} for index in range(COUNT)]

    with tempfile.TemporaryDirectory(prefix="mycelium-lanes-") as temporary:
        work = Path(temporary)
        query_path = work / "query.json"
        query_path.write_text(json.dumps(vectors[0].tolist()))
        lanes = {}
        for name, codec in (("e8", "packed-residual-e8"), ("d4", "packed-d4")):
            db_path = work / f"{name}.npz"
            output = work / f"{name}.mycs"
            db = MyceliumDB.open(
                db_path,
                dim=DIM,
                compact=True,
                compact_codec=codec,
                auto_flush=False,
            )
            start = time.perf_counter()
            db.put_many(keys, vectors, payloads)
            export = db.export_portable(output)
            elapsed = round((time.perf_counter() - start) * 1000, 2)
            manifest = read_manifest(output)
            db.close()
            reopened = MyceliumDB.open(db_path)
            top = reopened.search(vectors[0], k=1)[0]
            reopened.close()
            lanes[name] = {
                "codec": manifest["codec"],
                "code_nbytes": manifest["code_nbytes"],
                "file_mb": export["file_mb"],
                "build_export_ms": elapsed,
                "python_top": top.key,
            }

        node_script = """
const fs = require('fs');
const { MyceliumSnapshot } = require(process.argv[1]);
(async () => {
  const query = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
  const out = {};
  for (const name of ['e8', 'd4']) {
    const started = Date.now();
    const snapshot = await MyceliumSnapshot.load(process.argv[2] + '/' + name + '.mycs');
    const loadMs = Date.now() - started;
    const searchStarted = Date.now();
    const hits = snapshot.search(query, 1);
    out[name] = {
      codec: snapshot.codec,
      count: snapshot.count,
      checksum: snapshot.checksum,
      load_ms: loadMs,
      search_ms: Date.now() - searchStarted,
      top: hits[0] ? hits[0].id : null
    };
  }
  console.log(JSON.stringify(out));
})();
"""
        node = subprocess.run(
            [
                "node",
                "-e",
                node_script,
                str(SNAPSHOT_JS),
                str(work),
                str(query_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        node_result = json.loads(node.stdout)
        for name in ("e8", "d4"):
            lanes[name].update(
                {
                    "node_codec": node_result[name]["codec"],
                    "node_checksum": node_result[name]["checksum"],
                    "node_load_ms": node_result[name]["load_ms"],
                    "node_search_ms": node_result[name]["search_ms"],
                    "node_top": node_result[name]["top"],
                }
            )

        unknown_rejected = False
        try:
            MyceliumDB.open(
                work / "unknown.npz",
                dim=DIM,
                compact=True,
                compact_codec="packed-unknown",
            )
        except ValueError:
            unknown_rejected = True

        report = {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "dim": DIM,
            "count": COUNT,
            "lanes": lanes,
            "unknown_codec_rejected": unknown_rejected,
            "node_tops_ok": all(
                lanes[name]["python_top"] == "lane-000"
                and lanes[name]["node_top"] == "lane-000"
                for name in ("e8", "d4")
            ),
        }
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))

        assert report["unknown_codec_rejected"]
        assert lanes["e8"]["codec"] == "packed-residual-e8"
        assert lanes["d4"]["codec"] == "packed-d4"
        assert lanes["e8"]["node_codec"] == "packed-residual-e8"
        assert lanes["d4"]["node_codec"] == "packed-d4"
        assert report["node_tops_ok"]


if __name__ == "__main__":
    main()
