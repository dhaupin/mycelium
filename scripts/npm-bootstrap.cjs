#!/usr/bin/env node
/**
 * scripts/npm-bootstrap.cjs - first npm publish from a normal checkout.
 *
 * The phone lane (`ship-from-download.cjs`) stages a zip download inside Termux.
 * This lane is for a laptop, CI shell, or any machine that already has the repo:
 * it keeps the tree in place, writes a temporary userconfig, runs the same
 * prepublish gate, and publishes `mycelium-db`.
 *
 *   NPM_TOKEN=npm_PLACEHOLDER_0000000000000000 node scripts/npm-bootstrap.cjs --dry-run
 *   NPM_TOKEN=<real-token> node scripts/npm-bootstrap.cjs
 *
 * The placeholder is accepted only with --dry-run. The token is read from the
 * environment (or --token-file), never from argv, and the temporary userconfig
 * is removed in a finally. The script does not print the token.
 */
'use strict'

const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { spawnSync } = require('node:child_process')
const { tokenProblems } = require('./ship-from-download.cjs')

const ROOT = path.resolve(__dirname, '..')
const PACKAGE_NAME = 'mycelium-db'
const PLACEHOLDER = 'npm_PLACEHOLDER_0000000000000000'

function expandHome(p) {
  if (p === '~') return os.homedir()
  return String(p).replace(/^~(?=\/|$)/, os.homedir())
}

function npmBin() {
  return process.platform === 'win32' ? 'npm.cmd' : 'npm'
}

function run(command, args, opts = {}) {
  return spawnSync(command, args, { stdio: 'inherit', ...opts })
}

function runCapture(command, args, opts = {}) {
  return spawnSync(command, args, { encoding: 'utf8', ...opts })
}

function failed(result) {
  return !result || Boolean(result.error) || result.status !== 0
}

function refuse(code, message, fix) {
  process.stderr.write(`bootstrap[${code}]: ${message}\n`)
  if (fix) process.stderr.write(`bootstrap: fix: ${fix}\n`)
  return 2
}

function flagValue(argv, name) {
  const index = argv.indexOf(name)
  return index !== -1 ? argv[index + 1] : undefined
}

function readTokenFile(file) {
  const text = fs.readFileSync(expandHome(file), 'utf8')
  return text.split('\n').map((line) => line.trim()).find((line) => line && !line.startsWith('#'))
}

