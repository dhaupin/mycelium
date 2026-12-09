/* Local-only browser worker. It never fetches or posts results. */
import {
  buildCorpus,
  exactTopK,
  evaluateLane,
  laneSpecs,
  pareto,
} from './lane-codec.mjs';

self.onmessage = (event) => {
  if (!event.data || event.data.type !== 'run') return;
  const { dim = 64, train = 192, queries = 64, seed = 39 } = event.data;
  const corpus = buildCorpus({ dim, train, queries, seed });
  const truth = exactTopK(corpus.train, corpus.queries, 10);
  const specs = laneSpecs(dim);
  const rows = [];
  const started = performance.now();
  for (let index = 0; index < specs.length; index += 1) {
    rows.push(evaluateLane(specs[index], corpus.train, corpus.queries, truth));
    self.postMessage({
      type: 'progress',
      done: index + 1,
      total: specs.length,
      lane: rows[rows.length - 1],
      elapsed_ms: performance.now() - started,
    });
  }
  const frontier = pareto(rows);
  const bestBytes = rows.reduce((best, row) => (row.bytes < best.bytes ? row : best), rows[0]);
  self.postMessage({
    type: 'done',
    rows,
    pareto_ids: frontier.map((row) => row.lane_id),
    elapsed_ms: performance.now() - started,
    corpus: {
      source: corpus.source,
      dim: corpus.dim,
      train: corpus.train.length,
      queries: corpus.queries.length,
      seed,
    },
    best_bytes: bestBytes,
  });
};
