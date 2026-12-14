/* Generate the committed B1 example report from the same fixed workloads. */
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

import { DEFAULT_SEED, WORKLOADS, runBench } from '../web/public/js/bench-core.mjs';

const output = fileURLToPath(new URL('../labs/data/browser_bench_example.json', import.meta.url));
const packageJson = JSON.parse(
  await readFile(new URL('../package.json', import.meta.url), 'utf8'),
);
const runs = [];
for (const workload of WORKLOADS) {
  runs.push(await runBench({
    workload,
    tier: 1_000,
    seed: DEFAULT_SEED,
    dim: 32,
    queries: 16,
    k: 10,
    memoryBudgetMb: 512,
    codeVersion: packageJson.version,
  }));
}
const example = {
  schema: 'mycelium-browser-bench-example@1',
  label: 'field',
  note: 'Fixed 1k-row workloads on the browser codec/index path. Field observation, not controlled scale evidence. No raw vectors, keys, payloads, identifiers, or full UA.',
  command: 'node experiments/bench_example.mjs',
  seed: DEFAULT_SEED,
  tier: 1_000,
  dim: 32,
  engine_path: 'browser-codec-index',
  runs,
};
await mkdir(dirname(output), { recursive: true });
await writeFile(output, JSON.stringify(example, null, 2) + '\n', 'utf8');
console.log(output);
for (const run of runs) {
  console.log(`${run.workload.padEnd(15)} p50 ${run.latency.p50_ms} ms p95 ${run.latency.p95_ms} ms errors ${run.errors}`);
}
