# T255-OPS-W4ERA: five-character task nonces

## Decision

Keep the sequential task number and add a five-character Crockford Base32
nonce. New keys are:

```text
T<number>-<LANE>-<nonce>
T255-OPS-W4ERA
```

The number stays useful for ordering, changelog references, and `TASKS.md`
scanning. The nonce removes the practical chance that two concurrent
allocations write the same branch, report, or receipt. Legacy T1-T254 keys
without a nonce remain valid.

A random-only key was rejected because it loses ordering and needs a longer
namespace to stay safe across the full task history. The sequence is an
ordering hint; the full key is canonical.

## Implementation

- `scripts/task_ids.py`
  - generates five characters from `0123456789ABCDEFGHJKMNPQRSTVWXYZ`
  - returns the full key from `next`
  - rejects new keys without a nonce
  - rejects duplicate full keys and duplicate base keys
  - accepts legacy keys without a nonce
  - adds `--root`, `--tasks`, `--artifact-dir`, `--lane-required-from`, and
    `--nonce-required-from` for portability
- `tests/test_task_ids.py`
  - parsing, nonce validation, base-key skipping, duplicate base rejection,
    PR nonce enforcement, and full-key acceptance
- `docs/TASK_IDS.md`
  - portable grammar, allocation, validation, naming, migration, and porting
    checklist for the other repositories
- `AGENTS.md`, `docs/SUBAGENTS.md`, and `labs/TASKS.md`
  - launch prompts, PR titles, and the allocator rule use the full key

## Why five characters

Five Crockford Base32 characters give 33,554,432 values. For a batch of 20
concurrent allocations the birthday probability is about:

```text
20 * 19 / (2 * 33,554,432) = 0.00057%
```

The nonce only has to be unique among concurrent allocations of the same base
key, not across all historical tasks. Five characters leave room for a large
parallel lane without making the key hard to read.

## Duplicate handling

- Two rows with the same full key are an error.
- Two rows with the same `T###-LANE` base and different nonces are an error.
  Renumber one task before merge.
- An open PR that declares a new base key without a nonce is an error.
- An open PR that declares a base already in `TASKS.md` is an error.

The nonce prevents silent file collisions; the base check prevents two tasks
from sharing a human-readable name.

## Migration

- T1-T254 stay frozen.
- New work starts at T255 with a nonce.
- The allocator remains the only writer of new keys.
- The next SQL key is whatever `next --lane SQL` returns.

## Cross-repository follow-up

`docs/TASK_IDS.md` is the portable spec. After Mycelium is green, open one
issue each on `dhaupin/vant`, `dhaupin/synmergia`, and `dhaupin/railyard` with
the grammar, allocator porting checklist, CI rule, and migration steps. Do not
open those issues until the Mycelium scheme is settled.
