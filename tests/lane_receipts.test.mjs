import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { laneId, laneSpecs } from "../web/public/js/lane-codec.mjs";
import {
  JOB_SCHEMA,
  KEY_PREFIX,
  MAX_BODY_BYTES,
  MAX_ROWS,
  MAX_RUNS,
  RATE_PREFIX,
  RECEIPT_COOLDOWN_SECONDS,
  RECEIPT_ID_LENGTH,
  RECEIPT_TTL_SECONDS,
  STORE_SCHEMA,
  canonicalJson,
  normalizeReceipt,
  onRequestGet,
  onRequestOptions,
  onRequestPost,
  parseLaneId,
  receiptId,
  receiptIdPayload,
} from "../web/functions/api/lanes/receipts.js";

const example = JSON.parse(
  readFileSync(new URL("../labs/data/browser_receipt_example.json", import.meta.url)),
);

// sha256 of the edge-normalized example, canonical JSON, first 32 hex chars.
const EXAMPLE_ID = "05ed38b125fee61a5fd7bd87a672714e";

function fakeKV(store = new Map()) {
  return {
    store,
    puts: [],
    async get(key) {
      return this.store.get(key) ?? null;
    },
    async put(key, value, options) {
      this.puts.push({ key, value, options });
      this.store.set(key, value);
    },
    async delete(key) {
      this.store.delete(key);
    },
  };
}

function post(body, { env, headers = {} } = {}) {
  const init = {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body,
  };
  if (body && typeof body.getReader === "function") init.duplex = "half";
  return new Request("https://example.test/api/lanes/receipts", init);
}

function get(id) {
  const url = new URL("https://example.test/api/lanes/receipts");
  if (id !== undefined) url.searchParams.set("id", id);
  return new Request(url);
}

function streamOf(bytes, chunkSize = 16 * 1024, onPull) {
  let offset = 0;
  return new ReadableStream({
    pull(controller) {
      if (offset >= bytes.length) {
        controller.close();
        return;
      }
      const chunk = bytes.subarray(offset, offset + chunkSize);
      offset += chunk.length;
      onPull?.(chunk.length);
      controller.enqueue(chunk.slice());
    },
  });
}

function body(payload) {
  return JSON.stringify(payload);
}

test("lane ids accept the versioned Hadamard suffix", () => {
  const parsed = parseLaneId("e8.v1.d64.b8.q6.r5.t1-hadamard-s123");
  assert.equal(parsed.lane_id, "e8.v1.d64.b8.q6.r5.t1-hadamard-s123");
  assert.equal(parsed.transform, "hadamard");
  assert.equal(parsed.transform_seed, 123);
  assert.equal(parsed.transform_spec, 1);
  assert.equal(parseLaneId("e8.v1.d64.b8.q6.r5.t1-hadamard-s0123"), null);
  const blocked = parseLaneId("d4.v1.d60.b4.q6.t1-hadamard-s123");
  assert.equal(blocked.lane_id, "d4.v1.d60.b4.q6.t1-hadamard-s123");
  assert.equal(blocked.transform, "hadamard");
  assert.equal(parseLaneId("d4.v1.d63.b4.q6.t1-hadamard-s123"), null);
});

test("lane ids accept search and private suffixes", () => {
  const search = parseLaneId("e8.v1.d64.b8.q6.r5.search-v1-ivf-c128-n8-rexact");
  assert.equal(search.lane_id, "e8.v1.d64.b8.q6.r5.search-v1-ivf-c128-n8-rexact");
  assert.equal(search.search.policy, "ivf");
  assert.equal(search.search.candidate_budget, 128);
  assert.equal(search.visibility, "public");

  const privateLane = parseLaneId(
    "e8.v1.d64.b8.q6.r5.search-v1-ivf-c128-n8-rexact.private",
  );
  assert.equal(privateLane.lane_id, "e8.v1.d64.b8.q6.r5.search-v1-ivf-c128-n8-rexact.private");
  assert.equal(privateLane.visibility, "private");
  assert.equal(parseLaneId("d4.v1.d64.b4.q6.private")?.visibility, "private");
  assert.equal(parseLaneId("e8.v1.d64.b8.q6.r5.search-v1-flat-c0-n0-rnone"), null);
  assert.equal(parseLaneId("e8.v1.d64.b8.q6.r5.search-v1-hnsw-c128-n8-rexact"), null);
  assert.equal(parseLaneId("e8.v1.d64.b8.q6.r5.search-v1-ivf-c128-n8-rexact.private.extra"), null);
});

