# PRD - writable serverless

**Version:** 0.1 draft
**Status:** proposed; decisions required before implementation
**Updated:** 2026-12-10
**Related:** [PRD_RUNTIMES.md](PRD_RUNTIMES.md),
[PRD_ENGINE.md](PRD_ENGINE.md), [PRD_FEATURES.md](PRD_FEATURES.md),
[../docs/DB.md](../docs/DB.md), [../docs/SHARDING.md](../docs/SHARDING.md)

## Agent brief

- **Build:** serverless clients with a managed single-writer coordinator.
- **Start here:** S0 decisions D1-D15, then the local fake provider.
- **Do not:** promise pure stateless writers; use KV as the write source;
  acknowledge before durable; allow cross-shard writes.
- **Done when:** the local fake provider and the Cloudflare DO/R2 path pass
  crash, idempotency, lease, and fencing tests.
- **Blocked by:** decisions D1-D15; the serverless read path is shipped.
- **Read next:** `PRD_RUNTIMES.md`, `PRD_INDEX.md`, `TASKS.md`.

## The actual question

"Writable serverless" can mean two very different products:

1. **Serverless clients, managed single writer.** Functions handle requests, but
   one coordinator owns writes. This preserves the current single-writer
   contract and is the realistic first target.
2. **Pure stateless writers.** Any function can write concurrently, with no
   always-on coordinator. This requires a conflict model, a durable log, and a
   different consistency story. It is a research project.

The recommendation is to build **1** first and treat **2** as a separate
research track. Calling both "writable serverless" hides the hard part.

## Current constraints

- Mycelium assumes one writer per database or shard.
- WAL replay and atomic snapshot replace assume a filesystem with fsync.
- KV stores are eventually consistent and generally lack compare-and-swap.
- Object stores vary in conditional-write support and listing consistency.
- Functions have no durable local filesystem.
- Vector indexes need a consistent view of keys, codes, and payloads.
- Cross-shard writes are not atomic today.

## Decisions required

| # | Decision | Options | Recommended first choice |
| --- | --- | --- | --- |
| D1 | What "writable serverless" means | managed single writer; pure stateless writers | managed single writer |
| D2 | Consistency | strong single-writer; read-your-writes; eventual | strong writes, read-your-writes via coordinator |
| D3 | Write path | lease + WAL/delta; queue; append-only log | lease + append-only delta, compact to snapshot |
| D4 | Coordinator | Durable Object; D1/Postgres; DynamoDB; object-store lease | provider adapter, Cloudflare DO first |
| D5 | Durable commit point | coordinator storage; object store; both | coordinator acknowledges after durable delta |
| D6 | Conflict policy | reject concurrent; queue; LWW; CRDT | reject or queue; no silent LWW |
| D7 | Compaction | coordinator; scheduled job; client | coordinator alarm/job with lease |
| D8 | Sharding | per-shard writer; global writer; no sharding | one writer per shard |
| D9 | Read path | published snapshot; coordinator read; both | snapshot reads, coordinator for read-your-writes |
| D10 | API contract | HTTP/JSON; binary; SDK only | HTTP/JSON plus SDK |
| D11 | Idempotency | request id; client sequence; none | required idempotency key |
| D12 | Provider order | Cloudflare; AWS; generic | Cloudflare first, generic S3/Postgres second |
| D13 | Failure recovery | lease expiry; fencing token; manual | lease + fencing token |
| D14 | Security | token; mTLS; tenant claims | per-tenant token, no anonymous writes |
| D15 | Cost model | per write; per query; per byte | report bytes and writes per request |

## Recommended v1 shape

```text
serverless function
      |
      |  write request + idempotency key
      v
single-writer coordinator  --->  durable delta/WAL
      |                              |
      |  publish generation          |  compact
      v                              v
immutable snapshot in R2/S3  <---  compactor
      |
      |  range reads
      v
serverless read function
```

### Write path

1. Client sends a write with an idempotency key.
2. Coordinator validates auth, schema, size, and quota.
3. Coordinator acquires or already holds the shard write lease.
4. Coordinator appends a bounded delta/WAL record and makes it durable.
5. Coordinator updates the in-memory index or marks it dirty.
6. Coordinator returns a commit id and the current generation.
7. A compactor publishes a new immutable snapshot and manifest.
8. Readers move to the new generation when they see it.

