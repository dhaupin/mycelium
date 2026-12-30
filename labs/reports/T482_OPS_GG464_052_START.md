# T482-OPS-GG464: the 0.5.1 read-back and the 0.5.2 start

0.5.1 was tagged at `a118aede` on 2026-12-29 and published by run
[52436835425](https://github.com/dhaupin/mycelium/actions/runs/52436835425):
nine jobs, all success, `release` and `verify` included. This task reads that
release back from the outside, records the one defect it shipped, and opens
0.5.2. Nothing here is tagged yet.

## 0.5.1 read-back

| check | result |
| --- | --- |
| `check_published.py` | npm, PyPI, PyPI native, crates.io all serve 0.5.1, exit 0 |
| GitHub Release | 10 assets: crate, npm tarball, pure wheel and sdist with attestations, four native wheels |
| digests | the six PyPI sha256s, the crates.io checksum, and the npm sha512/sha1 are identical to the release assets |
| shipped CLI | `mycelium-db[forage]==0.5.1` in a fresh venv resolves `gistory-sync 1.3.0`; `forage run` (one receipt) → `verify` → `publish` (seq 1) → a second device's `status` reads `pulled 1, roster 2, receipts 1` through `https://mycelium-sync.creadev.org` |
| native wheel | `mycelium-db-native==0.5.1` installs and `mycelium_core` imports on manylinux x86_64 |

The tagged tree was the folded tree: `[0.5.1] - 2026-12-28`, 217 lines, colony
and `WITHIN GROUP` entries present, `changelog.d/` holding only `.gitkeep`.

## The defect 0.5.1 shipped

`7ea02a81` (#332, T479-FMT-XN3NC) landed the day after the tag, so the published
wheel predates it. The gap is visible with one probe on the shipped artifact:

| artifact | `packed-residual-e8`, `-hp`, `-e8-e8` fed `0xff * nbytes` |
| --- | --- |
| PyPI `mycelium-db==0.5.1` | decodes, returns non-finite values |
| `staging` head | `ValueError: residual scale must be finite` |

A corrupt row could pass `verify()` on 0.5.1. The fix is on `staging`; 0.5.2 is
the release that carries it. The fix's own coverage is in place: six Python
tests in `tests/test_format_hardening.py`, 23 in `tests/codec_shared.test.mjs`,
and the native path is built and tested by the `maturin` steps in `test.yml`.

## Starting 0.5.2

- Every version surface moved to 0.5.2 in one commit: `pyproject.toml`,
  `mycelium.__version__`, `Cargo.toml`, `crates/mycelium-core/pyproject.toml`,
  `package.json`, both root fields in `package-lock.json`, `Cargo.lock`, and the
  two manifests `check_release.py` does not read but the version census does -
  `capi/Cargo.toml` and `srv/rust/Cargo.toml`. The census failure is what
  caught those last two.
- `coreforge release cut 0.5.2 --date 2026-12-30` folded two fragments into
  `[0.5.2]`: the SQL JSON constructors and group aggregates from T481, and the
  decode fix from T479. No fragment is left open.
- `generate_releases.py` (8 releases) and `live_frame.py` (5 frames, 46 rows)
  were regenerated; `releases:check` and `live_frame --check` both pass.
- `docs/connectors.md`, `docs/release-lanes.md`, and `docs/theme.md` carried
  `version: 0.5.1` frontmatter and failed the frontmatter gate. `coreforge
  update` staged shell copies that also drop the local `permalink:
  publish-connectors/` and `nav_order: 7`, so only the version line was taken
  and the staged copies were deleted.

## The two version-stamped references

`AGENTS.md` names them and the first push proved it. `timing-free` failed on
staging with `differing keys: code_version, pareto`: the sweep reference pins
`code_version` and every Pareto row embeds it in `cache_key`, so a version bump
is drift even though all 15 rows keep their metrics. Regenerating the reference
changed `code_version` 0.5.1 -> 0.5.2 and nothing else - same lane set, same
`bytes_per_code`, `mse`, and `self_hit` on every row - and the gate passed.

`tests/test_bench_web.py` asserts `code_version == package.json`, so
`node experiments/bench_example.mjs` was re-run (pure Node, fixed seed) and its
output copied to `web/public/data/`, which `build_web.py` would otherwise do.

## Gates on the 0.5.2 tree

| pass | result |
| --- | --- |
| `coreforge check` | 39 gates, 0 fail |
| `coreforge doctor` | 49 gates, 0 fail; `CHANGELOG: PASS ([0.5.2] - 2026-12-30 is the top release, 0 fragments open)` |
| `check_release.py` | versions agree: 0.5.2 |
| `releases:check`, `live_frame --check` | match |
| `pytest tests/test_release.py tests/test_nav_coverage.py tests/test_docs_links.py` | 33 passed |

## Open

- The `[0.5.2]` date is provisional. Re-run `coreforge release cut 0.5.2
  --date <tag day>` before tagging; it re-dates the section and folds anything
  added since.
- `check_published.py` still exits 1 by design: no registry serves 0.5.2 until
  the tag pushes the publish lane.
- The tag, the publish, and the read-back are the remaining steps, and the
  owner takes them.
