---
permalink: /
layout: default
title: "Mycelium docs"
description: "The local vector database, byte formats, codec lanes, and operations guides for mycelium-db."
---

# Mycelium docs

Mycelium stores vectors as compact, decodable E8 and D4 codes. Python writes,
Node reads and writes, and one checksummed snapshot moves between them without
a service in the middle.

## Start here

- [Command-line interface](/mycelium/cli) for the installed `mycelium` and
  `mycelium-db` commands.
- [Database contract](/mycelium/db) for the one-writer lifecycle, WAL replay,
  and closed-state rules.
- [Package vertical slice](/mycelium/package) for the clean public surface.
- [Byte formats](/mycelium/format) for MYCS3, MYCD3, and the packed codes.

## Search and lanes

- [Lanes](/mycelium/lanes) for `LaneSpec`, codec lanes, and the fit lifecycle.
- [Codecs](/mycelium/codecs) for the registry contract and promotion bar.
- [Filters](/mycelium/filters) and [query budgets](/mycelium/budget) for the
  search surface.
- [Sharding](/mycelium/sharding) and [vector shards](/mycelium/vector-shards)
  for the local fanout contracts.

## Operations

- [HTTP API](/mycelium/http-api) and [SQL](/mycelium/sql) for the service
  surfaces.
- [Replication](/mycelium/replication), [change feed](/mycelium/changefeed),
  and [backups](/mycelium/backups) for local operations.
- [Publishing](/mycelium/publishing) for the release lane and registry flow.
- [Benchmark contract](/mycelium/benchmark) and [cost model](/mycelium/cost)
  for the measured gates.

## Research

- [Findings](/mycelium/findings) for the geometry experiments, including the
  negative results.
- [Storage succession](/mycelium/succession) for the generation proof.
- [Community store](/mycelium/community) and [votes](/mycelium/votes) for the
  data-only governance surfaces.
