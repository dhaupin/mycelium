#!/usr/bin/env node
/**
 * scripts/check-npm-package.cjs - fast, dependency-free prepublish gate.
 *
 * npm publish runs this before packing. It checks the public surface and the
 * tarball allow-list without touching the network or installing anything.
 */
'use strict'

const fs = require('node:fs')
const path = require('node:path')

const REQUIRED_FILES = [
  'README.md',
  'LICENSE',
  'integrations/vant/lib/mycelium-snapshot.js',
  'integrations/vant/lib/connectors/mycelium.js',
  'integrations/vant/lib/connectors/mycelium-snapshot.js',
  'integrations/vant/lib/adapters/mycelium.js',
  'integrations/vant/lib/payload-index.js',
  'integrations/vant/lib/payload-filter.js',
  'integrations/vant/lib/sharded-snapshot.js',
  'integrations/vant/lib/mycelium-range.js',
  'integrations/vant/bin/mycelium-db.js',
  'shared/codec-core.js',
]
const FORBIDDEN_PREFIXES = ['web/', 'tests/', 'labs/', '.github/', 'node_modules/', 'dist/']

function checkPackage(root = path.resolve(__dirname, '..')) {
  const problems = []
  const pkgPath = path.join(root, 'package.json')
  if (!fs.existsSync(pkgPath)) return { ok: false, problems: [`missing ${pkgPath}`] }

  let pkg
  try {
    pkg = JSON.parse(fs.readFileSync(pkgPath, 'utf8'))
  } catch (err) {
    return { ok: false, problems: [`package.json does not parse: ${err.message}`] }
  }

  if (pkg.name !== 'mycelium-db') problems.push(`package name is ${pkg.name}, expected mycelium-db`)
  if (!/^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/.test(String(pkg.version || ''))) {
    problems.push(`version is not semver: ${pkg.version}`)
  }
  if (pkg.license !== 'MIT') problems.push(`license is ${pkg.license}, expected MIT`)
  if (pkg.publishConfig?.access !== 'public') problems.push('publishConfig.access must be public')
  if (pkg.engines?.node !== '>=20') problems.push('engines.node must be >=20')
  if (pkg.main !== 'integrations/vant/lib/mycelium-snapshot.js') {
    problems.push(`main is ${pkg.main}, expected integrations/vant/lib/mycelium-snapshot.js`)
  }
  if (pkg.bin?.['mycelium-db'] !== 'integrations/vant/bin/mycelium-db.js') {
    problems.push('bin.mycelium-db must point at integrations/vant/bin/mycelium-db.js')
  }
  if (pkg.exports?.['./vant'] !== './integrations/vant/lib/connectors/mycelium.js') {
    problems.push('exports["./vant"] must point at the connector')
  }
  if (pkg.exports?.['./vant/adapter'] !== './integrations/vant/lib/adapters/mycelium.js') {
    problems.push('exports["./vant/adapter"] must point at the adapter')
  }
  if (!Array.isArray(pkg.files) || pkg.files.length === 0) {
    problems.push('files allow-list is missing')
  } else {
    for (const entry of pkg.files) {
      const normalized = String(entry).replace(/^\.\//, '')
      if (FORBIDDEN_PREFIXES.some((prefix) => normalized === prefix.slice(0, -1) || normalized.startsWith(prefix))) {
        problems.push(`files allow-list includes private path: ${entry}`)
      }
    }
  }
  for (const rel of REQUIRED_FILES) {
    if (!fs.existsSync(path.join(root, rel))) problems.push(`missing required file: ${rel}`)
  }
  return { ok: problems.length === 0, problems, pkg }
}

if (require.main === module) {
  const result = checkPackage(process.argv[2] ? path.resolve(process.argv[2]) : undefined)
  if (!result.ok) {
    for (const problem of result.problems) process.stderr.write(`package-check: ${problem}\n`)
    process.exit(1)
  }
  process.stdout.write(`package-check: ${result.pkg.name}@${result.pkg.version} ok\n`)
}

module.exports = { checkPackage }
