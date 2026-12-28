---
permalink: install
layout: default
title: "Install and quickstart"
description: "Install mycelium-db from npm, PyPI, or crates.io, then write, search, and share one portable MYCS3 snapshot from Python or Node."
---

# Install and quickstart

`mycelium-db` is the same package name on npm, PyPI, and crates.io. The Python
and Node surfaces read the same checksummed `MYCS3` bytes; there is no service,
account, or network hop in the local read path.

## Requirements

- **Python:** 3.11 or newer; pip installs numpy, scipy, and gistory-sync.
- **Node:** 20 or newer.
- **Rust:** 1.85 or newer, optional; only for the library crate or the
  native wheel.
- **Storage:** one writer per database path. Readers use a shared lock.

## Install

| Surface | Command | Import or command |
| --- | --- | --- |
| Python | `pip install mycelium-db` | `from mycelium import MyceliumDB` |
| Node | `npm install mycelium-db` | `require("mycelium-db")` |
| Rust | `cargo add mycelium-db` | library crate `mycelium_core` |
| Native Python | `pip install mycelium-db-native` | optional PyO3 acceleration |

Confirm the installed commands:

```bash
mycelium --version
npx mycelium-db --help
```

`npx` finds the CLI in a project install. Use `npm install -g mycelium-db`
when you want `mycelium-db` on your PATH.

`forage keygen`, signing, verifying signed receipts, and colony commands need
the optional `forage` extra:
`pip install "mycelium-db[forage]"`. See
[Pinned forays and colonies](/mycelium/forage).

Other optional extras declared in `pyproject.toml`:

| Extra | Installs | Used for |
| --- | --- | --- |
| `forage` | `cryptography>=42` | Ed25519 key generation and signing, signed-receipt verification, and AES-GCM colony and symbiont publish commands |
| `graph` | `faiss-cpu>=1.8` | optional `graph` HNSW index and store-backed graph lane |
| `experiments` | `scikit-learn>=1.4` | the `digits-64` profile and experiments that load scikit-learn datasets |
| `exact` | `sympy>=1.12` | declared research extra; no in-repo module imports it |
| `plot` | `matplotlib>=3.8` | declared research extra; no in-repo module imports it |
| `dev` | `pytest>=8`, `pg8000>=1.31`, `pymysql>=1.1`, `mysql-connector-python>=9.0`, `pyyaml>=6`, `cryptography>=42` | tests, SQL client checks, and issue-workflow checks |

From a checkout, install the development and experiment extras and run the
example:

```bash
git clone https://github.com/dhaupin/mycelium.git
cd mycelium
pip install -e ".[dev,experiments]"
python -m examples.quickstart
```

## Five-minute quickstart

```python
import numpy as np
from mycelium import MyceliumDB

vectors = np.array([
    [0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80],
    [0.80, 0.70, 0.60, 0.50, 0.40, 0.30, 0.20, 0.10],
], dtype=np.float32)

with MyceliumDB.open("notes.npz", dim=8, compact=True) as db:
    db.put_many(
        ["note-a", "note-b"],
        vectors,
        [{"title": "Alpha"}, {"title": "Beta"}],
    )
    hits = db.search(vectors[0], k=2)
    for hit in hits:
        print(hit.key, hit.distance, hit.payload)
    db.export_portable("notes.mycs")
```

The search prints the nearest key, its squared-L2 distance, and the payload.
`MyceliumDB.open` takes the writer lock, replays the WAL, and flushes on exit.
`export_portable` writes the checksummed `notes.mycs` file that Node can read.

## Read the same file from Node

```js
const { MyceliumSnapshot } = require("mycelium-db");

(async () => {
  const snap = await MyceliumSnapshot.load("notes.mycs");
  const hits = snap.search([0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80], 2);
  console.log(hits[0].id, hits[0].distance);
})();
```

The Node CLI exposes the same reads with stable JSON:

```bash
npx mycelium-db inspect notes.mycs --json
npx mycelium-db search notes.mycs --vector "[0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8]" --k 2 --json
```

## Command-line quickstart

This separate example uses a 4D `packed-d4` database so it does not collide
with `notes.npz` above:

```bash
mycelium init cli-notes.npz --dim 4 --compact --codec packed-d4
mycelium put cli-notes.npz --key note-a \
  --vector "[0.1,0.2,0.3,0.4]" --payload '{"title":"Alpha"}'
mycelium search cli-notes.npz --vector "[0.1,0.2,0.3,0.4]" --k 2 --json
mycelium export cli-notes.npz cli-notes.mycs
mycelium verify cli-notes.mycs
```

`search --json` prints one JSON object with `results`; `verify` exits `0` when
the portable file passes.

The Python CLI accepts `--json` on every command, before or after the command
name. Exit codes are stable for scripts; see
[Command-line interface](/mycelium/cli).

## Next steps

- [Database contract](/mycelium/db) for the one-writer lifecycle and WAL replay.
- [Package vertical slice](/mycelium/package) for the small public API.
- [Byte formats](/mycelium/format) for `MYCS3`, `MYCD3`, and packed codes.
- [Lanes](/mycelium/lanes) and [codecs](/mycelium/codecs) when you need to
  choose or prove a different codec.
- [HTTP API](/mycelium/http-api) and [SQL](/mycelium/sql) for service surfaces.
