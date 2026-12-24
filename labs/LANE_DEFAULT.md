# Default lane and promotion

## Current default

- codec: `packed-residual-e8`
- base bits: 6
- residual bits: 5
- since: initial release
- machine-readable: `labs/data/lane_default.json`
- 64D example: `e8.v1.d64.b8.q6.r5`

The default is dimension-agnostic at the codec level; a concrete lane ID includes
the dimension and block size.

**T41 advisory:** the real holdout and simulated panel recommended keeping 6+5
(13 keep / 11 promote). The panel is synthetic and non-binding; the default is
unchanged. See [docs/PROMOTION.md](../docs/PROMOTION.md).

**T42b evidence:** 7+5 gained +0.60 recall points for +8 B/code on a larger
digits holdout (1,197 fit / 600 queries, three seeds), with 168/168 lane
evaluations passing. Node conformance and a second corpus are cleared.

**T225 decision:** The maintainer recorded a decision to keep 6+5; no community
roster or ballot exists, and migration review remains not authorized. See
ADR-63, [docs/VOTES.md](../docs/VOTES.md), and
[docs/MIGRATION.md](../docs/MIGRATION.md).

## Promotion states

```text
proposed -> measured -> reproduced -> vetted -> accepted -> default
                                                     \-> deprecated
```

- **proposed**: a `LaneSpec` and a reason.
- **measured**: `python -m experiments.lane_submit --result ...` accepts the
  data-only payload.
- **reproduced**: the fixed-corpus metrics match a score row.
- **vetted**: Python and Node decode the same bytes; holdout/real-corpus check
  passes; a maintainer reviews the tradeoff.
- **accepted**: a release notes entry and changelog entry exist.
- **default**: the release changes the default codec constant, the PRD, this
  file, and `labs/data/lane_default.json`.
- **deprecated**: a superseded lane stays readable and documented, but no new
  collection adopts it.

Promotion is never automatic and never rewrites an existing collection. Old
lanes remain readable; a database that wants the new lane creates a new
collection or explicitly re-encodes.

## Validation command

```bash
python -m experiments.lane_sweep --force
python -m experiments.lane_submit --result labs/data/lane_submission_example.json
```

The validator recomputes the spec hash, checks the fixed corpus/version, checks
metric ranges, and compares against the cached score. It does not execute the
submitter's command.

A new codec or kernel starts as a data-only proposal before it becomes a lane.
The whole contributor path is `docs/CODEC_PROPOSALS.md`; the codec checklist is
`docs/CODECS.md#submit-a-codec` and the arena is `docs/ALGORITHMS.md`.

## Release checklist for a promoted lane

- [ ] valid data submission
- [ ] reproduced metrics
- [ ] Python conformance test
- [ ] Node decode/interop test
- [ ] holdout or real-corpus benchmark
- [ ] reviewer sign-off and rationale
- [ ] changelog + release notes
- [ ] every version surface checked by `scripts/check_release.py` bumped
      (`pyproject.toml`, `mycelium/__init__.py`, `Cargo.toml`,
      `crates/mycelium-core/pyproject.toml`, `package.json`,
      `package-lock.json`, `Cargo.lock`)
- [ ] `labs/PRD.md`, `labs/LANE_DEFAULT.md`, and
      `labs/data/lane_default.json` updated
- [ ] old collections remain on their original lane
