/* B1 worker. It only runs fixed local workloads and posts aggregate results. */
import { BenchError, runBench } from './bench-core.mjs';

self.onmessage = async (event) => {
  if (!event.data || event.data.type !== 'run') return;
  try {
    const report = await runBench(event.data, (progress) => {
      self.postMessage({ type: 'progress', ...progress });
    });
    self.postMessage({ type: 'done', report });
  } catch (error) {
    const code = error instanceof BenchError ? error.code : 'worker_error';
    self.postMessage({
      type: 'error',
      code,
      message: error && error.message ? error.message : String(error),
      detail: error && error.detail ? error.detail : null,
    });
  }
};
