#!/usr/bin/env node
/**
 * T32: read a MYCS3 snapshot with a delta written by Python, optionally compact.
 *
 *   node integrations/vant/demo/delta-python-read.js <snapshot> [--compact]
 */

const fs = require('fs');
const path = require('path');

const { MyceliumSnapshot } = require('../lib/mycelium-snapshot');

async function main() {
    const target = process.argv[2];
    const compact = process.argv.includes('--compact');
    if (!target) throw new Error('usage: delta-python-read.js <snapshot> [--compact]');
    const snapshot = await MyceliumSnapshot.load(target);
    const count = snapshot.count;
    const keys = snapshot.keys;
    const result = {
        count,
        keys,
        delta_version: snapshot.delta_version,
        delta_records: snapshot.delta_records,
        delta_deletes: snapshot.delta_deletes,
        read_ms: snapshot.load_ms,
        compacted: false,
        delta_removed: false
    };
    if (compact) {
        const saved = snapshot.save(target, { fsync: true });
        result.compacted = true;
        result.delta_removed = saved.delta_removed;
        result.save_ms = saved.save_ms;
        result.final_count = saved.count;
        result.delta_exists = fs.existsSync(`${target}.delta`);
    }
    process.stdout.write(`${JSON.stringify(result)}\n`);
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
