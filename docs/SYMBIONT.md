---
permalink: symbiont
layout: default
title: "Symbiont mode: opt-in idle-cycle foraging"
description: "Lend a bounded sliver of idle cycles to a pinned public foray; the result is a signed receipt on a separate compute chain, never telemetry."
---

# Symbiont mode

Symbiont mode is an opt-in way for a Mycelium user to lend a bounded sliver of
idle compute to a pinned, public foray. It is the inverse of telemetry:

- telemetry sends observations about the user;
- a symbiont sends work about a public corpus and keeps a signed receipt.

The foray is data only. A symbiont never reads the user's collection, never
uploads an embedding, query, key, passphrase, or signing seed, and never runs
code from the relay.

## Consent contract

Symbiont mode is off unless the user runs it. The defaults are deliberately
small:

- `--share` is a duty cycle of **idle** time, 1-100 percent; default 5;
- `--max-minutes` is an active-time cap; default 30;
- `--max-units` is a receipt cap;
- idle gating is on unless `--always` is passed;
- the loop stops before the next unit when the cap is reached;
- `--no-publish` keeps everything local;
- `--once` is a one-unit smoke test.

The daemon must not be started by a package import, a site visit, or a relay
message. Starting it is the consent act. A future UI may expose the same
contract, but the CLI remains the authority.

## Two chains, one rule

Use a **separate compute chain** for a symbiont. It has its own pairing token,
passphrase, device identity, and signing key. Never give the symbiont the write
secret for the user's primary data chain.

The symbiont device is derived as `hash("symbiont:" + name)`, so it cannot
accidentally impersonate the user's primary device. The primary sync surface
may show an opt-in summary later; the receipts belong to the compute chain.

## Run it

```bash
# The compute chain's credentials live in environment variables only.
export MYCELIUM_SYMBIONT_TOKEN='GS1-...'
export MYCELIUM_SYMBIONT_PASSPHRASE='...'
export MYCELIUM_SYMBIONT_KEY='...'          # only with --sign
export MYCELIUM_FORAGE_RELAY='https://mycelium-sync.creadev.org'

mycelium forage symbiont foray.json \
  --out ./symbiont-haul \
  --share 5 --max-minutes 30 \
  --sign --require-signature
```

`--token-env` and `--passphrase-env` name other variables. `--relay` overrides
the environment. A local smoke test needs no chain:

```bash
mycelium forage symbiont foray.json --out ./haul --no-publish --once --always
```

The loop claims one free shard, runs its LaneSpec, verifies the receipt, signs
it when requested, and publishes the merged colony snapshot to the compute
chain. A busy host is left alone; a failed verification stops the loop rather
than publishing a bad number.

## Work source

The only work source is a `mycelium-foray@1` manifest with a pinned corpus hash,
code pin, harness pin, and a data-only lane grid. The grid includes the codec
half and the search half, including `search`, so a foray can compare flat,
exact, or other registered policies without executing submitted code.

`MYCELIUM_CODE_PIN` or `MYCELIUM_GIT_COMMIT`, when set, must match the foray's
`pins.code`; a mismatch refuses the foray. The corpus hash is always checked.

## Verification

`forage verify` binds a receipt to its unit, spec, foray, corpus, and pins. It
requires every deterministic metric, recomputes them on the pinned profile, and
rejects a rehashed receipt whose metadata or metrics do not reproduce. A
receipt that cannot be bound to the requested foray is not a result.

The relay is blind and cannot verify a receipt. A maintainer recomputes every
frontier-changing receipt; peers spot-check a sample. A symbiont without a
verifier is a suggestion, not a proof.

## What would refute this

Symbiont mode is a hypothesis, not a promise. It is refuted if:

- the opt-in rate is too low to improve the default lane;
- duplicate claims cost more compute than a coordinator would save;
- the receipt set or full-state snapshots outgrow the relay budget;
- a forged or unbound receipt passes verification;
- users cannot tune or stop it without surprises;
- the energy and user-visible cost exceed the measured benefit.

Record the negative result. Do not turn a contribution into a token, a hidden
job, or a telemetry stream.

## Gistory and mycelium-sync

`mycelium-db` depends on the published `gistory-sync>=1.3.0` package for
pairing tokens, PBKDF2, AES-GCM framing, and the relay transport. Mycelium keeps
only forager policy: `MYCELIUM_FORAGE_RELAY`, bounded 429/503 retries, and the
observer identity used to read its own writes.

`mycelium-sync` is the self-hosted relay. It stays a blind transport; it does
not schedule work or see a plaintext. The compute chain is just another chain.
