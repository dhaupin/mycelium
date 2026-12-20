import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { MAX_BODY_BYTES, laneId, onRequestGet, onRequestOptions, onRequestPost, specHash, validatePayload } from "../web/functions/api/lanes/validate.js";
import * as laneModule from "../web/functions/api/lanes/_lane.js";
import * as receiptModule from "../web/functions/api/lanes/receipts.js";

const submission = JSON.parse(
  readFileSync(new URL("../labs/data/lane_submission_example.json", import.meta.url)),
);

test("edge validate and receipts share one kernel table and helpers", async () => {
  assert.equal(laneId, laneModule.laneId);
  assert.equal(specHash, laneModule.specHash);
  assert.equal(receiptModule.parseLaneId, laneModule.parseLaneId);
  assert.equal(receiptModule.canonicalJson, laneModule.canonicalJson);
  assert.deepEqual(laneModule.KERNEL_NAMES, ["d4", "e8", "e8-hp", "e8-e8"]);
  for (const kernel of laneModule.KERNEL_NAMES) {
    const entry = laneModule.KERNEL_TABLE[kernel];
    const [baseMin, baseMax] = entry.base_bits;
    assert.equal(entry.block, laneModule.KERNEL_BLOCKS[kernel]);
    assert.equal(entry.family, laneModule.KERNEL_FAMILIES[kernel]);
    assert.equal(entry.codec, laneModule.KERNEL_CODECS[kernel]);
    const residual = entry.residual_bits[1] === 0 ? 0 : entry.residual_bits[0];
    const base = { spec: 1, kernel, dim: 64, base_bits: 6, residual_bits: residual };
    const checked = laneModule.validateKernelFields(kernel, {
      spec: 1,
      dim: 64,
      block: entry.block,
      baseBits: 6,
      residualBits: residual,
    });
    assert.equal(checked.ok, true);
    assert.equal(laneModule.validateKernelFields(kernel, {
      spec: 1,
      dim: 64,
      block: entry.block === 4 ? 8 : 4,
      baseBits: 6,
      residualBits: residual,
    }).ok, false);
    assert.equal(laneModule.validateKernelFields(kernel, {
      spec: 1,
      dim: 64,
      block: entry.block,
      baseBits: baseMin - 1,
      residualBits: residual,
    }).ok, false);
    assert.equal(laneModule.validateKernelFields(kernel, {
      spec: 1,
      dim: 64,
      block: entry.block,
      baseBits: baseMax,
      residualBits: residual,
    }).ok, true);
    assert.equal(laneModule.normalizeSpec(base).kernel, kernel);
  }
});

test("edge canonical hash matches the Python LaneSpec hash", async () => {
  assert.equal(await specHash(submission.spec), submission.spec_hash);
});

test("edge canonical hash matches the Python transform spec hash", async () => {
  const transformSpec = {
    spec: 1,
    kernel: "d4",
    dim: 64,
    block: 4,
    base_bits: 6,
    residual_bits: 0,
    fit: "per-block-center-scale",
    packing: "little-endian-contiguous",
    transform: "hadamard",
    transform_seed: 123,
    transform_spec: 1,
  };
  assert.equal(
    await specHash(transformSpec),
    "88f87832145dd6f050986384ecc47cf0f9d92e0bdc6af8ac7f956e89ce816506",
  );
  const blockedSpec = { ...transformSpec, dim: 60 };
  assert.equal(
    await specHash(blockedSpec),
    "db7448959e72257f558d5a6dc98f12d856470f75d0ecfe8a05fe00d2946322e0",
  );
});

test("edge canonical hash matches Python search and private lane specs", async () => {
  const searchSpec = {
    spec: 1,
    kernel: "e8",
    dim: 64,
    block: 8,
    base_bits: 6,
    residual_bits: 5,
    fit: "per-block-center-scale",
    packing: "little-endian-contiguous",
    search: {
      spec: 1,
      policy: "ivf",
      candidate_budget: 128,
      nprobe: 8,
      rerank: "exact",
    },
  };
  assert.equal(
    await specHash(searchSpec),
    "25e8823cbebace976cbd053548f4f80311dc92ef31156809153d73932d6a0c5d",
  );
  assert.equal(
    laneId(searchSpec),
    "e8.v1.d64.b8.q6.r5.search-v1-ivf-c128-n8-rexact",
  );

  const privateSpec = { ...searchSpec, visibility: "private" };
  assert.equal(
    await specHash(privateSpec),
    "9d22e8fac10eaa8d7c401884b20e0f65aec01effb3eba5d154b3eefcf25797dc",
  );
  assert.equal(
    laneId(privateSpec),
    "e8.v1.d64.b8.q6.r5.search-v1-ivf-c128-n8-rexact.private",
  );

  const submissionWithLane = structuredClone(submission);
  submissionWithLane.spec = privateSpec;
  submissionWithLane.spec_hash = await specHash(privateSpec);
  const receipt = await validatePayload(submissionWithLane);
  assert.equal(receipt.valid, true);
  assert.equal(receipt.lane_id, laneId(privateSpec));
});

