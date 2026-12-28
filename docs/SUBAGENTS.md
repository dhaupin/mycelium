---
permalink: subagents
layout: default
title: "Parallel subagents"
description: "Three reusable project-level agents live in .agents/agents/: lane scout, break hunter, and Vant bridge."
---

# Parallel subagents

Three reusable, project-level agents live in `.agents/agents/`. They are
discovered when a conversation starts, so edits require a new conversation.

| Agent | Scope | Branch prefix | PR target |
| --- | --- | --- | --- |
| `mycelium-lane-scout` | D4/E8 shapes, codec lanes, controlled sweeps, Pareto reports, codec proposals | `scout/` | `staging` |
| `mycelium-break-hunter` | DB lifecycle, WAL, snapshots, locks, shards, receipts | `hunter/` | `staging` |
| `mycelium-vant-bridge` | Python/Node/Vant parity, batch/delete/delta/shard contracts | `vant/` | `staging` |

## Rules for project agents

- Work only in its own branch, based on `staging`.
- Use the full `T###-LANE-<nonce>` task key allocated by the main thread in
  the launch prompt. Do not choose your own ID; start the PR title with the
  key. If the prompt has no key, stop and ask for one. See
  `docs/TASK_IDS.md`. The lane scout file also carries the external-contributor
  path: without a launch prompt, state `Task ID: none (external proposal)` in
  the PR body; a maintainer assigns one when the work lands.
- Open a PR to `staging`; never push to `main`, never merge, never force-push.
- Use local temp data only; no network beyond git/GitHub.
- Do not modify generated `web/dist/` by hand; edit `web/src`, `web/public`, or `site.config.js`.
- Do not change the default lane without a promotion proposal.
- Do not treat `verification:false` browser receipts or synthetic 100% recall as
  evidence.
- If push/PR auth is unavailable, commit and report the exact command instead.

## Why three

- **Lane scout** produces candidate improvements.
- **Break hunter** tries to falsify the durability and safety claims.
- **Vant bridge** protects the cross-language contract.

Keeping them separate prevents one agent from both proposing and blessing a
lane, and keeps their branches from colliding. Three is the current limit; do
not add a fourth without defining a non-overlapping surface.

For a codec or lane idea, start with `docs/CODEC_PROPOSALS.md`. It gives the
same two tracks to a person or an agent: a fixed-corpus lane result on a
registered codec, or a data-only codec proposal with an issue and optional
reviewed code. The lane scout then follows its agent file in
`.agents/agents/mycelium-lane-scout.md`.

See `AGENTS.md` for package/DB gates. A subagent is not exempt from them.