test("lane ids accept high-precision kernels", () => {
  for (const kernel of ["e8-hp", "e8-e8"]) {
    const parsed = parseLaneId(`${kernel}.v1.d64.b8.q6.r10`);
    assert.equal(parsed.lane_id, `${kernel}.v1.d64.b8.q6.r10`);
    assert.equal(parsed.kernel, kernel);
    assert.equal(parsed.residual_bits, 10);
    assert.equal(parseLaneId(`${kernel}.v1.d64.b8.q6.r2`).residual_bits, 2);
    assert.equal(parseLaneId(`${kernel}.v1.d64.b8.q6.r16`).residual_bits, 16);
    assert.equal(parseLaneId(`${kernel}.v1.d64.b8.q6.r1`), null);
    assert.equal(parseLaneId(`${kernel}.v1.d64.b8.q6.r17`), null);
    assert.equal(parseLaneId(`${kernel}.v1.d64.b8.q6.r010`), null);
    assert.equal(parseLaneId(`${kernel}.v1.d60.b8.q6.r10`), null);
    assert.equal(parseLaneId(`${kernel}.v1.d64.b4.q6.r10`), null);
  }
  const searched = parseLaneId("e8-e8.v1.d64.b8.q6.r10.search-v1-ivf-c64-n8-rexact");
  assert.equal(searched.kernel, "e8-e8");
  assert.equal(searched.search.policy, "ivf");
});

test("receipt normalization keeps opt-in high-recall flag and rows", () => {
  const normal = normalizeReceipt(example);
  assert.equal("high_recall" in normal.receipt.corpus, false);

  const payload = structuredClone(example);
  payload.task_id = "local-synthetic-62";
  payload.corpus.lanes = 62;
  payload.corpus.high_recall = true;
  payload.rows = [
    {
      lane_id: "e8-hp.v1.d64.b8.q6.r14",
      kernel: "e8-hp",
      bytes: 165,
      runs: 5,
      pareto_runs: 5,
      mse: 1e-12,
      recall_at_10: 1.0,
    },
    {
      lane_id: "e8-e8.v1.d64.b8.q6.r16",
      kernel: "e8-e8",
      bytes: 182,
      runs: 5,
      pareto_runs: 5,
      mse: 1e-13,
      recall_at_10: 1.0,
    },
  ];
  payload.pareto_ids = payload.rows.map((row) => row.lane_id);
  payload.best_bytes = { lane_id: payload.rows[0].lane_id, bytes: 165 };
  const { receipt, errors } = normalizeReceipt(payload);
  assert.deepEqual(errors, []);
  assert.equal(receipt.corpus.high_recall, true);
  assert.equal(receipt.rows.length, 2);
  assert.equal(receipt.best_bytes.kernel, "e8-hp");

  const bad = structuredClone(payload);
  bad.corpus.high_recall = "yes";
  assert.match(
    normalizeReceipt(bad).errors.join("; "),
    /corpus\.high_recall must be a boolean/,
  );
});

test("receipt normalization keeps transform and outlier corpus metadata", () => {
  const transformed = structuredClone(example);
  const suffix = ".t1-hadamard-s123";
  transformed.corpus.transform = "hadamard";
  transformed.corpus.transform_seed = 123;
  transformed.corpus.outlier_dims = 8;
  transformed.corpus.outlier_scale = 8;
  for (const row of transformed.rows) row.lane_id += suffix;
  transformed.pareto_ids = transformed.pareto_ids.map((id) => id + suffix);
  transformed.best_bytes.lane_id += suffix;
  const { receipt, errors } = normalizeReceipt(transformed);
  assert.deepEqual(errors, []);
  assert.equal(receipt.corpus.transform, "hadamard");
  assert.equal(receipt.corpus.transform_seed, 123);
  assert.equal(receipt.corpus.outlier_dims, 8);
  assert.equal(receipt.corpus.outlier_scale, 8);
});

test("readiness reports a degraded store without the KV binding", async () => {
  const response = await onRequestGet({ request: get() });
  assert.equal(response.status, 200);
  const ready = await response.json();
  assert.equal(ready.schema, STORE_SCHEMA);
  assert.equal(ready.status, "degraded");
  assert.equal(ready.kv_bound, false);
  assert.equal(ready.max_body_bytes, MAX_BODY_BYTES);
  assert.equal(ready.max_runs, MAX_RUNS);
  assert.equal(ready.ttl_seconds, RECEIPT_TTL_SECONDS);
});

