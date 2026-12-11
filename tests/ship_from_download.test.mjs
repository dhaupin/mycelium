import test from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { existsSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const require = createRequire(import.meta.url)
const { ship, tokenProblems, defaultTarget, PACKAGE_NAME } = require('../scripts/ship-from-download.cjs')
const TOKEN = `npm_${'a'.repeat(30)}`

function temp(prefix = 'mycelium-ship-') {
  return mkdtempSync(join(tmpdir(), prefix))
}

function packageTree(name = PACKAGE_NAME) {
  const dir = temp()
  writeFileSync(join(dir, 'package.json'), JSON.stringify({ name, version: '0.1.0' }))
  writeFileSync(join(dir, 'package-lock.json'), JSON.stringify({ lockfileVersion: 3, packages: {} }))
  writeFileSync(join(dir, 'README.md'), '# test\n')
  return dir
}

function fakeRun(calls) {
  return (cmd, args, options) => {
    calls.push({ cmd, args, cwd: options.cwd })
    return { status: 0 }
  }
}

test('defaultTarget finds flat or nested download folders', () => {
  const base = temp()
  const flat = join(base, 'mycelium-main')
  const nested = join(flat, 'mycelium-main')
  mkdirSync(nested, { recursive: true })
  writeFileSync(join(flat, 'package.json'), JSON.stringify({ name: PACKAGE_NAME }))
  assert.equal(defaultTarget([join(base, 'missing'), flat, nested]), flat)
  writeFileSync(join(nested, 'package.json'), JSON.stringify({ name: PACKAGE_NAME }))
  assert.equal(defaultTarget([join(base, 'missing'), nested, flat]), nested)
  assert.equal(defaultTarget([join(base, 'missing')]), join(base, 'missing'))
  rmSync(base, { recursive: true, force: true })
})

test('tokenProblems accepts only npm_-prefixed printable tokens', () => {
  assert.equal(tokenProblems(TOKEN), null)
  assert.match(tokenProblems(''), /no token/)
  assert.match(tokenProblems('npm_short'), /too short/)
  assert.match(tokenProblems('ghp_' + 'a'.repeat(30)), /does not start with "npm_"/)
  assert.match(tokenProblems(`npm_${'a'.repeat(20)}\n`), /whitespace/)
})

test('ship stages, installs without dev deps, and dry-runs publish', () => {
  const target = packageTree()
  const root = join(temp(), 'staged')
  const calls = []
  const result = ship({
    target,
    root,
    dryRun: true,
    token: TOKEN,
    run: fakeRun(calls),
    log: () => {},
  })
  assert.equal(result.code, 0)
  assert.equal(calls.length, 2)
  assert.equal(calls[0].cmd, 'npm')
  assert.equal(calls[0].args[0], 'ci')
  assert.ok(calls[0].args.includes('--omit=dev'))
  assert.equal(calls[1].args[0], 'publish')
  assert.ok(calls[1].args.includes('--dry-run'))
  assert.ok(!calls[1].args.includes(TOKEN))
  assert.equal(existsSync(join(root, 'package.json')), true)
  assert.equal(existsSync(join(root, '.npmrc')), false)
  rmSync(target, { recursive: true, force: true })
  rmSync(root, { recursive: true, force: true })
})

test('ship writes only an env-expanded .npmrc and removes it', () => {
  const target = packageTree()
  const root = join(temp(), 'staged')
  const result = ship({
    target,
    root,
    token: TOKEN,
    run: fakeRun([]),
    log: () => {},
  })
  assert.equal(result.code, 0)
  assert.equal(existsSync(join(root, '.npmrc')), false)
  rmSync(target, { recursive: true, force: true })
  rmSync(root, { recursive: true, force: true })
})

test('ship refuses a package that is not mycelium-db', () => {
  const target = packageTree('another-package')
  const result = ship({ target, root: join(temp(), 'staged'), token: TOKEN, run: fakeRun([]), log: () => {} })
  assert.equal(result.code, 2)
  assert.match(result.out.join('\n'), /WRONG_PACKAGE/)
  rmSync(target, { recursive: true, force: true })
})

test('ship refuses shared-storage, home, occupied, and same-tree roots', () => {
  const target = packageTree()
  const shared = ship({ target, root: '/storage/emulated/0/mycelium-main', token: TOKEN, run: fakeRun([]), log: () => {} })
  assert.equal(shared.code, 2)
  assert.match(shared.out.join('\n'), /SHARED_STORAGE_ROOT/)

  const home = ship({ target, root: '~', token: TOKEN, run: fakeRun([]), log: () => {} })
  assert.equal(home.code, 2)
  assert.match(home.out.join('\n'), /HOME_ROOT/)

  const same = ship({ target, root: target, token: TOKEN, run: fakeRun([]), log: () => {} })
  assert.equal(same.code, 2)
  assert.match(same.out.join('\n'), /ROOT_SAME_AS_TARGET/)

  const occupied = temp()
  writeFileSync(join(occupied, 'keep.txt'), 'x')
  const busy = ship({ target, root: occupied, token: TOKEN, run: fakeRun([]), log: () => {} })
  assert.equal(busy.code, 2)
  assert.match(busy.out.join('\n'), /ROOT_OCCUPIED/)

  rmSync(target, { recursive: true, force: true })
  rmSync(occupied, { recursive: true, force: true })
})

test('ship reports a missing npm instead of treating a null status as success', () => {
  const target = packageTree()
  const root = join(temp(), 'staged')
  const result = ship({
    target,
    root,
    token: TOKEN,
    run: () => ({ status: null, error: new Error('spawn npm ENOENT') }),
    log: () => {},
  })
  assert.equal(result.code, 1)
  assert.match(result.out.join('\n'), /failed \(exit spawn\)/)
  rmSync(target, { recursive: true, force: true })
  rmSync(root, { recursive: true, force: true })
})

test('ship refuses a non-npm token after a clean install', () => {
  const target = packageTree()
  const root = join(temp(), 'staged')
  const result = ship({ target, root, token: 'not-a-token', run: fakeRun([]), log: () => {} })
  assert.equal(result.code, 2)
  assert.match(result.out.join('\n'), /BAD_TOKEN/)
  assert.equal(existsSync(root), true)
  rmSync(target, { recursive: true, force: true })
  rmSync(root, { recursive: true, force: true })
})

test('--clean removes only the staged root', () => {
  const target = packageTree()
  const root = join(temp(), 'staged')
  const result = ship({ target, root, token: TOKEN, run: fakeRun([]), log: () => {}, clean: true })
  assert.equal(result.code, 0)
  assert.equal(existsSync(root), false)
  assert.equal(existsSync(target), true)
  rmSync(target, { recursive: true, force: true })
})
