# Next wins completion check

Date: 2026-12-22
Branch: `hypha/next-wins-2` (PR #216, base `staging`)
Base staging: `ac4fc4d`

## Ranked 7 wins

| # | Win | State | Commit | Report |
| --- | --- | --- | --- | --- |
| 1 | Skip OFFSET rows before reading | done | `085725d` | `labs/reports/NEXT_SQL_OFFSET_LIKE.md` |
| 2 | LIKE literal prefix from the payload index | done | `085725d`, `00b81d8` | `labs/reports/NEXT_SQL_OFFSET_LIKE.md`, `NEXT_LIKE_SCAN_PAGE_GATE.md` |
| 3 | Faster bulk UPDATE payload-index merge | done | `cc51e98` | `labs/reports/NEXT_INDEX_COUNT_MERGE.md` |
| 4 | Exact count for `<>` filters | done | `cc51e98` | `labs/reports/NEXT_INDEX_COUNT_MERGE.md` |
| 5 | Lazy compact-graph filtered search | done | `2904e8b` | `labs/reports/NEXT_LAZY_GRAPH_FILTER.md` |
| 6 | Filtered transaction search via exact index overlay | done | `354308e` | `labs/reports/NEXT_TXN_FILTERED_SEARCH.md` |
| 7 | Filtered-batch row-id/bitmap candidates | done | `925b404` | `labs/reports/NEXT_FILTERED_BATCH_ROWIDS.md` |

## Follow-up wins from the conversation

| Win | State | Commit | Report |
| --- | --- | --- | --- |
| Close wide LIKE scan-page candidate-set gap | done | `00b81d8` | `labs/reports/NEXT_LIKE_SCAN_PAGE_GATE.md` |
| Shared ordered slice for exact range candidates | done | `6be9de0` | `labs/reports/NEXT_EXACT_RANGE_CANDIDATES.md` |
| SQL range count and scan end-to-end confirmation | done | this change | `labs/reports/NEXT_SQL_RANGE_CANDIDATES_E2E.md` |

The earlier ranked list (transaction base-array search, scan estimate gate,
SQL vector rows, sharded resident cache, serving doors, bulk update store path,
exact payload range counts) is already in merged PR #215 and staging. No
requested win from this conversation is left open.

🤖 Generated with Freebuff

Co-Authored-By: Freebuff <noreply@freebuff.com>
