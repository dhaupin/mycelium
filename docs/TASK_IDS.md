---
permalink: task-ids
layout: default
title: "Task IDs"
description: "Portable T###-LANE-<nonce> allocation, validation, and migration rules."
---

# Task IDs

A task key identifies one unit of work across branches, pull requests,
reports, receipts, and chat. The key is allocated once, before a branch
starts, and is never guessed by the agent doing the work.

## Grammar

New keys use:

```text
T<number>-<LANE>-<nonce>

T255-OPS-W4ERA
T256-SQL-EVASZ
```

- `T` is literal and uppercase.
- `<number>` is three or more digits. It is a monotonic ordering hint, not a
  global uniqueness guarantee.
- `<LANE>` is an uppercase lane token, such as `SQL`, `PERF`, `OPS`, `REL`,
  `SITE`, or `DOCS`. The lane is part of the key, not a label.
- `<nonce>` is exactly five Crockford Base32 characters:
  `0123456789ABCDEFGHJKMNPQRSTVWXYZ`. It excludes `I`, `L`, `O`, and `U` to
  avoid visual ambiguity.

The full key is canonical. `T255-OPS` is a readable base name, but files,
branches, PR titles, and reports use `T255-OPS-W4ERA`.

Legacy keys from `T1` through `T254` may omit the nonce. New keys from `T255`
onward require one.

## Why a nonce

The numeric sequence keeps IDs human-readable and ordered. The nonce protects
the namespace when two allocators race or when many agents work in the same
lane. Five Crockford Base32 characters give 33,554,432 values. That is enough
for a large concurrent batch, and the cost is only five characters.

The nonce does not replace allocation discipline. Two tasks that share a base
key are a detectable near-collision, not a valid outcome.

## Allocation

The main thread allocates every key:

```bash
python scripts/task_ids.py next --lane SQL
```

`next` scans `labs/TASKS.md`, reports, receipts, and open pull request titles,
bodies, and changed files. It fails closed when GitHub auth is unavailable.
`--offline` is the explicit local-only escape hatch.

Put the full key in the subagent launch prompt. The agent must not choose its
own key. Start the PR title with the key.

```text
Task ID: T256-SQL-EVASZ
```

## Validation

```bash
python scripts/task_ids.py check
python scripts/task_ids.py check --github
```

`check` exits non-zero when it finds:

- duplicate full keys
- duplicate base keys with different nonces
- a key from `T255` onward without a nonce
- a key from `T249` onward without a lane
- an artifact with no `TASKS.md` mention

`check --github` also rejects a PR that declares no key, declares a key
already in `TASKS.md`, or adds a task artifact without declaring its number.
CI runs the local check on every push.

## Naming

Use the full key consistently:

| Surface | Example |
| --- | --- |
| Branch | `sql/t256-evasz-composite-join` |
| Report | `labs/reports/T256_SQL_EVASZ_COMPOSITE_JOIN.md` |
| Receipt | `labs/data/join_probe_t256_evasz.json` |
| PR title | `perf(sql): ... (T256-SQL-EVASZ)` |
| Commit | `perf(sql): ... (T256-SQL-EVASZ)` |

Reports may keep the readable base in prose, but the filename and the first
reference should use the full key.

## Migration

- Merged keys are frozen. Do not rewrite history to add nonces.
- Unmerged work may be renumbered before merge.
- New work starts at `T255` with a nonce.
- A duplicate base is resolved by renumbering one task, not by keeping two
  tasks with the same base.
- Update the allocator, tests, CI, and the launch prompt together. A key
  format that is not enforced in CI will drift.

## Porting to another repository

`scripts/task_ids.py` is the reference implementation. It defaults to the task
log at `labs/TASKS.md` and to `labs/reports/` and `labs/data/` as artifact
directories.

For another repository:

1. Copy `scripts/task_ids.py` and its tests.
2. Keep the key grammar and nonce alphabet.
3. Adjust `LANE_ALIASES`, `LANE_REQUIRED_FROM`, and `NONCE_REQUIRED_FROM`.
4. Pass `--root`, `--tasks`, and repeat `--artifact-dir` for a different layout.
5. Run `check` in CI on every push.
6. Document the launch-prompt rule: the main thread allocates, the worker does
   not.

The CLI options are:

```bash
python scripts/task_ids.py --root . --tasks TASKS.md \
  --artifact-dir reports --artifact-dir data check
python scripts/task_ids.py check --lane-required-from 1 --nonce-required-from 1
```

## Current state

Mycelium adopted nonces in `T255-OPS-W4ERA`. `T1` through `T254` remain
readable without a nonce. The next key is whatever `next` returns; do not write
a future key into `TASKS.md`.
