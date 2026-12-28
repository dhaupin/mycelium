---
permalink: package
layout: default
title: "Package vertical slice"
description: "The package is the product: the clean MyceliumDB, MyceliumKV, LaneSpec, and SearchSpec surface must stay small."
---

# Package vertical slice

The package is the product. The lane frontier, browser lab, and community votes
are research inputs; they do not excuse a slow, bloated, or awkward final
dependency in someone else's project.

## Quality bar

Every release must keep this path fast and clean:

```python
from mycelium import MyceliumDB

with MyceliumDB.open("demo.npz", dim=64, compact=True, auto_flush=False) as db:
    db.put_many(keys, vectors, payloads)
    hits = db.search(query, k=10)
    db.export_portable("demo.mycs")
```

Rules:

- `import mycelium` pulls no `experiments`, `web`, `functions`, `mycelium_ext`,
  or optional `plot`/`experiments`/`graph`/`forage` dependencies.
- `MyceliumDB`, `MyceliumKV`, `Collection`, `LaneSpec`, and `SearchSpec` are
  the core public surface; research helpers stay in `experiments/`. See
  [API reference](/mycelium/api) for the full documented surface.
- The default lane must be competitive, not merely the current Pareto winner.
  Users can choose another lane without changing the package API.
- First compact save is measured separately from the subsequent portable export.
- DB lifecycle is pass/fail: one writer per path, close flushes, and
  closed-state calls raise. See [DB.md](/mycelium/db).
- A lane that wins a benchmark but makes the installed path slower or less
  reliable does not ship as default.

## Package slice

Run `PYTHONPATH=. python -m experiments.package_vslice` from a checkout on
512 x 64D. The current revision reports import 426.6 ms, open 0.22 ms, batch
put 5.71 ms, average search 0.105 ms, first compact flush 11.71 ms, portable
export 5.98 ms, and a 0.051 MB portable file. Top-3 self-hit is true and no
optional/research module is loaded.

The first flush includes fitting and encoding all vectors; it is reported
separately so a fast export is not mistaken for a fast first write. The old
T45 receipt stays in `labs/data/package_vslice_report.json` as history; rerun
the command on your host for current numbers.

## Quickstart

```bash
pip install mycelium-db
```

From a checkout, use `pip install -e .` and run
`python -m examples.quickstart`. The example imports only `mycelium` and numpy,
writes a local database, prints the top hit, and exports `MYCS3`.