test("edge supports high-precision lane kernels and matches Python hashes", async () => {
  const cases = [
    ["e8-hp", 10, "f4aae438088d6d769534014198323a403a013c17d4c119bdef2e1d7b3b7a3b41"],
    ["e8-e8", 10, "0c3274770584f6bbca506f2c6b072d08d23387fd7ae85787e585f2bf3ba93a5f"],
  ];
  for (const [kernel, residualBits, expectedHash] of cases) {
    const normalized = {
      spec: 1,
      kernel,
      dim: 64,
      block: 8,
      base_bits: 6,
      residual_bits: residualBits,
      fit: "per-block-center-scale",
      packing: "little-endian-contiguous",
    };
    assert.equal(await specHash(normalized), expectedHash);
    assert.equal(laneId(normalized), `${kernel}.v1.d64.b8.q6.r${residualBits}`);
    const payload = structuredClone(submission);
    payload.spec = normalized;
    payload.spec_hash = expectedHash;
    const receipt = await validatePayload(payload);
    assert.equal(receipt.valid, true);
    assert.equal(receipt.lane_id, `${kernel}.v1.d64.b8.q6.r${residualBits}`);
  }
  const tooWide = structuredClone(submission);
  tooWide.spec = { ...submission.spec, kernel: "e8-hp", block: 8, residual_bits: 17 };
  assert.equal((await validatePayload(tooWide)).valid, false);
});

test("edge validator accepts a data-only submission", async () => {
  const receipt = await validatePayload(submission);
  assert.equal(receipt.valid, true);
  assert.equal(receipt.status, "measured");
  assert.equal(receipt.lane_id, submission.spec.kernel === "d4" ? "d4.v1.d64.b4.q2" : "");
});

test("edge validator rejects tampering and non-finite metrics", async () => {
  const tampered = structuredClone(submission);
  tampered.spec_hash = "0".repeat(64);
  assert.equal((await validatePayload(tampered)).valid, false);

  const nonFinite = structuredClone(submission);
  nonFinite.metrics.mse = Number.NaN;
  assert.equal((await validatePayload(nonFinite)).valid, false);
});

test("edge handlers return readiness and a bounded receipt", async () => {
  const ready = await onRequestGet();
  assert.equal(ready.status, 200);
  assert.equal((await ready.json()).status, "ready");

  const request = new Request("https://example.test/api/lanes/validate", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(submission),
  });
  const response = await onRequestPost({ request });
  assert.equal(response.status, 200);
  assert.equal((await response.json()).status, "measured");

  const tooLarge = new Request("https://example.test/api/lanes/validate", {
    method: "POST",
    headers: { "content-length": String(MAX_BODY_BYTES + 1) },
    body: "{}",
  });
  assert.equal((await onRequestPost({ request: tooLarge })).status, 413);
});

test("edge cooldown blocks a second request and denies repeat failures", async () => {
  const { EdgeLimiter } = await import("../web/functions/api/lanes/validate.js");
  const store = new Map();
  const kv = {
    async get(key) { return store.get(key) ?? null; },
    async put(key, value) { store.set(key, value); },
    async delete(key) { store.delete(key); },
  };
  const env = { MYCELIUM_LANE_EDGE_KV: kv };
  const call = () => new Request("https://example.test/api/lanes/validate", {
    method: "POST",
    headers: { "content-type": "application/json", "cf-connecting-ip": "203.0.113.10" },
    body: JSON.stringify(submission),
  });
  assert.equal((await onRequestPost({ request: call(), env })).status, 200);
  assert.equal((await onRequestPost({ request: call(), env })).status, 429);

  const limiter = new EdgeLimiter(null, { cooldownSeconds: 0, failureLimit: 2, denySeconds: 60 });
  assert.equal((await limiter.check("bad-client")).ok, true);
  await limiter.record("bad-client", false);
  await limiter.record("bad-client", false);
  const denied = await limiter.check("bad-client");
  assert.equal(denied.ok, false);
  assert.equal(denied.status, 403);
});

