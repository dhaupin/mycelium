#!/usr/bin/env node
/**
 * Copy or check the vendored @creadev.org/qos browser files.
 *
 *   node scripts/vendor_qos.mjs          # copy from node_modules into web/public/js/vendor/creadev-qos
 *   node scripts/vendor_qos.mjs --check  # fail when the vendored copies differ from the installed package
 *
 * The colony client imports these files by relative path so the built site
 * carries them without a bundler step. Keep the file list and the pinned
 * hashes in tests/colony_client.test.mjs in sync when the package version
 * changes.
 */

import { copyFileSync, existsSync, mkdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const sourceDir = join(root, 'node_modules', '@creadev.org', 'qos');
const targetDir = join(root, 'web', 'public', 'js', 'vendor', 'creadev-qos');

// Only the files the browser client needs. retry.js imports clock.js, and
// clock.js re-exports clock-guard.js, so all three travel together.
const FILES = [
  ['dist/retry.js', 'retry.js'],
  ['dist/clock.js', 'clock.js'],
  ['dist/clock-guard.js', 'clock-guard.js'],
  ['dist/timeout.js', 'timeout.js'],
  ['LICENSE', 'LICENSE'],
];

const check = process.argv.includes('--check');

if (!existsSync(join(sourceDir, 'package.json'))) {
  console.error('vendor_qos: @creadev.org/qos is not installed - run `npm ci` first');
  process.exit(2);
}

const pinned = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8')).devDependencies?.['@creadev.org/qos'];
const installed = JSON.parse(readFileSync(join(sourceDir, 'package.json'), 'utf8')).version;
if (pinned !== installed) {
  console.error(`vendor_qos: package.json pins ${pinned}, but node_modules has ${installed} - run \`npm ci\` first`);
  process.exit(2);
}

if (!check) mkdirSync(targetDir, { recursive: true });
let drifted = 0;
for (const [from, to] of FILES) {
  const source = join(sourceDir, from);
  const target = join(targetDir, to);
  if (!check) {
    copyFileSync(source, target);
    console.log(`vendor_qos: copied ${to} (@creadev.org/qos ${installed})`);
    continue;
  }
  const same = existsSync(target) && readFileSync(source).equals(readFileSync(target));
  if (same) {
    console.log(`  ok ${to}`);
  } else {
    drifted += 1;
    console.error(`  drift ${to}`);
  }
}
if (check && drifted > 0) {
  console.error(`vendor_qos: ${drifted} file(s) differ from @creadev.org/qos ${installed} - run \`node scripts/vendor_qos.mjs\``);
  process.exit(1);
}
