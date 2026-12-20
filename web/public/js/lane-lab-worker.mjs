/* Local-only browser worker. It never fetches or posts results. */
import {
  buildCorpus,
  exactTopK,
  evaluateLane,
  pareto,
  sweepSpecs,
  transformVectors,
} from './lane-codec.mjs';

const CALIBRATION_OPS = 1000;
const CALIBRATION_DIM = 64;

function measureCalibration() {
  const left = new Float32Array(CALIBRATION_DIM);
  const right = new Float32Array(CALIBRATION_DIM);
  for (let index = 0; index < CALIBRATION_DIM; index += 1) {
    left[index] = Math.sin(index + 1);
    right[index] = Math.cos(index + 1);
  }
  const started = performance.now();
  let sink = 0;
  for (let op = 0; op < CALIBRATION_OPS; op += 1) {
    let dot = 0;
    for (let index = 0; index < CALIBRATION_DIM; index += 1) {
      dot += left[index] * right[index];
    }
    sink += dot;
  }
  const elapsed = performance.now() - started;
  if (!Number.isFinite(sink)) throw new Error('calibration produced a non-finite result');
  return {
    kind: 'float32-dot-64x1000',
    ops: CALIBRATION_OPS,
    dim: CALIBRATION_DIM,
    elapsed_ms: Number(elapsed.toFixed(3)),
  };
}

self.onmessage = (event) => {
  if (!event.data || event.data.type !== 'run') return;
  const {
    dim = 64,
    train = 192,
    queries = 64,
    seed = 39,
    runs = 1,
    transform = 'identity',
    transformSeed = 0,
    outlierDims = 0,
    outlierScale = 1,
    highRecall = false,
    codecVersion = 'unknown',
  } = event.data;
  const highRecallOptIn = highRecall === true;
  const totalRuns = Math.max(1, Math.min(1000, Math.floor(Number(runs) || 1)));
  const specs = sweepSpecs(dim, transform, transformSeed, { highRecall: highRecallOptIn });
  const aggregate = new Map();
  const calibration = measureCalibration();
  const started = performance.now();

  for (let run = 0; run < totalRuns; run += 1) {
    const corpus = buildCorpus({
      dim,
      train,
      queries,
      seed: seed + run,
      outlierDims,
      outlierScale,
    });
    const transformed = {
      transform,
      transformSeed,
      transformSpec: 1,
    };
    const truth = exactTopK(
      transformVectors(transformed, corpus.train),
      transformVectors(transformed, corpus.queries),
      10,
    );
    const rows = specs.map((spec) => evaluateLane(spec, corpus.train, corpus.queries, truth));
    const frontier = new Set(pareto(rows).map((row) => row.lane_id));

    for (const row of rows) {
      const entry = aggregate.get(row.lane_id) || {
        lane_id: row.lane_id,
        kernel: row.kernel,
        bytes: row.bytes,
        runs: 0,
        pareto_runs: 0,
        mse_sum: 0,
        recall_sum: 0,
        fit_ms_sum: 0,
        search_ms_sum: 0,
      };
      entry.runs += 1;
      if (frontier.has(row.lane_id)) entry.pareto_runs += 1;
      entry.mse_sum += row.mse;
      entry.recall_sum += row.recall_at_10;
      entry.fit_ms_sum += row.fit_ms;
      entry.search_ms_sum += row.search_ms;
      aggregate.set(row.lane_id, entry);
    }

    self.postMessage({
      type: 'run-progress',
      run: run + 1,
      runs: totalRuns,
      lanes: specs.length,
      frontier: frontier.size,
      elapsed_ms: performance.now() - started,
    });
  }

  const rows = Array.from(aggregate.values())
    .map((entry) => ({
      lane_id: entry.lane_id,
      kernel: entry.kernel,
      bytes: entry.bytes,
      runs: entry.runs,
      pareto_runs: entry.pareto_runs,
      mse: entry.mse_sum / entry.runs,
      recall_at_10: entry.recall_sum / entry.runs,
      fit_ms: entry.fit_ms_sum / entry.runs,
      search_ms: entry.search_ms_sum / entry.runs,
    }))
    .sort((a, b) => b.pareto_runs - a.pareto_runs || a.bytes - b.bytes || a.mse - b.mse);

  const paretoIds = rows
    .filter((row) => row.pareto_runs > 0)
    .map((row) => row.lane_id);
  const bestBytes = rows.reduce((best, row) => (row.bytes < best.bytes ? row : best), rows[0]);
  const corpus = {
    source: outlierDims
      ? `synthetic-outlier-local-seed-${seed}`
      : `synthetic-local-seed-${seed}`,
    dim,
    train,
    queries,
    runs: totalRuns,
    lanes: specs.length,
    seed,
    transform,
    transform_seed: transformSeed,
    outlier_dims: outlierDims,
    outlier_scale: outlierScale,
  };
  if (highRecallOptIn) corpus.high_recall = true;
  self.postMessage({
    type: 'done',
    schema: 'mycelium-browser-job@1',
    task_id: highRecallOptIn ? 'local-synthetic-62' : 'local-synthetic-56',
    codec_version: String(codecVersion),
    network: false,
    verification: false,
    runs: totalRuns,
    calibration,
    rows,
    pareto_ids: paretoIds,
    elapsed_ms: performance.now() - started,
    corpus,
    best_bytes: bestBytes,
  });
};
