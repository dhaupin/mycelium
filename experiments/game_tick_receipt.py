"""G10: the world-ledger tick receipt.

Commits 1,000 ticks at 10 Hz and at 20 Hz through ``World.record_tick`` (one
``write_batch`` frame per tick), records the per-tick commit latency, the bytes
per tick, the ledger verification, a full replay and a checkpoint restore.

    python -m experiments.game_tick_receipt --out labs/data/game_tick_receipt.json

``--no-sleep`` skips the wall-clock cadence (CI); the committed receipt uses it.
"""

import argparse
import json
import shutil
import statistics
import tempfile
import time
from pathlib import Path

from mycelium import MyceliumDB, World, digest

SCHEMA = "mycelium-game-tick-receipt@1"
DIM = 8
RATES = (10, 20)


class Hero:
    """A non-trivial handler: position, gold and an inventory."""

    def __init__(self):
        self.x = 0
        self.gold = 100
        self.inventory = []

    def apply(self, index, actions):
        for action in actions:
            op = action["op"]
            args = action.get("args", {})
            if op == "move":
                self.x += int(args.get("dx", 1))
            elif op == "buy":
                self.inventory.append(args["item"])
                self.gold -= int(args.get("cost", 1))
            elif op == "sell":
                self.inventory.remove(args["item"])
                self.gold += int(args.get("cost", 1))
        return digest({"x": self.x, "gold": self.gold, "inventory": self.inventory})


def _actions(index, hero):
    if index % 5 == 0:
        return [{"actor": "hero", "op": "buy", "args": {"item": "potion-%d" % index, "cost": 2}}]
    if index % 3 == 0 and hero.inventory:
        return [{"actor": "hero", "op": "sell", "args": {"item": hero.inventory[0], "cost": 2}}]
    return [{"actor": "hero", "op": "move", "args": {"dx": 1}}]


def _size(db_path):
    total = 0
    for suffix in ("", ".wal"):
        path = Path(str(db_path) + suffix)
        if path.exists():
            total += path.stat().st_size
    return total


def _percentile(values, fraction):
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


def run_rate(root, hz, ticks, sleep):
    path = root / ("tick-%d.npz" % hz)
    db = MyceliumDB.open(
        path, dim=DIM, compact=True, auto_flush=False, log=False, fsync=False
    )
    try:
        world = World.create(db, "receipt", seed=11, tick_rate=hz)
        hero = Hero()
        latencies = []
        started = time.perf_counter()
        for index in range(ticks):
            actions = _actions(index, hero)
            state_hash = hero.apply(index, actions)
            begin = time.perf_counter_ns()
            world.record_tick(index, state_hash, actions)
            latencies.append((time.perf_counter_ns() - begin) / 1e6)
            if sleep:
                target = started + (index + 1) / float(hz)
                remaining = target - time.perf_counter()
                if remaining > 0:
                    time.sleep(remaining)
        elapsed = time.perf_counter() - started
        db.flush()
        bytes_per_tick = _size(path) / float(ticks)
        verify = world.verify()
        replay = world.replay(Hero().apply)
        checkpoint_path = root / ("checkpoint-%d.mycs" % hz)
        begin = time.perf_counter_ns()
        manifest = world.checkpoint(checkpoint_path)
        checkpoint_ms = (time.perf_counter_ns() - begin) / 1e6
        begin = time.perf_counter_ns()
        restored = World.restore(checkpoint_path, "receipt")
        restore_ms = (time.perf_counter_ns() - begin) / 1e6
        restored_ok = restored.verify()["ok"]
        restored.db.close()
        return {
            "hz": hz,
            "budget_ms": 1000.0 / hz,
            "ticks": ticks,
            "wall_s": round(elapsed, 3),
            "p50_ms": round(_percentile(latencies, 0.50), 4),
            "p95_ms": round(_percentile(latencies, 0.95), 4),
            "p99_ms": round(_percentile(latencies, 0.99), 4),
            "max_ms": round(max(latencies), 4),
            "mean_ms": round(statistics.fmean(latencies), 4),
            "bytes_per_tick": round(bytes_per_tick, 1),
            "verify": verify,
            "replay": replay,
            "checkpoint": {
                "tick": manifest["tick"],
                "hash": manifest["hash"],
                "bytes": Path(checkpoint_path).stat().st_size,
                "write_ms": round(checkpoint_ms, 3),
                "restore_ms": round(restore_ms, 3),
                "restored_verifies": restored_ok,
            },
        }
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticks", type=int, default=1000)
    parser.add_argument("--out", default="")
    parser.add_argument("--no-sleep", action="store_true", help="skip the wall-clock cadence")
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix="mycelium-tick-receipt-"))
    try:
        rates = [
            run_rate(root, hz, args.ticks, sleep=not args.no_sleep) for hz in RATES
        ]
    finally:
        shutil.rmtree(root, ignore_errors=True)
    ok = all(
        rate["verify"]["ok"]
        and rate["replay"]["verified"]
        and rate["checkpoint"]["restored_verifies"]
        and rate["p99_ms"] < rate["budget_ms"]
        for rate in rates
    )
    receipt = {
        "schema": SCHEMA,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "ticks": args.ticks,
        "cadence": "wall-clock" if not args.no_sleep else "none",
        "rates": rates,
        "ok": ok,
    }
    text = json.dumps(receipt, indent=2, sort_keys=False)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n")
    print(text)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
