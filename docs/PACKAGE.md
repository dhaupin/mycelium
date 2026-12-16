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
  or optional `plot`/`experiments` dependencies.
- `MyceliumDB`, `MyceliumKV`, `LaneSpec`, and `SearchSpec` are the public
  surface; research helpers stay in `experiments/`.
- The default lane must be competitive, not merely the current Pareto winner.
  Users can choose another lane without changing the package API.
- First compact save is measured separately from the subsequent portable export.
- DB lifecycle is pass/fail: one writer per path, close flushes, and
  closed-state calls raise. See [DB.md](/mycelium/db).
- A lane that wins a benchmark but makes the installed path slower or less
  reliable does not ship as default.

## T45 result

`python -m experiments.package_vslice` on 512 x 64D:

| metric | value |
| --- | ---: |
| import in a fresh process | 121.2 ms |
| optional/research modules loaded | false |
| open | 0.35 ms |
| batch put | 12.0 ms |
| search avg | 0.092 ms |
| first compact flush | 265.9 ms |
| portable export after flush | 37.3 ms |
| portable file | 0.051 MB |
| top-3 self-hit | true |

The first flush includes fitting and encoding all vectors; it is reported
separately so a fast export is not mistaken for a fast first write. Receipt:
`labs/data/package_vslice_report.json`.

## Quickstart

```bash
pip install mycelium-db
```

From a checkout, use `pip install -e .` and run
`python -m examples.quickstart`. The example imports only `mycelium` and numpy,
writes a local database, prints the top hit, and exports `MYCS3`.
