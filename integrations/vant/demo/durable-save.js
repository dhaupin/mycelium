#!/usr/bin/env node
/**
 * T24: save a checksummed MYCS3 snapshot with fsync, reload it, and prove that
 * truncated or bit-flipped copies are rejected.
 *
 *   node integrations/vant/demo/durable-save.js
 */

const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const { MyceliumSnapshot } = require('../lib/mycelium-snapshot');

const HERE = __dirname;
const MYCELIUM_ROOT = path.resolve(HERE, '../../..');
const SOURCE = path.resolve(HERE, 'data/vant-demo.mycs');
const TARGET = path.resolve(HERE, 'data/vant-demo-durable.mycs');
const REPORT_PATH = path.resolve(MYCELIUM_ROOT, 'labs/data/durable_report.json');

async function loadError(file) {
    try {
        await MyceliumSnapshot.load(file);
        return null;
    } catch (error) {
        return error.message;
    }
}

async function main() {
    if (!fs.existsSync(SOURCE)) {
        console.log('building the source snapshot with the read demo');
        execFileSync('node', [path.join(HERE, 'search-snapshot.js')], {
            cwd: MYCELIUM_ROOT,
            stdio: 'inherit'
        });
    }
    fs.mkdirSync(path.dirname(TARGET), { recursive: true });
    const source = await MyceliumSnapshot.load(SOURCE);
    const sourceMagic = fs.readFileSync(SOURCE).subarray(0, 6).toString();

    const durable = source.save(TARGET, { fsync: true });
    const noSyncPath = path.join(os.tmpdir(), `mycelium-nosync-${process.pid}.mycs`);
    const noSync = source.save(noSyncPath, { fsync: false });
    fs.unlinkSync(noSyncPath);

    const reloaded = await MyceliumSnapshot.load(TARGET);
    const targetMagic = fs.readFileSync(TARGET).subarray(0, 6).toString();
    const raw = fs.readFileSync(TARGET);

    const truncatedPath = path.join(os.tmpdir(), `mycelium-truncated-${process.pid}.mycs`);
    fs.writeFileSync(truncatedPath, raw.subarray(0, raw.length - 1));
    const truncatedError = await loadError(truncatedPath);
    fs.unlinkSync(truncatedPath);

    const bitflip = Buffer.from(raw);
    bitflip[bitflip.length - 40] ^= 0xff;
    const bitflipPath = path.join(os.tmpdir(), `mycelium-bitflip-${process.pid}.mycs`);
    fs.writeFileSync(bitflipPath, bitflip);
    const bitflipError = await loadError(bitflipPath);
    fs.unlinkSync(bitflipPath);

    const report = {
        generated_at: new Date().toISOString(),
        source_format: sourceMagic.trim(),
        target_format: targetMagic.trim(),
        checksum: reloaded.checksum,
        count: reloaded.count,
        save_ms_fsync: durable.save_ms,
        save_ms_no_fsync: noSync.save_ms,
        fsync_overhead_ms: Number((durable.save_ms - noSync.save_ms).toFixed(1)),
        load_ms: reloaded.load_ms,
        truncated_rejected: Boolean(truncatedError),
        truncated_error: truncatedError,
        bitflip_rejected: Boolean(bitflipError),
        bitflip_error: bitflipError,
        file_mb: Number((raw.length / 1e6).toFixed(3))
    };
    fs.mkdirSync(path.dirname(REPORT_PATH), { recursive: true });
    fs.writeFileSync(REPORT_PATH, `${JSON.stringify(report, null, 2)}\n`);
    console.log(JSON.stringify(report, null, 2));

    if (targetMagic.trim() !== 'MYCS3' || reloaded.checksum !== 'sha256') {
        throw new Error('durable save did not write a checksummed MYCS3');
    }
    if (!truncatedError || !bitflipError) {
        throw new Error('corrupt snapshots were not rejected');
    }
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
