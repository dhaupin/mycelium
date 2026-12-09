"""T25: end-to-end vertical slice of the database.

Open a DB, batch put, get, search, make unsaved changes, reopen through WAL
replay, flush, export MYCS3, and read it in Node.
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
REPORT = ROOT / "labs/data/vertical_slice_report.json"
SNAPSHOT_JS = ROOT / "integrations/vant/lib/mycelium-snapshot.js"
DIM = 64
INITIAL = 500
ADDED = 25
DELETED = 10


def elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


def main() -> None:
    rng = np.random.default_rng(25)
    initial_vectors = rng.normal(size=(INITIAL, DIM))
    added_vectors = rng.normal(size=(ADDED, DIM))
    initial_keys = [f"doc-{index:03d}" for index in range(INITIAL)]
    added_keys = [f"doc-{index:03d}" for index in range(INITIAL, INITIAL + ADDED)]
    payloads = [{"i": index} for index in range(INITIAL)]

    with tempfile.TemporaryDirectory(prefix="mycelium-vslice-") as temporary:
        work = Path(temporary)
        db_path = work / "db.npz"
        portable = work / "db.mycs"
        query_path = work / "query.json"

        db = MyceliumDB.open(
            db_path, dim=DIM, compact=True, auto_flush=False, fsync=True
        )
        start = time.perf_counter()
        db.put_many(initial_keys, initial_vectors, payloads)
        put_batch_ms = elapsed_ms(start)

        exact_vector, exact_payload = db.get("doc-000")
        get_exact = bool(
            np.array_equal(exact_vector, initial_vectors[0])
            and exact_payload == {"i": 0}
        )

        search_start = time.perf_counter()
        for index in range(20):
            db.search(initial_vectors[index * 7], k=3)
        search_ms_avg = round(elapsed_ms(search_start) / 20, 3)

        get_start = time.perf_counter()
        for index in range(10):
            db.get(f"doc-{index:03d}")
        get_ms_avg = round(elapsed_ms(get_start) / 10, 3)

        flush_start = time.perf_counter()
        db.flush()
        flush_ms = elapsed_ms(flush_start)

        put_start = time.perf_counter()
        for key, vector in zip(added_keys, added_vectors):
            db.put(key, vector, {"i": int(key.split("-")[1])})
        put_one_ms = round(elapsed_ms(put_start) / ADDED, 3)

        deleted_keys = initial_keys[:DELETED]
        delete_start = time.perf_counter()
        for key in deleted_keys:
            db.delete(key)
        delete_ms = elapsed_ms(delete_start)

        wal_path = Path(f"{db_path}.wal")
        wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0

        db.close()
        reopen_start = time.perf_counter()
        reopened = MyceliumDB.open(db_path)
        reopen_ms = elapsed_ms(reopen_start)

        count_after_replay = len(reopened)
        get_payload = reopened.get(added_keys[0])[1] == {"i": INITIAL}
        try:
            reopened.get(deleted_keys[0])
            deleted_get_raises = False
        except KeyError:
            deleted_get_raises = True

        search_start = time.perf_counter()
        hits = reopened.search(added_vectors[0], k=3)
        replay_search_ms = elapsed_ms(search_start)
        search_self_hit = bool(hits and hits[0].key == added_keys[0])

        flush_start = time.perf_counter()
        reopened.flush()
        replay_flush_ms = elapsed_ms(flush_start)

        export_start = time.perf_counter()
        export_stats = reopened.export_portable(portable)
        export_ms = elapsed_ms(export_start)
        manifest = read_manifest(portable)

        query_path.write_text(json.dumps(added_vectors[0].tolist()))
        node_script = """
const fs = require('fs');
const { MyceliumSnapshot } = require(process.argv[1]);
(async () => {
  const started = Date.now();
  const snapshot = await MyceliumSnapshot.load(process.argv[2]);
  const loadMs = Date.now() - started;
  const query = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
  const searchStarted = Date.now();
  const hits = snapshot.search(query, 3);
  console.log(JSON.stringify({
    count: snapshot.count,
    checksum: snapshot.checksum,
    load_ms: loadMs,
    search_ms: Date.now() - searchStarted,
    top: hits[0] || null
  }));
})();
"""
        node = subprocess.run(
            ["node", "-e", node_script, str(SNAPSHOT_JS), str(portable), str(query_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        node_result = json.loads(node.stdout)
        node_top_ok = bool(
            node_result["top"] and node_result["top"]["id"] == added_keys[0]
        )

        report = {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "dim": DIM,
            "initial_count": INITIAL,
            "added_unsaved": ADDED,
            "deleted_unsaved": DELETED,
            "count_after_replay": count_after_replay,
            "wal_bytes_before_reopen": wal_bytes,
            "get_exact_before_flush": get_exact,
            "get_payload_after_replay": get_payload,
            "deleted_get_raises": deleted_get_raises,
            "search_self_hit": search_self_hit,
            "put_batch_ms": put_batch_ms,
            "put_one_ms": put_one_ms,
            "delete_ms": delete_ms,
            "get_ms_avg": get_ms_avg,
            "search_ms_avg": search_ms_avg,
            "replay_search_ms": replay_search_ms,
            "flush_ms": flush_ms,
            "reopen_ms": reopen_ms,
            "replay_flush_ms": replay_flush_ms,
            "export_ms": export_ms,
            "portable_mb": export_stats["file_mb"],
            "manifest_count": manifest["count"],
            "node_count": node_result["count"],
            "node_checksum": node_result["checksum"],
            "node_load_ms": node_result["load_ms"],
            "node_search_ms": node_result["search_ms"],
            "node_top_id": node_result["top"]["id"] if node_result["top"] else None,
            "node_top_ok": node_top_ok,
        }
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))

        assert exact_vector.shape == (DIM,)
        assert get_exact
        assert count_after_replay == INITIAL + ADDED - DELETED
        assert get_payload
        assert deleted_get_raises
        assert search_self_hit
        assert manifest["count"] == count_after_replay
        assert node_result["count"] == count_after_replay
        assert node_result["checksum"] == "sha256"
        reopened.close()
        assert node_top_ok


if __name__ == "__main__":
    main()
