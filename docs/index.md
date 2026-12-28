---
permalink: /
layout: default
title: "Mycelium docs"
description: "The local vector database, byte formats, codec lanes, and operations guides for mycelium-db."
---

# Mycelium docs

Mycelium is a fast, safe, local-first vector database. It stores vectors as
compact, decodable E8 and D4 codes. Python writes, Node reads and writes, and
one checksummed portable `MYCS3` snapshot moves between them without a service
in the middle.

## Quickstart

```bash
pip install mycelium-db
```

```python
import numpy as np
from mycelium import MyceliumDB

vectors = np.array([[0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]], dtype=np.float32)

with MyceliumDB.open("notes.npz", dim=8, compact=True) as db:
    db.put_many(["note-a"], vectors, [{"title": "Alpha"}])
    print(db.search(vectors[0], k=1)[0].key)
    db.export_portable("notes.mycs")
```

The exported `MYCS3` file is checksummed and readable from Node. See
[Install and quickstart](/mycelium/install) for the Node and CLI paths.

## Choose a path

- **Hobbyist:** run the quickstart above, then read
  [Install and quickstart](/mycelium/install) for the Node and CLI paths.
- **Developer:** start with the [Python and Node quickstarts](/mycelium/install),
  then use the [command-line interface](/mycelium/cli) and [lanes](/mycelium/lanes).
- **Agent:** use the stable JSON output and exit codes in
  [Command-line interface](/mycelium/cli#node-cli) for the Python and Node CLIs.

## Start here

- [API reference](/mycelium/api) for the public Python and Node collection,
  search, filter, and lifecycle surfaces.
- [Upgrading](/mycelium/upgrading) for format compatibility and behavior
  changes in newer releases.
- [Install and quickstart](/mycelium/install) for the npm, PyPI, and crates.io
  packages, then one local write, search, and portable export.
- [Command-line interface](/mycelium/cli) for the installed `mycelium` and
  `mycelium-db` commands.
- [Database contract](/mycelium/db) for the one-writer lifecycle, WAL replay,
  and closed-state rules.
- [Package vertical slice](/mycelium/package) for the clean public surface.
- [Byte formats](/mycelium/format) for MYCS3, MYCS4, MYCD3, and the packed
  codes.
- [Optional native codec](/mycelium/native) and the
  [MYCS4 section-directory layout](/mycelium/format-plan) for acceleration and
  ranged reads.
- [Releases and registry status](/mycelium/releases) for the generated release
  ledger and the registry checks behind it.

## Live measurements

These frames are generated from committed receipts and the release ledger by
`scripts/live_frame.py`. Each table names its scope and sources; the receipts
remain the authority.

{% include live-frame.html id="sql" %}

{% include live-frame.html id="durability" %}

{% include live-frame.html id="scale" %}

{% include live-frame.html id="releases" %}

## Search and lanes

- [Find and submit a codec or lane](/mycelium/codec-proposals) for the two
  contributor tracks, exact checks, and what happens after you submit.
- [Pinned forays and colonies](/mycelium/forage) for data-only lane grids,
  signed receipts, official pools, local work and pool progress, and colony
  sync over a Gistory chain.
- [Symbiont mode](/mycelium/symbiont) for opt-in, bounded idle-cycle foraging
  over the [official pools](https://mycelium.creadev.org/pools) without a
  colony join, or on a separate compute chain with `--publish`.
- [Lanes](/mycelium/lanes) for `LaneSpec`, codec lanes, and the fit lifecycle.
- [High-recall lanes](/mycelium/high-recall) for the opt-in `e8-hp` and `e8-e8`
  codecs at 6+10, 6+14, and 6+16, and how to select them.
- [Codecs](/mycelium/codecs) for the registry contract, the submission path for a new codec, high-recall pilots, and the promotion bar.
- [Algorithm arena](/mycelium/algorithms) for the data-only community registry, deterministic corpus harness, proposal check, transform/fit proposals, and high-recall shelf.
- [Ideas archive](https://mycelium.creadev.org/ideas) and [browser lab](https://mycelium.creadev.org/lab) for grounded starter hypotheses, the searchable negative-results archive, fixed-profile lane runs, and validated data-only export.
- [Filters](/mycelium/filters) and [query budgets](/mycelium/budget) for the
  search surface.
- [Optional graph lane](/mycelium/graph) for the opt-in HNSW accelerator.
- [Promotion](/mycelium/promotion) and [lane receipts](/mycelium/lane-receipt)
  for the evidence path and portable receipt fields.
- [Sharding](/mycelium/sharding) and [vector shards](/mycelium/vector-shards)
  for the local fanout contracts.

## Local data

- [Branches](/mycelium/branches), [transactions](/mycelium/transactions),
  [conditional writes](/mycelium/conditional-writes), and
  [atomic batches](/mycelium/batches) for local write guarantees.
- [Reads](/mycelium/reads), [updates](/mycelium/updates), [scan](/mycelium/scan),
  and [prefix delete](/mycelium/prefix-delete) for read and mutation patterns.
- [Git delta journals](/mycelium/git-delta) and [migration](/mycelium/migration)
  for moving between versions and branches.

## Extend

- [Extension contracts](/mycelium/extensions) for the adapter, connector, and
  `/srv` boundaries, the JSON schemas, and the gate command.
- [Adapters](/mycelium/adapters) for grammar, value semantics, capabilities, and
  the SQL family.
- [Connectors](/mycelium/connectors) for protocols, principals, bindings,
  sessions, and the connector x adapter matrix.
- [`/srv` and EFI](/mycelium/srv) for typed sidecar functions and the process
  contract.

## Operations

- [HTTP API](/mycelium/http-api),
  [PostgREST-style read slice](/mycelium/postgrest), and [SQL](/mycelium/sql)
  for the service surfaces.
- [Site and operations runtime](/mycelium/site) for host profiles, the local
  service runbook, and the offline pilot checks.
- [Site security boundary](/mycelium/site-security) for the threat model,
  authorization matrix, resource limits, and residual risks.
- [Replication](/mycelium/replication), [change feed](/mycelium/changefeed),
  and [backups](/mycelium/backups) for local operations.
- [Publishing](/mycelium/publishing) for the release lane and registry flow, and
  [hosts and fallback](/mycelium/hosts) for the canonical and direct origins.
- [Service SLO](/mycelium/service) and [long soak](/mycelium/soak) for the local
  service and bounded runs.
- [Remote MYCS4 reads](/mycelium/remote) and
  [browser compute](/mycelium/browser-compute) for ranged and in-browser paths.
- [Benchmark contract](/mycelium/benchmark) and [cost model](/mycelium/cost)
  for the measured gates.
- [Community audit ladder](/mycelium/audit) for a 60-second smoke, a 24-hour
  soak, or a SIFT 100k/1M run on your own hardware, with optional data-only
  lane solves.
- [Visual regression](/mycelium/visual) for the committed desktop/mobile and
  dark/light eyestruct matrix.

## Project

- [Task IDs](/mycelium/task-ids) for task-key allocation, validation, and the
  portable protocol.
- [Parallel subagents](/mycelium/subagents) for the lane scout, break hunter,
  and Vant bridge roles.

## Research

- [Findings](/mycelium/findings) for the geometry experiments, including the
  negative results.
- [Storage succession](/mycelium/succession) for the generation proof.
- [Community store](/mycelium/community) and [votes](/mycelium/votes) for the
  data-only governance surfaces.
