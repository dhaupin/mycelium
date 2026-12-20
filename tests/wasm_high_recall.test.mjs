import assert from 'node:assert/strict';
import test from 'node:test';

test(
    'WASM exports execute against golden fixtures and conformance lanes',
    {
        skip: process.env.MYCELIUM_WASM_DIR
            ? false
            : 'MYCELIUM_WASM_DIR is not set; the rust CI job builds and runs it',
    },
    async () => {
        const { runChecks } = await import('../experiments/rust_wasm_check.mjs');
        const summary = await runChecks(process.env.MYCELIUM_WASM_DIR);
        assert.equal(summary.ok, true);
        assert.deepEqual(
            Object.keys(summary.conformance_lanes).sort(),
            ['d4_6', 'e8_6_5', 'e8_7_5', 'e8_e8_6_10', 'e8_hp_6_10']
        );
        assert.equal(
            summary.conformance_lanes.e8_hp_6_10.lane_id,
            'e8-hp.v1.d64.b8.q6.r10'
        );
        assert.equal(
            summary.conformance_lanes.e8_e8_6_10.lane_id,
            'e8-e8.v1.d64.b8.q6.r10'
        );
        assert.equal(summary.conformance_lanes.e8_hp_6_10.code_nbytes, 133);
        assert.equal(summary.conformance_lanes.e8_e8_6_10.code_nbytes, 134);
        assert.deepEqual(summary.golden_fixtures['packed-residual-e8-hp'], {
            cases: 9,
            vectors: 18,
        });
        assert.deepEqual(summary.golden_fixtures['packed-residual-e8-e8'], {
            cases: 9,
            vectors: 18,
        });
        assert.equal(summary.counts.conformance_lanes, 5);
        assert.equal(summary.counts.conformance_vectors, 30);
        assert.equal(summary.counts.golden_cases, 18);
        assert.equal(summary.counts.golden_vectors, 36);
        assert.equal(summary.counts.base_cases, 3);
        assert.equal(summary.counts.roundtrip_cases, 2);
        assert.ok(summary.counts.struct_calls > 0);
        assert.ok(summary.counts.free_calls > 0);
        assert.ok(summary.counts.struct_error_calls > 0);
        assert.ok(summary.counts.free_error_calls > 0);
        assert.ok(summary.roundtrips['packed-residual-e8-hp'].mse < 1e-2);
        assert.ok(summary.roundtrips['packed-residual-e8-e8'].mse < 1e-2);
    }
);
