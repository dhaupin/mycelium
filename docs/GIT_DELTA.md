---
permalink: git-delta
layout: default
title: "Delta journals in git"
description: "A MYCS3 snapshot is a binary base; MYCD3 journals merge across git branches and replay last-write-wins."
---

# Delta journals in git

A `MYCS3` snapshot is a binary base. Its `MYCD3` sidecar is an append-only
journal: one magic header, then independent CRC-checked records. Two branches
that append to the same journal can merge without re-encoding either side.
Git needs one small driver because the magic appears once per file.

## Set up the driver

Add the merge attribute once per repository:

```gitattributes
*.delta -text merge=mycelium-delta
```

Then register the driver in `.git/config`:

```sh
git config merge.mycelium-delta.name "append-only MYCD3 journal"
git config merge.mycelium-delta.driver \
  "sh scripts/merge-myc-delta.sh %O %A %B"
```

Use `git config --global` instead when the same checkout is reused across
repositories. The driver writes the union to `%A`, which is the current branch's
file, and leaves `%B` untouched.

The driver is `scripts/merge-myc-delta.sh`. It checks non-empty inputs start
with `MYCD3\n`. When the shared base is a prefix of both sides, it keeps the
current branch's file and appends only the records the other side added after
the base, so shared base records are not replayed twice. If a side rewrote that
history, the driver leaves the current branch's file untouched and exits 1, and
git reports a conflict. With no base (or an empty side), it copies the non-empty
file or appends the second file after its six-byte header. An empty side is
treated as an empty journal.

Without the driver, git reports `Cannot merge binary files` and stops. A plain
`cat A B` is not a merge: the second magic becomes an unknown operation and the
reader fails closed. That failure is safe, but it is not progress.

## What the merge means

`MYCD3` replay is last-write-wins in file order. Concatenating branch A then
branch B means B's record for a key wins. Concatenating B then A means A wins.
Both files load; neither carries a conflict marker.

The reader now counts repeated keys instead of hiding them:

- `stats()["delta"]["duplicates"]` is the number of distinct keys that appear
  more than once in the journal;
- `stats()["delta"]["duplicate_records"]` is the number of extra records for
  those keys;
- `verify()["snapshot"]["delta_duplicates"]` reports the same count from the
  backing snapshot;
- the Node reader exposes `delta_duplicates` and `delta_duplicate_records` on a
  loaded `MyceliumSnapshot`.

A duplicate count is a conflict surface, not a resolution. To keep one branch's
value deliberately, check that branch out and append its record last. To keep
both values, give them different keys before merging.

## Check the property

`tests/test_portable_delta.py::test_merged_delta_equals_one_writer` proves that
A + B produces the same keys, codes and top-k order as one writer appending both
sets. The duplicate test proves last-write-wins and the reported count.

The journal format is in [Delta journals, snapshots, and WAL](/mycelium/format-journals). The portable base and its delta
are read by [DB.md](/mycelium/db) and the Node reader.