test("edge rejects a non-JSON content type", async () => {
  const request = new Request("https://example.test/api/lanes/validate", {
    method: "POST",
    headers: { "content-type": "text/plain" },
    body: "{}",
  });
  assert.equal((await onRequestPost({ request })).status, 415);
});

test("edge allows the canonical and direct-origin preflight", async () => {
  const options = await onRequestOptions();
  assert.equal(options.status, 204);
  assert.equal(options.headers.get("access-control-allow-origin"), "*");
  assert.match(options.headers.get("access-control-allow-methods"), /POST/);

  const request = new Request("https://example.test/api/lanes/validate", {
    method: "POST",
    headers: { "content-type": "application/json", "cf-connecting-ip": "198.51.100.15" },
    body: JSON.stringify(submission),
  });
  const response = await onRequestPost({ request });
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("access-control-allow-origin"), "*");
});

function isolatedEnv(ip) {
  const store = new Map();
  return {
    ip,
    env: {
      MYCELIUM_LANE_EDGE_KV: {
        async get(key) { return store.get(key) ?? null; },
        async put(key, value) { store.set(key, value); },
        async delete(key) { store.delete(key); },
      },
    },
  };
}

function post(body, ip, headers = {}) {
  const init = {
    method: "POST",
    headers: { "content-type": "application/json", "cf-connecting-ip": ip, ...headers },
    body,
  };
  if (body && typeof body.getReader === "function") init.duplex = "half";
  return new Request("https://example.test/api/lanes/validate", init);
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

test("edge enforces the byte cap on multibyte bodies, not UTF-16 length", async () => {
  // ~195 KB of UTF-8 that fits inside 64 KiB of UTF-16 code units.
  const text = JSON.stringify({ ...submission, padding: "\u4e00".repeat(64000) });
  assert.ok(text.length <= MAX_BODY_BYTES, "precondition: under the UTF-16 cap");
  assert.ok(Buffer.byteLength(text) > MAX_BODY_BYTES * 2, "precondition: over the byte cap");
  const { env, ip } = isolatedEnv("198.51.100.11");
  const response = await onRequestPost({ request: post(text, ip), env });
  assert.equal(response.status, 413);
});

test("edge stops reading an oversized chunked body instead of buffering it", async () => {
  let pulled = 0;
  const body = new Uint8Array(4 * 1024 * 1024).fill(0x20);
  const { env, ip } = isolatedEnv("198.51.100.12");
  const response = await onRequestPost({
    request: post(streamOf(body, 16 * 1024, (n) => { pulled += n; }), ip),
    env,
  });
  assert.equal(response.status, 413);
  assert.ok(pulled < body.length, `read the whole body (${pulled} bytes)`);
  // Allow a small prefetch buffer, but never anywhere near the 4 MiB body.
  assert.ok(pulled <= MAX_BODY_BYTES + 4 * 16 * 1024, `read too far: ${pulled} bytes`);
});

test("edge accepts a valid body without a declared content-length", async () => {
  const bytes = new TextEncoder().encode(JSON.stringify(submission));
  const { env, ip } = isolatedEnv("198.51.100.13");
  const response = await onRequestPost({ request: post(streamOf(bytes), ip), env });
  assert.equal(response.status, 200);
  assert.equal((await response.json()).status, "measured");
});

test("edge rejects invalid UTF-8 with 400 instead of a lossy decode", async () => {
  const { env, ip } = isolatedEnv("198.51.100.14");
  const bad = new Uint8Array([0x7b, 0xff, 0xfe, 0x7d]);
  const response = await onRequestPost({ request: post(bad, ip), env });
  assert.equal(response.status, 400);
});

test("legacy LANE_EDGE_KV binding remains accepted", async () => {
  const store = new Map();
  const env = {
    LANE_EDGE_KV: {
      async get(key) { return store.get(key) ?? null; },
      async put(key, value) { store.set(key, value); },
      async delete(key) { store.delete(key); },
    },
  };
  const request = new Request("https://example.test/api/lanes/validate", {
    method: "POST",
    headers: { "content-type": "application/json", "cf-connecting-ip": "203.0.113.99" },
    body: JSON.stringify(submission),
  });
  assert.equal((await onRequestPost({ request, env })).status, 200);
});
