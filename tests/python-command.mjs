import { spawnSync } from 'node:child_process';

export function pythonCommand() {
  const candidates = [process.env.PYTHON, 'python', 'python3'].filter(Boolean);
  for (const candidate of candidates) {
    const probe = spawnSync(candidate, ['-c', 'import numpy, mycelium'], {
      stdio: 'ignore'
    });
    if (probe.status === 0) return candidate;
  }
  return process.env.PYTHON || 'python3';
}