test("the LANE_GRID_ENABLED kill switch disables readiness and writes", async () => {
  const kv = fakeKV();
  const env = { MYCELIUM_LANE_EDGE_KV: kv, LANE_GRID_ENABLED: "false" };
  const ready = await (await onRequestGet({ request: get(), env })).json();
  assert.equal(ready.enabled, false);
  assert.equal(ready.status, "disabled");
  const response = await onRequestPost({ request: post(body(example)), env });
  assert.equal(response.status, 503);
  assert.equal((await response.json()).error, "grid disabled");
  assert.equal(kv.puts.length, 0);
});

test("receipt id matches the committed edge canonical hash", async () => {
  const { receipt, errors } = normalizeReceipt(example);
  assert.deepEqual(errors, []);
  const canonical = canonicalJson(receipt);
  assert.equal(await receiptId(canonical), EXAMPLE_ID);
});

test("device calibration is stored but excluded from the receipt id", async () => {
  const calibrated = structuredClone(example);
  calibrated.calibration = {
    kind: "float32-dot-64x1000",
    ops: 1000,
    dim: 64,
    elapsed_ms: 2.5,
  };
  const { receipt, errors } = normalizeReceipt(calibrated);
  assert.deepEqual(errors, []);
  assert.equal(receipt.calibration.elapsed_ms, 2.5);
  assert.equal(
    await receiptId(canonicalJson(receiptIdPayload(receipt))),
    EXAMPLE_ID,
    "hardware timing must not split otherwise identical receipts",
  );

  const kv = fakeKV();
  const response = await onRequestPost({
    request: post(body(calibrated)),
    env: { MYCELIUM_LANE_EDGE_KV: kv },
  });
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.receipt_id, EXAMPLE_ID);
  const put = kv.puts.find((entry) => entry.key === `${KEY_PREFIX}${EXAMPLE_ID}`);
  const stored = JSON.parse(put.value);
  assert.deepEqual(stored.calibration, calibrated.calibration);

  const bad = structuredClone(calibrated);
  bad.calibration.elapsed_ms = 0;
  assert.match(normalizeReceipt(bad).errors.join("; "), /calibration\.elapsed_ms/);
});

test("stores one normalized receipt under a namespaced key with a TTL", async () => {
  const kv = fakeKV();
  const response = await onRequestPost({ request: post(body(example)), env: { MYCELIUM_LANE_EDGE_KV: kv } });
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.schema, STORE_SCHEMA);
  assert.equal(result.status, "stored");
  assert.equal(result.duplicate, false);
  assert.match(result.receipt_id, new RegExp(`^[0-9a-f]{${RECEIPT_ID_LENGTH}}$`));
  assert.equal(result.receipt_id, EXAMPLE_ID);

  const receiptPuts = kv.puts.filter((entry) => entry.key === `${KEY_PREFIX}${EXAMPLE_ID}`);
  assert.equal(receiptPuts.length, 1);
  const put = receiptPuts[0];
  assert.equal(put.options.expirationTtl, RECEIPT_TTL_SECONDS);
  const ratePut = kv.puts.find((entry) => entry.key.startsWith(RATE_PREFIX));
  assert.ok(ratePut, "a per-client cooldown key is written");
  assert.equal(ratePut.options.expirationTtl, RECEIPT_COOLDOWN_SECONDS);

  const stored = JSON.parse(put.value);
  assert.equal(stored.network, false);
  assert.equal(stored.verification, false);
  assert.equal(stored.rows.length, 2);
  assert.equal(stored.rows[0].lane_id, "d4.v1.d64.b4.q6");
  assert.equal(stored.rows[0].fit_ms, undefined, "unverified extras are dropped");
  assert.equal(stored.rows[0].search_ms, undefined);
  assert.deepEqual(stored.best_bytes, {
    lane_id: "d4.v1.d64.b4.q2",
    kernel: "d4",
    bytes: 16,
  });
});

test("a duplicate submission is idempotent and does not rewrite the key", async () => {
  const kv = fakeKV();
  const env = { MYCELIUM_LANE_EDGE_KV: kv };
  const first = await (await onRequestPost({ request: post(body(example)), env })).json();
  const second = await (await onRequestPost({ request: post(body(example)), env })).json();
  assert.equal(second.receipt_id, first.receipt_id);
  assert.equal(second.duplicate, true);
  assert.equal(kv.puts.filter((entry) => entry.key === `${KEY_PREFIX}${EXAMPLE_ID}`).length, 1);
  assert.deepEqual(second.receipt, first.receipt);
});

