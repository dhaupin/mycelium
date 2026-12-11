import test from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { bootstrap, PLACEHOLDER } = require('../scripts/npm-bootstrap.cjs')

function withToken(token, fn) {
  const previous = process.env.NPM_TOKEN
  process.env.NPM_TOKEN = token
  try {
    return fn()
  } finally {
    if (previous == null) delete process.env.NPM_TOKEN
    else process.env.NPM_TOKEN = previous
  }
}

function recordingRunner(calls, capture = () => ({ status: 1, stdout: '' })) {
  return {
    run(command, args) {
      calls.push(args)
      return { status: 0 }
    },
    runCapture(command, args) {
      calls.push(args)
      return capture(args)
    }
  }
}

test('the placeholder token is accepted only for a dry run', () => {
  const calls = []
  const runner = recordingRunner(calls)

  withToken(PLACEHOLDER, () => {
    assert.equal(bootstrap([], runner), 2)
    assert.deepEqual(calls, [])
  })
})

test('a dry run runs the gate, pack, and publish dry-run without auth calls', () => {
  const calls = []
  const runner = recordingRunner(calls)

  withToken(PLACEHOLDER, () => {
    assert.equal(bootstrap(['--dry-run'], runner), 0)
  })

  assert.equal(calls.length, 3)
  assert.deepEqual(calls[0].slice(0, 1), ['scripts/check-npm-package.cjs'])
  assert.deepEqual(calls[1].slice(0, 2), ['pack', '--dry-run'])
  assert.equal(calls[2][0], 'publish')
  assert.ok(calls[2].includes('--dry-run'))
  assert.ok(!calls.some((args) => args[0] === 'whoami'))
})

test('a missing child process is a failure, not a successful publish', () => {
  const runner = {
    run: () => ({ status: null, error: new Error('spawn npm ENOENT') }),
    runCapture: () => ({ status: null, error: new Error('spawn npm ENOENT') })
  }

  withToken(PLACEHOLDER, () => {
    assert.equal(bootstrap(['--dry-run'], runner), 1)
  })
})

test('a missing token file is a typed refusal', () => {
  const calls = []
  withToken('', () => {
    assert.equal(bootstrap(['--token-file', '/tmp/no-such-mycelium-token', '--dry-run'], recordingRunner(calls)), 2)
  })
  assert.deepEqual(calls, [])
})

test('a real run refuses a version that already exists', () => {
  const calls = []
  const runner = recordingRunner(calls, (args) => {
    if (args[0] === 'whoami') return { status: 0, stdout: 'dhaupin\n' }
    if (args[0] === 'view') return { status: 0, stdout: '"0.1.0"\n' }
    return { status: 1, stdout: '' }
  })

  withToken('npm_testtoken_0000000000000000', () => {
    assert.equal(bootstrap([], runner), 2)
  })

  assert.deepEqual(calls.map((args) => args[0]), [
    'scripts/check-npm-package.cjs',
    'pack',
    'whoami',
    'view'
  ])
})

test('a real run publishes and verifies a new version', () => {
  const calls = []
  let viewCalls = 0
  const runner = recordingRunner(calls, (args) => {
    if (args[0] === 'whoami') return { status: 0, stdout: 'dhaupin\n' }
    if (args[0] === 'view') {
      viewCalls += 1
      return viewCalls === 1
        ? { status: 1, stdout: '' }
        : { status: 0, stdout: '"0.1.0"\n' }
    }
    return { status: 1, stdout: '' }
  })

  withToken('npm_testtoken_0000000000000000', () => {
    assert.equal(bootstrap([], runner), 0)
  })

  assert.deepEqual(calls.map((args) => args[0]), [
    'scripts/check-npm-package.cjs',
    'pack',
    'whoami',
    'view',
    'publish',
    'view'
  ])
})
