import test from 'node:test'
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const ROOT = fileURLToPath(new URL('..', import.meta.url))

test('the repo package passes the prepublish check', () => {
  const result = spawnSync(process.execPath, ['scripts/check-npm-package.cjs'], {
    cwd: ROOT,
    encoding: 'utf8',
  })
  assert.equal(result.status, 0, result.stderr)
  assert.match(result.stdout, /mycelium-db@\d+\.\d+\.\d+ ok/)
})

test('npm pack ships the Vant connector and adapter', () => {
  const result = spawnSync(
    'npm',
    ['pack', '--dry-run', '--json', '--ignore-scripts'],
    { cwd: ROOT, encoding: 'utf8' }
  )
  assert.equal(result.status, 0, result.stderr)
  const parsed = JSON.parse(result.stdout)
  const entry = Array.isArray(parsed) ? parsed[0] : parsed['mycelium-db']
  const paths = new Set(entry.files.map((file) => file.path))
  for (const rel of [
    'integrations/vant/lib/connectors/mycelium.js',
    'integrations/vant/lib/connectors/mycelium-snapshot.js',
    'integrations/vant/lib/adapters/mycelium.js',
    'integrations/vant/lib/payload-index.js',
    'integrations/vant/lib/payload-filter.js',
    'integrations/vant/lib/sharded-snapshot.js',
    'integrations/vant/lib/mycelium-range.js',
  ]) {
    assert.ok(paths.has(rel), `tarball is missing ${rel}`)
  }
})

test('the package exposes the Vant connector on a subpath', () => {
  const require = createRequire(import.meta.url)
  const { MyceliumConnector } = require('mycelium-db/vant')
  const { MyceliumAdapter } = require('mycelium-db/vant/adapter')
  assert.equal(typeof MyceliumConnector, 'function')
  assert.equal(typeof MyceliumAdapter, 'function')
})

test('doctor fails closed when the sidecar is unreachable', () => {
  const result = spawnSync(
    process.execPath,
    ['integrations/vant/bin/mycelium-db.js', 'doctor', '--url', 'http://127.0.0.1:1', '--json'],
    { cwd: ROOT, encoding: 'utf8' }
  )
  assert.equal(result.status, 3)
  const body = JSON.parse(result.stderr)
  assert.equal(body.ok, false)
  assert.match(body.error, /Python sidecar/)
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