test("allows the canonical and direct-origin preflight", async () => {
  const options = await onRequestOptions();
  assert.equal(options.status, 204);
  assert.equal(options.headers.get("access-control-allow-origin"), "*");
  assert.match(options.headers.get("access-control-allow-methods"), /POST/);
});

test("rate-limits a second distinct receipt from the same client", async () => {
  const kv = fakeKV();
  const env = { MYCELIUM_LANE_EDGE_KV: kv };
  const first = await onRequestPost({ request: post(body(example)), env });
  assert.equal(first.status, 200);
  const second = structuredClone(example);
  second.elapsed_ms = 1850;
  const response = await onRequestPost({ request: post(body(second)), env });
  assert.equal(response.status, 429);
  assert.equal(response.headers.get("retry-after"), String(RECEIPT_COOLDOWN_SECONDS));
  assert.equal((await response.json()).error, "cooldown");
});

test("the receipt id is stable across key order and whitespace but not across metrics", async () => {
  const { rows, ...rest } = example;
  const reordered = JSON.stringify(
    {
      ...Object.fromEntries(Object.entries(rest).reverse()),
      rows: rows.map((row) => Object.fromEntries(Object.entries(row).reverse())),
    },
    null,
    2,
  );
  const first = await (
    await onRequestPost({ request: post(body(example)), env: { MYCELIUM_LANE_EDGE_KV: fakeKV() } })
  ).json();
  const again = await (
    await onRequestPost({ request: post(reordered), env: { MYCELIUM_LANE_EDGE_KV: fakeKV() } })
  ).json();
  assert.equal(again.receipt_id, first.receipt_id);

  const tampered = structuredClone(example);
  tampered.rows[0].mse += 1;
  const changed = await (
    await onRequestPost({ request: post(body(tampered)), env: { MYCELIUM_LANE_EDGE_KV: fakeKV() } })
  ).json();
  assert.notEqual(changed.receipt_id, first.receipt_id);
});

test("GET returns the stored receipt by id and bounds unknown ids", async () => {
  const kv = fakeKV();
  const env = { MYCELIUM_LANE_EDGE_KV: kv };
  await onRequestPost({ request: post(body(example)), env });

  const found = await onRequestGet({ request: get(EXAMPLE_ID), env });
  assert.equal(found.status, 200);
  const result = await found.json();
  assert.equal(result.status, "found");
  assert.equal(result.receipt_id, EXAMPLE_ID);
  assert.equal(result.receipt.rows.length, 2);

  const missing = await onRequestGet({ request: get("0".repeat(RECEIPT_ID_LENGTH)), env });
  assert.equal(missing.status, 404);

  assert.equal((await onRequestGet({ request: get("ABCDEF"), env })).status, 400);
  assert.equal((await onRequestGet({ request: get("a".repeat(4096)), env })).status, 400);
});

test("rejects a network receipt, a false verification claim, and a legacy shape", async () => {
  const kv = fakeKV();
  const env = { MYCELIUM_LANE_EDGE_KV: kv };
  const networked = structuredClone(example);
  networked.network = true;
  assert.equal((await onRequestPost({ request: post(body(networked)), env })).status, 400);

  const claimed = structuredClone(example);
  claimed.verification = true;
  assert.equal((await onRequestPost({ request: post(body(claimed)), env })).status, 400);

  const legacy = { type: "done", rows: example.rows, runs: 1 };
  const response = await onRequestPost({ request: post(body(legacy)), env });
  assert.equal(response.status, 400);
  assert.match((await response.json()).errors.join(" "), /schema/);

  assert.equal(kv.puts.length, 0);
});

test("rejects unbounded runs without recomputing", async () => {
  const env = { MYCELIUM_LANE_EDGE_KV: fakeKV() };
  const tooMany = structuredClone(example);
  tooMany.runs = MAX_RUNS + 1;
  tooMany.corpus.runs = tooMany.runs;
  tooMany.rows = tooMany.rows.map((row) => ({ ...row, runs: tooMany.runs }));
  const response = await onRequestPost({ request: post(body(tooMany)), env });
  assert.equal(response.status, 400);
  assert.match((await response.json()).errors.join(" "), /runs must be 1\.\.10/);

  const zero = structuredClone(example);
  zero.runs = 0;
  zero.corpus.runs = 0;
  zero.rows = zero.rows.map((row) => ({ ...row, runs: 0, pareto_runs: 0 }));
  assert.equal((await onRequestPost({ request: post(body(zero)), env })).status, 400);
});