function bootstrap(argv = process.argv.slice(2), opts = {}) {
  if (argv.includes('--help') || argv.includes('-h')) {
    process.stdout.write(`npm-bootstrap - publish ${PACKAGE_NAME} from this checkout

  NPM_TOKEN=<token> node scripts/npm-bootstrap.cjs [options]

Options:
  --dry-run            run the full gate and npm publish --dry-run
  --token-file <path>  first non-comment line is the npm token
  --otp <code>         one-time password for an interactive 2FA publish
  --tag <tag>          dist-tag (default: latest)
  -h, --help           this text

The placeholder token npm_PLACEHOLDER_0000000000000000 is accepted only with --dry-run.
`)
    return 0
  }

  const dryRun = argv.includes('--dry-run')
  const tokenFile = flagValue(argv, '--token-file')
  const otp = flagValue(argv, '--otp')
  const tag = flagValue(argv, '--tag') || 'latest'
  let token
  if (tokenFile) {
    try {
      token = readTokenFile(tokenFile)
    } catch (error) {
      return refuse('TOKEN_FILE', `cannot read the token file: ${error.message}`, 'pass a readable one-line file or use NPM_TOKEN')
    }
  } else {
    token = process.env.NPM_TOKEN != null ? process.env.NPM_TOKEN : process.env.NPM_SHIP_TOKEN
  }
  const tokenProblem = tokenProblems(token)
  if (tokenProblem) {
    return refuse('BAD_TOKEN', tokenProblem, 'create a granular npm token with publish access and pass it through NPM_TOKEN')
  }
  if (!dryRun && token === PLACEHOLDER) {
    return refuse('PLACEHOLDER_TOKEN', 'the placeholder token cannot publish', 'replace the placeholder with a real npm token')
  }
  if (!/^[A-Za-z0-9._-]+$/.test(tag)) {
    return refuse('BAD_TAG', `invalid dist-tag: ${tag}`, 'use letters, digits, dots, underscores, or dashes')
  }

  let pkg
  try {
    pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'))
  } catch (error) {
    return refuse('BAD_PACKAGE', `cannot read package.json: ${error.message}`, 'run this from a complete mycelium checkout')
  }
  if (pkg.name !== PACKAGE_NAME) {
    return refuse('WRONG_PACKAGE', `package.json is ${pkg.name}, expected ${PACKAGE_NAME}`, 'run this from the mycelium repo root')
  }
  const version = String(pkg.version || '')
  if (!version) {
    return refuse('BAD_VERSION', 'package.json has no version', 'fix package.json before publishing')
  }

  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'mycelium-npm-bootstrap-'))
  const npmrc = path.join(tempDir, '.npmrc')
  const env = { ...process.env, NPM_TOKEN: token, NPM_CONFIG_USERCONFIG: npmrc }
  fs.writeFileSync(npmrc, '//registry.npmjs.org/:_authToken=${NPM_TOKEN}\n', { mode: 0o600 })
  const userconfig = ['--userconfig', npmrc]

  try {
    const gate = (opts.run || run)(process.execPath, ['scripts/check-npm-package.cjs'], { cwd: ROOT, env })
    if (failed(gate)) {
      process.stderr.write('bootstrap: prepublish gate failed; nothing was published\n')
      return gate.status || 1
    }

    const pack = (opts.run || run)(npmBin(), ['pack', '--dry-run', ...userconfig], { cwd: ROOT, env })
    if (failed(pack)) {
      process.stderr.write('bootstrap: npm pack --dry-run failed; nothing was published\n')
      return pack.status || 1
    }

    if (!dryRun) {
      const who = (opts.runCapture || runCapture)(npmBin(), ['whoami', ...userconfig], { cwd: ROOT, env })
      if (failed(who)) {
        process.stderr.write('bootstrap: npm rejected the token; nothing was published\n')
        return who.status || 1
      }
      process.stdout.write(`bootstrap: npm user ${String(who.stdout || '').trim()}\n`)

      const existing = (opts.runCapture || runCapture)(
        npmBin(),
        ['view', `${PACKAGE_NAME}@${version}`, 'version', '--json', ...userconfig],
        { cwd: ROOT, env },
      )
      if (!failed(existing) && String(existing.stdout || '').trim()) {
        return refuse('ALREADY_PUBLISHED', `${PACKAGE_NAME}@${version} already exists`, 'bump package.json and re-run')
      }
    }

    const publishArgs = ['publish', '--access', 'public', '--tag', tag, ...userconfig]
    if (dryRun) publishArgs.push('--dry-run')
    if (otp) publishArgs.push('--otp', otp)
    const publish = (opts.run || run)(npmBin(), publishArgs, { cwd: ROOT, env })
    if (failed(publish)) {
      process.stderr.write('bootstrap: npm publish failed; check the token, 2FA, and ownership\n')
      return publish.status || 1
    }
    if (dryRun) {
      process.stdout.write(`bootstrap: dry-run OK for ${PACKAGE_NAME}@${version} (nothing published)\n`)
      return 0
    }

    const verify = (opts.runCapture || runCapture)(
      npmBin(),
      ['view', `${PACKAGE_NAME}@${version}`, 'version', '--json', ...userconfig],
      { cwd: ROOT, env },
    )
    if (failed(verify)) {
      process.stderr.write(`bootstrap: publish exited 0 but npm view cannot see ${PACKAGE_NAME}@${version}\n`)
      return 1
    }
    process.stdout.write(`bootstrap: PUBLISHED ${PACKAGE_NAME}@${version} (tag ${tag})\n`)
    return 0
  } catch (error) {
    return refuse('BOOTSTRAP_THROW', error && error.message ? error.message : String(error), 'send the output; this is a lane bug')
  } finally {
    try {
      fs.rmSync(tempDir, { recursive: true, force: true })
    } catch { /* best effort; the temp directory contains no token */ }
  }
}

if (require.main === module) {
  process.exit(bootstrap())
}

module.exports = { bootstrap, PACKAGE_NAME, PLACEHOLDER }
