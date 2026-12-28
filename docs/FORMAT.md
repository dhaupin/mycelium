---
permalink: format
layout: default
title: "Mycelium byte formats"
description: "Overview of the shared byte formats for Python, Node, and the browser codec, with links to the rules, portable snapshots, packed codecs, journals, shards, and golden vectors."
---

# Mycelium byte formats

**Status:** format freeze (T140), 2026-12-14 **Scope:** the bytes shared by Python, Node, and the browser codec.

**Related:** [DB.md](/mycelium/db), [PACKAGE.md](/mycelium/package), [SUCCESSION.md](/mycelium/succession), [SHARDING.md](/mycelium/sharding), [BROWSER_COMPUTE.md](/mycelium/browser-compute), [FORMAT_PLAN.md](/mycelium/format-plan), [PRD_ENGINE.md](https://github.com/dhaupin/mycelium/blob/main/labs/PRD_ENGINE.md), [conformance README](https://github.com/dhaupin/mycelium/blob/main/experiments/conformance/README.md), [format-boundary audit](https://github.com/dhaupin/mycelium/blob/main/labs/reports/e1-format-boundary-audit.md)

> **Naming note:** `MYCS3` here is **Mycelium Snapshot v3**, the portable snapshot format, not NOAA's **Multi-Year CORS Solution 3** (also MYCS3), a geodetic product. See [LEGAL.md](https://github.com/dhaupin/mycelium/blob/main/LEGAL.md).

These pages are the contract the conformance harness checks; if code and document disagree, the code is wrong until the format is deliberately revised. Run `python -m experiments.conformance` for the current verdict. A portable handle opened with `open_portable` can repackage in place with `db.export_portable(out, format="mycs4")`, converting `MYCS3` and `MYCS4` either direction without a writable copy; with a fixed `created` timestamp the `MYCS3` round trip is byte-identical (T321-SQL-ZHZ03).

## Format pages

Sections keep their original numbers across these pages.

- [Format rules and version matrix](/mycelium/format-rules): format rules, the magic and version matrix, and checksum boundaries.
- [MYCS3 and MYCS4 portable snapshots](/mycelium/format-portable): snapshot layouts, manifest fields, codec descriptors, compatibility, and malformed input.
- [Packed codecs and lane ids](/mycelium/format-codecs): D4 and E8 lattice codecs, residual and high-recall encodings, rounding, and lane ids.
- [Delta journals, snapshots, and WAL](/mycelium/format-journals): `MYCD1`-`MYCD3` journal layout and replay, `.myc` native snapshots, and `MYCW1`/`MYCW2` WAL framing.
- [Shard manifests](/mycelium/format-shards): key routing and the native and portable shard manifest schemas.
- [Canonical JSON and golden vectors](/mycelium/format-golden): canonical JSON, byte-identical operations, golden vector artifacts, tests, and known gaps.