test("rejects invalid and non-canonical lane ids", () => {
  for (const id of [
    "d4.v1.d64.b4.q9",
    "d4.v1.d64.b4.q1",
    "d4.v1.d64.b8.q2",
    "d4.v1.d064.b4.q2",
    "e8.v1.d64.b8.q5",
    "e8.v1.d64.b8.q5.r1",
    "e8.v1.d64.b8.q5.r0",
    "d4.v1.d64.b4.q2.r0",
    "x8.v1.d64.b8.q5.r5",
    "d4.v1.d62.b4.q2",
    "d4.v2.d64.b4.q2",
  ]) {
    assert.equal(parseLaneId(id), null, `${id} must be rejected`);
  }
  for (const id of ["d4.v1.d64.b4.q2", "e8.v1.d64.b8.q5.r5", "d4.v1.d16.b4.q8"]) {
    assert.equal(parseLaneId(id)?.lane_id, id);
  }
  for (const spec of laneSpecs(64)) {
    assert.equal(parseLaneId(laneId(spec))?.lane_id, laneId(spec));
  }
});

test("rejects malformed rows, duplicates, and dangling pareto ids", async () => {
  const env = { MYCELIUM_LANE_EDGE_KV: fakeKV() };
  const cases = [
    (payload) => { payload.rows[0].lane_id = "d4.v1.d64.b4.q9"; },
    (payload) => { payload.rows[0].lane_id = payload.rows[1].lane_id; },
    (payload) => { payload.rows[0].bytes = 0; },
    (payload) => { payload.rows[0].mse = Number.NaN; },
    (payload) => { payload.rows[0].recall_at_10 = 1.5; },
    (payload) => { payload.rows[0].runs = 4; },
    (payload) => { payload.rows[0].pareto_runs = 6; },
    (payload) => { payload.pareto_ids = ["e8.v1.d64.b8.q6.r5"]; },
    (payload) => { payload.pareto_ids = [payload.rows[0].lane_id, payload.rows[0].lane_id]; },
    (payload) => { payload.rows = []; },
    (payload) => { payload.corpus.dim = 60; },
    (payload) => { payload.best_bytes = { lane_id: "nope", bytes: 1 }; },
  ];
  for (const mutate of cases) {
    const payload = structuredClone(example);
    mutate(payload);
    const response = await onRequestPost({ request: post(body(payload)), env });
    assert.equal(response.status, 400, mutate.toString());
    const result = await response.json();
    assert.equal(result.status, "invalid");
    assert.ok(result.errors.length > 0);
  }

  const tooManyRows = structuredClone(example);
  tooManyRows.rows = Array.from({ length: MAX_ROWS + 1 }, (_, index) => ({
    ...example.rows[index % 2],
  }));
  tooManyRows.pareto_ids = [];
  assert.equal(
    (await onRequestPost({ request: post(body(tooManyRows)), env })).status,
    400,
  );
});

test("never stores a submitted command", async () => {
  const kv = fakeKV();
  const payload = structuredClone(example);
  payload.command = "lane_worker --lane e8.v1.d64.b8.q6.r5";
  payload.exec = "rm -rf /";
  const response = await onRequestPost({
    request: post(body(payload)),
    env: { MYCELIUM_LANE_EDGE_KV: kv },
  });
  assert.equal(response.status, 200);
  const stored = kv.puts[0].value;
  assert.doesNotMatch(stored, /lane_worker|rm -rf/);
  assert.equal(JSON.parse(stored).command, undefined);
});

test("rejects a non-JSON content type", async () => {
  const response = await onRequestPost({
    request: post(body(example), { headers: { "content-type": "text/plain" } }),
    env: { MYCELIUM_LANE_EDGE_KV: fakeKV() },
  });
  assert.equal(response.status, 415);
});

