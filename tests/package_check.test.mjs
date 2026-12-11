import test from 'node:test'
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = fileURLToPath(new URL('..', import.meta.url))

test('the repo package passes the prepublish check', () => {
  const result = spawnSync(process.execPath, ['scripts/check-npm-package.cjs'], {
    cwd: ROOT,
    encoding: 'utf8',
  })
  assert.equal(result.status, 0, result.stderr)
  assert.match(result.stdout, /mycelium-db@0\.1\.0 ok/)
})

test('the prepublish check refuses a different package name', () => {
  const dir = mkdtempSync(join(tmpdir(), 'mycelium-package-check-'))
  writeFileSync(join(dir, 'package.json'), JSON.stringify({
    name: 'another-package',
    version: '0.1.0',
    license: 'MIT',
    publishConfig: { access: 'public' },
    engines: { node: '>=20' },
    main: 'integrations/vant/lib/mycelium-snapshot.js',
    bin: { 'mycelium-db': 'integrations/vant/bin/mycelium-db.js' },
    files: ['integrations/vant/lib/', 'integrations/vant/bin/mycelium-db.js', 'shared/', 'README.md', 'LICENSE'],
  }))
  const result = spawnSync(process.execPath, [join(ROOT, 'scripts/check-npm-package.cjs'), dir], {
    cwd: ROOT,
    encoding: 'utf8',
  })
  assert.equal(result.status, 1)
  assert.match(result.stderr, /expected mycelium-db/)
  rmSync(dir, { recursive: true, force: true })
})
