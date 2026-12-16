#!/usr/bin/env node
/**
 * Capture and compare the committed eyestruct matrix.
 *
 *   node scripts/eyes.mjs check   # walk every manifest slot, compare bytes
 *   node scripts/eyes.mjs update  # walk, copy candidates into canon, adopt
 *
 * The site must already be built into web/dist. A small Python static server
 * supplies the .mjs MIME type that eyestruct's built-in server does not, so the
 * community reader's dynamic import behaves like production.
 */

import { spawn, spawnSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { existsSync, mkdirSync, readFileSync, copyFileSync } from 'node:fs'
import { get } from 'node:http'
import { createServer } from 'node:net'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const root = join(dirname(fileURLToPath(import.meta.url)), '..')

if (!existsSync(join(root, 'web', 'dist', 'index.html'))) {
  console.error('eyes: web/dist is missing - run `npm run build` first')
  process.exit(2)
}
const fontconfig = join(root, 'labs', '.eyes', 'fonts.conf')
if (process.platform === 'linux' && existsSync(fontconfig) && !process.env.FONTCONFIG_FILE) {
  process.env.FONTCONFIG_FILE = fontconfig
}

const pkg = require.resolve('eyestruct/package.json')
const cli = join(dirname(pkg), 'bin', 'eyestruct.js')
const { manifest } = require('eyestruct')

const mode = process.argv[2]
if (mode !== 'check' && mode !== 'update') {
  console.error('usage: node scripts/eyes.mjs check|update')
  process.exit(2)
}

function run(args) {
  const result = spawnSync(process.execPath, [cli, ...args], {
    cwd: root,
    encoding: 'utf8',
    env: process.env,
  })
  if (result.status !== 0) {
    process.stderr.write(result.stderr || '')
    process.stdout.write(result.stdout || '')
    process.exit(result.status || 1)
  }
  return result.stdout
}

function slotDir(route) {
  const slug = route.path === '/'
    ? 'home'
    : route.path.replace(/[^a-z0-9]+/gi, '-').replace(/^-+|-+$/g, '') || 'page'
  return `${slug}/${route.view}`
}

function freePort() {
  return new Promise((resolve, reject) => {
    const server = createServer()
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address()
      server.close((error) => (error ? reject(error) : resolve(port)))
    })
  })
}

function probe(url) {
  return new Promise((resolve) => {
    const request = get(url, { agent: false }, (response) => {
      response.resume()
      resolve(response.statusCode === 200)
    })
    request.on('error', () => resolve(false))
    request.setTimeout(1000, () => {
      request.destroy()
      resolve(false)
    })
  })
}

async function waitFor(url) {
  for (let attempt = 0; attempt < 100; attempt += 1) {
    if (await probe(url)) return
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  throw new Error(`static server did not answer at ${url}`)
}

async function walk() {
  const port = await freePort()
  const server = spawn(
    process.env.PYTHON || 'python3',
    ['-m', 'http.server', String(port), '--bind', '127.0.0.1', '--directory', 'web/dist'],
    // The walk runs through spawnSync, which blocks this process's event loop.
    // An undrained stderr pipe would fill and stall the single-threaded server.
    { cwd: root, stdio: 'ignore' }
  )
  if (process.env.EYES_DEBUG) console.error(`eyes: serving web/dist on http://127.0.0.1:${port}`)
  try {
    await waitFor(`http://127.0.0.1:${port}/`)
    const stdout = run(['walk', `http://127.0.0.1:${port}`, '--json', '--concurrency', '2'])
    const parsed = JSON.parse(stdout)
    if (!Array.isArray(parsed.rows) || parsed.rows.length === 0) {
      throw new Error('eyestruct walk returned no rows')
    }
    return parsed.rows
  } finally {
    server.kill('SIGTERM')
  }
}

function rel(path) {
  return relative(root, path).split('\\').join('/')
}

const m = manifest.read(root, {})
const rows = await walk()
const failures = []
const changed = []

for (const row of rows) {
  const slot = slotDir(row.route)
  const baseline = join(root, 'labs', '.eyes', slot, 'current.png')
  const candidate = join(root, row.file)
  if (!existsSync(candidate)) {
    failures.push(`${slot}: candidate missing (${row.file})`)
    continue
  }
  const fresh = readFileSync(candidate)
  if (mode === 'update') {
    if (existsSync(baseline) && fresh.equals(readFileSync(baseline))) continue
    mkdirSync(dirname(baseline), { recursive: true })
    copyFileSync(candidate, baseline)
    changed.push(`${slot}/current.png`)
    continue
  }
  if (!existsSync(baseline)) {
    failures.push(`${slot}: no baseline (${rel(baseline)})`)
    continue
  }
  const base = readFileSync(baseline)
  if (!fresh.equals(base)) {
    failures.push(`${slot}: DIFFERS (baseline ${base.length}B, fresh ${fresh.length}B)`)
  }
}

if (mode === 'update') {
  if (changed.length) {
    run(['adopt', ...changed, '--wave', '--note', 'visual baseline refresh for the desktop/mobile dark/light matrix'])
    run(['gate'])
  }
  console.log(`eyes: updated ${changed.length} slot(s) under ${m.pin['browser-image']}`)
} else if (failures.length) {
  console.error(`eyes: ${failures.length} slot(s) failed under ${m.pin['browser-image']}`)
  for (const failure of failures) console.error(`  ${failure}`)
  console.error('candidates are in labs/.eyes-candidates/ - inspect them, then run `npm run eyes:update` if the change is intended')
  process.exit(1)
} else {
  console.log(`eyes: PASS ${rows.length} slot(s) under ${m.pin['browser-image']}`)
}