test("enforces the 256 KiB cap on declared, multibyte, and streamed bodies", async () => {
  const env = { MYCELIUM_LANE_EDGE_KV: fakeKV() };

  const declared = await onRequestPost({
    request: post(body(example), { headers: { "content-length": String(MAX_BODY_BYTES + 1) } }),
    env,
  });
  assert.equal(declared.status, 413);

  const text = JSON.stringify({ ...example, padding: "\u4e00".repeat(100000) });
  assert.ok(text.length < MAX_BODY_BYTES, "precondition: under the UTF-16 cap");
  assert.ok(Buffer.byteLength(text) > MAX_BODY_BYTES, "precondition: over the byte cap");
  const multibyte = await onRequestPost({
    request: post(text, { headers: { "content-length": "" } }),
    env,
  });
  assert.equal(multibyte.status, 413);

  let pulled = 0;
  const huge = new Uint8Array(4 * 1024 * 1024).fill(0x20);
  const streamed = await onRequestPost({
    request: post(streamOf(huge, 16 * 1024, (n) => { pulled += n; }), { headers: { "content-length": "" } }),
    env,
  });
  assert.equal(streamed.status, 413);
  assert.ok(pulled < huge.length, `read the whole body (${pulled} bytes)`);
  assert.ok(pulled <= MAX_BODY_BYTES + 4 * 16 * 1024, `read too far: ${pulled} bytes`);
});

test("rejects invalid UTF-8 with 400 instead of a lossy decode", async () => {
  const response = await onRequestPost({
    request: post(new Uint8Array([0x7b, 0xff, 0xfe, 0x7d])),
    env: { MYCELIUM_LANE_EDGE_KV: fakeKV() },
  });
  assert.equal(response.status, 400);
});

test("fails closed when the KV binding is absent or throws", async () => {
  const payload = body(example);
  assert.equal((await onRequestPost({ request: post(payload) })).status, 503);
  assert.equal((await onRequestPost({ request: post(payload), env: {} })).status, 503);
  assert.equal((await onRequestGet({ request: get(EXAMPLE_ID), env: {} })).status, 503);

  const readDown = {
    async get() { throw new Error("kv down"); },
    async put() { throw new Error("kv down"); },
  };
  const readFailure = await onRequestPost({ request: post(payload), env: { MYCELIUM_LANE_EDGE_KV: readDown } });
  assert.equal(readFailure.status, 503);
  assert.deepEqual(await readFailure.json(), { error: "receipt store unavailable" });

  const writeDown = {
    async get() { return null; },
    async put() { throw new Error("kv down"); },
  };
  assert.equal(
    (await onRequestPost({ request: post(payload), env: { MYCELIUM_LANE_EDGE_KV: writeDown } })).status,
    503,
  );
  assert.equal((await onRequestGet({ request: get(EXAMPLE_ID), env: { MYCELIUM_LANE_EDGE_KV: readDown } })).status, 503);

  const oversized = {
    async get() { return "x".repeat(MAX_BODY_BYTES + 1); },
    async put() {},
  };
  assert.equal((await onRequestGet({ request: get(EXAMPLE_ID), env: { MYCELIUM_LANE_EDGE_KV: oversized } })).status, 503);
});

test("accepts a full 56-lane one-run receipt", async () => {
  const rows = laneSpecs(64).map((spec) => ({
    lane_id: laneId(spec),
    bytes: spec.kernel === "d4" ? 48 : 93,
    runs: 1,
    pareto_runs: 1,
    mse: 0.5,
    recall_at_10: 0.9,
  }));
  const payload = {
    schema: JOB_SCHEMA,
    task_id: "local-synthetic-56",
    codec_version: "0.1.0",
    network: false,
    verification: false,
    runs: 1,
    corpus: { source: "synthetic-local-seed-39", dim: 64, train: 192, queries: 64, seed: 39, lanes: 56, runs: 1 },
    rows,
    pareto_ids: rows.map((row) => row.lane_id),
    best_bytes: { lane_id: rows[0].lane_id, bytes: rows[0].bytes },
  };
  const kv = fakeKV();
  const response = await onRequestPost({
    request: post(body(payload)),
    env: { MYCELIUM_LANE_EDGE_KV: kv },
  });
  assert.equal(response.status, 200);
  const receiptPut = kv.puts.find((entry) => entry.key.startsWith(KEY_PREFIX));
  assert.ok(receiptPut);
  const stored = JSON.parse(receiptPut.value);
  assert.equal(stored.rows.length, 56);
  assert.ok(Buffer.byteLength(receiptPut.value) < MAX_BODY_BYTES);
});

test("legacy LANE_EDGE_KV binding remains accepted", async () => {
  const env = { LANE_EDGE_KV: fakeKV() };
  const ready = await (await onRequestGet({ request: get(), env })).json();
  assert.equal(ready.kv_bound, true);
  assert.equal(ready.status, "ready");
});
