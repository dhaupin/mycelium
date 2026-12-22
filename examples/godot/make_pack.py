#!/usr/bin/env python3
"""Build the G7 demo pack: a world ledger exported as a MYCS4 snapshot."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mycelium import MyceliumDB, World, digest  # noqa: E402


def build(out, ticks=300, world="synmergia", seed=7, dim=8):
    out = Path(out)
    for stale in out.parent.glob(out.stem + ".npz*"):
        stale.unlink()
    db = MyceliumDB.open(
        out.with_suffix(".npz"),
        dim=dim,
        compact=True,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    ledger = World.create(db, world, seed=seed)
    state = {"position": [0, 0, 0], "gold": 50, "inventory": []}
    for index in range(ticks):
        state["position"][0] += 1
        if index % 7 == 0:
            state["inventory"].append("orb-%d" % index)
        ledger.record_tick(
            index,
            digest(state),
            [{"actor": "hero", "op": "move", "args": {"dx": 1}}],
        )
    db.flush()
    manifest = ledger.checkpoint(out, format="mycs4")
    db.close()
    return out, manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="snapshot.mycs")
    parser.add_argument("--ticks", type=int, default=300)
    parser.add_argument("--world", default="synmergia")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    out, manifest = build(args.out, args.ticks, args.world, args.seed)
    print("wrote %s (%d bytes, head tick %s)" % (out, out.stat().st_size, manifest["tick"]))


if __name__ == "__main__":
    main()