The coordinator is the only writer. It can be a Durable Object, a small
always-on service, or a Postgres-backed lease holder. The storage provider is an
adapter, not a core assumption.

### Read path

- Default: read the latest published snapshot from object storage.
- Read-your-writes: a client can pass its commit id or generation to the
  coordinator, or wait for the generation that contains it.
- Stale reads are allowed only when the caller asks for them.
- A read response reports the generation and snapshot id it used.

### Compaction

- The coordinator or a scheduled job owns compaction.
- Compaction reads the durable delta and the base snapshot, writes a new
  snapshot, verifies checksums, and publishes a manifest.
- The old generation stays readable until readers drain.
- Compaction is idempotent and resumable.
- A failed compaction leaves the old generation live.

## Provider mapping

| Provider | Coordinator | Durable delta | Snapshot | Notes |
| --- | --- | --- | --- | --- |
| Cloudflare | Durable Object | DO storage or R2 object | R2 | best first target; DO gives serialization |
| AWS | Lambda + DynamoDB lease | S3 object or DynamoDB | S3 | more moving parts; strong lease via DynamoDB |
| Generic | small service + Postgres lease | S3-compatible object | S3-compatible | portable, not pure serverless |
| Local test | process + file lease | local file | local file | fake provider for tests |

Do not assume generic object-store compare-and-swap. If the provider does not
offer it, put the lease in a system that does.

## Pure stateless writers (research)

If the product must avoid an always-on coordinator, the design changes:

- writers append immutable delta objects;
- a log order or vector clock defines commit order;
- readers merge deltas and snapshots;
- conflicts need an explicit policy;
- vector indexes rebuild or merge from deltas;
- compaction becomes a separate elected job;
- read-your-writes becomes a session token or log cursor.

This can work for offline/local-first sync. It is not the first serverless
product. Do not mix it into v1.

## Failure modes to define

- coordinator crash before durable append;
- coordinator crash after append before ack;
- duplicate retry with the same idempotency key;
- stale coordinator with an expired lease;
- compaction crash mid-write;
- snapshot publish succeeds but manifest cache is stale;
- object store returns 404/409/5xx;
- reader sees a generation newer than its cached manifest;
- shard rebalance while writes are in flight.

Each needs a retryable/non-retryable error and a test.

## Acceptance criteria

- a write is durable before it is acknowledged;
- retries with the same idempotency key do not duplicate;
- read-your-writes returns the committed generation;
- a stale writer with an expired lease is fenced off;
- compaction is resumable and never loses a committed write;
- old generations remain readable during a swap;
- shard writes are single-writer and cross-shard writes fail explicitly;
- the read path never assumes a writable filesystem;
- cost and bytes written are reported per request.

## Phases

| Phase | Scope |
| --- | --- |
| S0 | decisions D1-D15 and a provider-neutral coordinator interface |
| S1 | local fake provider with lease, delta, snapshot, and crash tests |
| S2 | Cloudflare Durable Object + R2 implementation |
| S3 | serverless read path and read-your-writes |
| S4 | compaction job and generation swap |
| S5 | per-shard writers and rebalance |
| S6 | AWS/generic provider adapters |
| S7 | pure stateless writer research, only if needed |

## Open questions

1. Is "serverless" allowed to include a small always-on coordinator?
2. Is read-your-writes required for every write, or only on request?
3. Which provider is the first real target: Cloudflare or AWS?
4. Is the durable delta stored in the coordinator or object storage?
5. What is the maximum write size and delta size?
6. How long must old generations remain readable?
7. Is a global writer acceptable before per-shard writers?
8. Do we need multi-tenant auth in v1?
9. What is the write latency budget?
10. Is pure stateless writing a real requirement, or only a nice-to-have?

## Success definition

A serverless function can write through a managed single-writer coordinator,
receive a durable commit id, and read its own write from an immutable snapshot.
The same code can run locally with a fake provider. No write is acknowledged
before it is durable, and no concurrent writer can silently fork the database.
