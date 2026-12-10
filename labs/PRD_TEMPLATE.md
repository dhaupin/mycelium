# PRD template

Use this for every new PRD. The goal is that an agent can open the file, know
what to build, what not to build, and how to prove it is done without reading
the whole repository.

## Required header

```markdown
# PRD - title

**Version:** 0.1 draft
**Status:** proposed | active | blocked | done
**Owner:** unassigned | name
**Updated:** YYYY-MM-DD
**Related:** links to parent PRD, task list, decisions, docs
```

## Agent brief

Every PRD starts with this block. Keep it short and concrete.

```markdown
## Agent brief

- **Build:**
- **Start here:**
- **Do not:**
- **Done when:**
- **Blocked by:**
- **Read next:**
```

The brief is the contract. If the body and the brief disagree, fix one before
coding.

## Problem

What user or engineering problem exists? Include evidence from the repo where
possible. Do not describe the solution here.

## Goals

Observable outcomes. Each goal should be testable.

## Non-goals

Things an agent might reasonably try that are explicitly out of scope. This is
the most important section for preventing drift.

## Scope

What is in the first slice, and what is deliberately later. Name the boundary.

## Design

Architecture, data flow, formats, APIs, and the important trade-offs. Link to
ADRs instead of repeating decisions.

## Work breakdown

Use stable task IDs and dependencies:

| ID | Task | Depends on | Evidence |
| --- | --- | --- | --- |
| X1 | ... | - | test/benchmark |

Keep tasks small enough for one agent session.

## Acceptance evidence

What must be true, and what command or artifact proves it? Prefer tests,
benchmarks, conformance corpora, and committed reports over prose.

## Risks

| Risk | Mitigation |
| --- | --- |

## Open questions

Only real decisions that block or change the design. Assign an owner when
possible.

## Handoff

- What changed?
- What is the next unblocked task?
- What should the next agent not touch?
- Which docs need updating before stopping?

## Author checklist

- [ ] Agent brief is filled in.
- [ ] Goals are observable.
- [ ] Non-goals include the likely wrong turns.
- [ ] Work breakdown has dependencies and evidence.
- [ ] Acceptance has a command or artifact.
- [ ] Open questions are real decisions, not todos.
- [ ] Linked from `PRD_INDEX.md` and `README.md`.
- [ ] Added to `TASKS.md` when work starts.
