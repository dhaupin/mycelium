"""Paired benchmark for filtered transaction scans (T459-PERF-3A8K7).

Parent mode alternates baseline and candidate worker processes over paired
rounds. Worker mode builds one deterministic corpus per mode and times:

- ``direct``: a 50,000-row MyceliumDB with a loaded payload index and a
  transaction overlay, timing internal reference scans for range, equality,
  large-page, and unfiltered pages.
- ``sql``: a 50,000-row embedded SQL table with a payload index, timing filtered
  SELECTs while a transaction is open (stage one update and one delete).

Every case returns a SHA-256 digest over keys and selected row values so the
baseline and candidate answers must agree.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_BASELINE = ROOT.parent / "base-t459"
DEFAULT_CANDIDATE = ROOT
ROWS = 50_000
DIRECT_TRIALS = 3
SQL_TRIALS = 3
ROUNDS = 5


def _digest_rows(items) -> str:
    digest = hashlib.sha256()
    for item in items:
        digest.update(item.key.encode("utf-8"))
        digest.update(b"\0")
        digest.update(
            json.dumps(item.payload, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
        )
        digest.update(b"\0")
        if item.vector is not None:
            digest.update(json.dumps(item.vector.tolist()).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _timed(function, trials: int):
    function()
    samples = []
    result = None
    for _ in range(trials):
        started = time.process_time()
        result = function()
        samples.append((time.process_time() - started) * 1000.0)
    return round(statistics.median(samples), 4), result


def _direct_worker(rows: int, trials: int) -> dict:
    import numpy as np

    from mycelium import MyceliumDB

    root = pathlib.Path(tempfile.mkdtemp(prefix="mycelium-t459-direct-"))
    try:
        db = MyceliumDB.open(
            root / "tx.npz",
            dim=8,
            index="flat",
            compact=False,
            auto_flush=False,
            log=False,
            fsync=False,
        )
        keys = [f"k{index:05d}" for index in range(rows)]
        vectors = np.zeros((rows, 8), dtype=np.float64)
        vectors[:, 0] = np.arange(rows, dtype=np.float64) * 0.25
        payloads = [
            {"tenant": f"t{index % 20}", "n": index % 1000, "s": f"s{index % 97:02d}"}
            for index in range(rows)
        ]
        db.put_many(keys, vectors, payloads)
        db.build_payload_index()
        tx = db.transaction()
        tx.put(
            keys[3],
            [9.0] * 8,
            {"tenant": "t7", "n": 7, "s": "staged"},
        )
        tx.delete(keys[4])
        tx.put(
            "zzz",
            [0.0] * 8,
            {"tenant": "t7", "n": 999, "s": "new"},
        )
        cases = {
            "filtered_range_limit5": lambda: tx._scan_ref_page(
                where={"n": {"$gte": 500, "$lt": 900}}, limit=5
            ),
            "filtered_range_limit100_vectors": lambda: tx._scan_ref_page(
                where={"n": {"$gte": 500, "$lt": 900}},
                limit=100,
                include_vectors=True,
            ),
            "filtered_equality_limit10": lambda: tx._scan_ref_page(
                where={"tenant": "t7"}, limit=10
            ),
            "filtered_n_lt500_limit1000": lambda: tx._scan_ref_page(
                where={"n": {"$lt": 500}}, limit=1000
            ),
            "unfiltered_page_limit5": lambda: tx._scan_ref_page(limit=5),
        }
        timings = {}
        digests = {}
        for name, function in cases.items():
            elapsed, page = _timed(function, trials)
            timings[name] = elapsed
            digests[name] = _digest_rows(page.items)
        tx.rollback()
        db.close()
        return {"timings": timings, "digests": digests}
    finally:
        import shutil

        shutil.rmtree(root, ignore_errors=True)


def _sql_worker(rows: int, trials: int) -> dict:
    from mycelium_ext.connectors import get_connector

    root = pathlib.Path(tempfile.mkdtemp(prefix="mycelium-t459-sql-"))
    try:
        session = get_connector("embedded").connect(root / "sql.npz", dim=8)
        try:
            session.execute(
                "CREATE TABLE docs (id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, "
                "n INTEGER NOT NULL, s TEXT NOT NULL)"
            )
            session.execute("CREATE INDEX docs_n_idx ON docs (n)")
            for start in range(0, rows, 1000):
                values = ", ".join(
                    f"({index}, 't{index % 20}', {index % 1000}, 's{index % 97:02d}')"
                    for index in range(start, min(start + 1000, rows))
                )
                session.execute(
                    "INSERT INTO docs (id, tenant, n, s) VALUES " + values
                )
            session.execute("BEGIN")
            session.execute(
                "UPDATE docs SET s = 'staged' WHERE id = 3"
            )
            session.execute("DELETE FROM docs WHERE id = 4")
            session.execute(
                "INSERT INTO docs (id, tenant, n, s) VALUES (999999, 't7', 999, 'new')"
            )
            cases = {
                "sql_range": "SELECT id, n, s FROM docs "
                "WHERE n >= 500 AND n < 900 LIMIT 100",
                "sql_equality": "SELECT id, n, s FROM docs "
                "WHERE tenant = 't7' LIMIT 100",
                "sql_lt500": "SELECT id, n, s FROM docs "
                "WHERE n < 500",
            }
            timings = {}
            digests = {}
            for name, sql in cases.items():
                elapsed, result = _timed(lambda sql=sql: session.query(sql), trials)
                timings[name] = elapsed
                digests[name] = hashlib.sha256(
                    repr(result.rows).encode("utf-8")
                ).hexdigest()
            session.execute("ROLLBACK")
        finally:
            session.close()
        return {"timings": timings, "digests": digests}
    finally:
        import shutil

        shutil.rmtree(root, ignore_errors=True)


def _worker(mode: str, rows: int) -> dict:
    trials = DIRECT_TRIALS if mode == "direct" else SQL_TRIALS
    if mode == "direct":
        return _direct_worker(rows, trials)
    return _sql_worker(rows, trials)


def _run_worker(tree: pathlib.Path, mode: str, rows: int) -> dict:
    import os

    env = os.environ.copy()
    env["PYTHONPATH"] = f"{tree}:{tree.parent / '.pydeps'}"
    completed = subprocess.run(
        [
            sys.executable,
            str(pathlib.Path(__file__).resolve()),
            "--worker",
            mode,
            "--rows",
            str(rows),
        ],
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=240,
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


def _paired(baseline: pathlib.Path, candidate: pathlib.Path, mode: str, rows: int, rounds: int) -> dict:
    records = []
    for round_index in range(rounds):
        order = (
            (("baseline", baseline), ("candidate", candidate))
            if round_index % 2 == 0
            else (("candidate", candidate), ("baseline", baseline))
        )
        record = {"round": round_index}
        for label, tree in order:
            record[label] = _run_worker(tree, mode, rows)
        records.append(record)
    names = sorted(records[0]["baseline"]["timings"])
    summary = {}
    for name in names:
        base_values = [record["baseline"]["timings"][name] for record in records]
        cand_values = [record["candidate"]["timings"][name] for record in records]
        base_median = statistics.median(base_values)
        cand_median = statistics.median(cand_values)
        overlap = max(min(base_values), min(cand_values)) <= min(
            max(base_values), max(cand_values)
        )
        summary[name] = {
            "baseline_samples": base_values,
            "candidate_samples": cand_values,
            "baseline_median": round(base_median, 4),
            "candidate_median": round(cand_median, 4),
            "speedup": round(base_median / cand_median, 3)
            if cand_median
            else None,
            "baseline_range": [min(base_values), max(base_values)],
            "candidate_range": [min(cand_values), max(cand_values)],
            "ranges_overlap": bool(overlap),
        }
    digests = {}
    all_match = True
    for name in names:
        base_digests = {record["baseline"]["digests"][name] for record in records}
        cand_digests = {record["candidate"]["digests"][name] for record in records}
        match = base_digests == cand_digests
        all_match = all_match and match
        digests[name] = {
            "baseline": sorted(base_digests),
            "candidate": sorted(cand_digests),
            "match": bool(match),
        }
    return {
        "mode": mode,
        "rows": rows,
        "rounds": rounds,
        "records": records,
        "summary": summary,
        "digests": digests,
        "digest_match": bool(all_match),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", choices=("direct", "sql"), default=None)
    parser.add_argument("--rows", type=int, default=ROWS)
    parser.add_argument("--rounds", type=int, default=ROUNDS)
    parser.add_argument("--baseline", type=pathlib.Path, default=DEFAULT_BASELINE)
    parser.add_argument("--candidate", type=pathlib.Path, default=DEFAULT_CANDIDATE)
    parser.add_argument("--out", type=pathlib.Path, default=None)
    args = parser.parse_args()
    if args.worker is not None:
        print(json.dumps(_worker(args.worker, args.rows), sort_keys=True))
        return 0
    report = {
        "schema": "mycelium-transaction-scan-speed@1",
        "rows": args.rows,
        "rounds": args.rounds,
        "direct": _paired(
            args.baseline.resolve(),
            args.candidate.resolve(),
            "direct",
            args.rows,
            args.rounds,
        ),
        "sql": _paired(
            args.baseline.resolve(),
            args.candidate.resolve(),
            "sql",
            args.rows,
            args.rounds,
        ),
    }
    text = json.dumps(report, indent=2, sort_keys=True)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
