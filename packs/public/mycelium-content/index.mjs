// Site-owned check-profile pack for the baked Mycelium site. The checks read
// only through the host ctx, so the same rules run from coreforge's shipped
// gate and from a direct poststruct audit.

export const slug = 'mycelium'

const APPS = [
  'Vant', 'Coreforge', 'Monoforge', 'Crashtest', 'Eyestruct', 'Poststruct',
  'Govstruct', 'Memstruct', 'Gamestruct', 'Prestruct', 'Freestruct', 'Gistory',
  'Stegoframe', 'Audithole', 'Migrare', 'Packstruct', 'Creadev.org',
  'Synmergia', 'Tresridge', 'Railyard',
]

const STALE = [
  '890 Python',
  '23 skipped',
  'ready to promote',
  '918-document',
  '1.4.1',
  'ten family apps',
  'MYCS4 is the planned generic container',
  'Not real yet: network shards, replication',
  '0.1.x',
  'nothing hidden',
  'no tracking',
  'ten minutes',
  'search that reranks a short candidate list',
  'each one is stored in 93 bytes',
  '93 B per 64D E8 code',
  'bytes / 64D vector',
  'real holdout recall@10',
  'packed-d4 6-bit',
  'packed-e8 7+5',
  '251.6 -> 4.62 ms',
  '384.5 -> 0.047 ms',
  'SHA-256 checksum over the compressed body',
  'Errors are structured JSON with a code and a message',
  'Every local CLI command has a stable JSON form',
  'Node reads the same file directly',
  'Python and Node read the same bytes',
  'Python and Node read the same portable file',
  'Registry installs at',
  'no background network call after load',
  'Timings are pure Python/numpy on one core',
]

const htmlDocs = (ctx) => (ctx.docs || []).filter((doc) => doc.kind === 'html' && doc.path !== '404.html')
const byPath = (ctx, path) => htmlDocs(ctx).find((doc) => doc.path === path)
const raw = (ctx, doc) => ctx.text(doc.path) || ''
const prose = (ctx, doc) => ctx.prose(doc) || ''
const hit = (doc, message) => [{ page: doc.path, message, level: 'fail' }]

function everyPage(ctx, run) {
  return htmlDocs(ctx).flatMap((doc) => run(doc))
}

export function footerCredit(ctx) {
  return everyPage(ctx, (doc) => {
    const html = raw(ctx, doc)
    const text = prose(ctx, doc)
    const missing = []
    if (!/©\s*\d{4}\s+Creadev\.org/.test(text)) missing.push('Creadev.org copyright')
    if (!html.includes('href="https://creadev.org"')) missing.push('Creadev.org link')
    if (!html.includes('https://www.npmjs.com/package/mycelium-db')) missing.push('npm link')
    if (!html.includes('https://docs.creadev.org/mycelium')) missing.push('docs link')
    return missing.length ? hit(doc, `footer is missing ${missing.join(', ')}`) : []
  })
}

export function suiteApps(ctx) {
  return everyPage(ctx, (doc) => {
    const html = raw(ctx, doc)
    const count = (html.match(/class="apps-menu__link"/g) || []).length
    const missing = APPS.filter((name) => !html.includes(`>${name}<`))
    if (count === APPS.length && !missing.length) return []
    return hit(doc, `suite launcher has ${count} apps${missing.length ? `, missing ${missing.join(', ')}` : ''}`)
  })
}

export function audiencePages(ctx) {
  const expected = {
    'hobbyist/index.html': 'Search your own notes',
    'developer/index.html': 'Choose a lane',
    'agent/index.html': 'Machine-readable',
  }
  return Object.entries(expected).flatMap(([path, heading]) => {
    const doc = byPath(ctx, path)
    return doc && !prose(ctx, doc).includes(heading) ? hit(doc, `missing heading "${heading}"`) : []
  })
}

export function installSurfaces(ctx) {
  const doc = byPath(ctx, 'install/index.html')
  if (!doc) return []
  const html = raw(ctx, doc)
  const commands = [
    'pip install mycelium-db',
    'npm install mycelium-db',
    'cargo add mycelium-db',
    'pip install mycelium-db-native',
    'npx mycelium-db',
    'git clone https://github.com/dhaupin/mycelium.git',
  ]
  const missing = commands.filter((command) => !html.includes(command))
  return missing.length ? hit(doc, `install page is missing ${missing.join(', ')}`) : []
}

export function homeClaims(ctx) {
  const doc = byPath(ctx, 'index.html')
  if (!doc) return []
  const text = prose(ctx, doc)
  const html = raw(ctx, doc)
  const missing = ['Three properties', 'Measured holdout', 'What is real', 'Not yet'].filter((phrase) => !text.includes(phrase))
  missing.push(...['npm', 'PyPI', 'crates.io', 'mycelium-db'].filter((phrase) => !text.includes(phrase) && !html.includes(phrase)))
  const stale = ['ten minutes', '918-document', 'replication, or consensus'].filter((phrase) => text.includes(phrase))
  const out = []
  if (missing.length) out.push(...hit(doc, `home is missing ${missing.join(', ')}`))
  if (stale.length) out.push(...hit(doc, `home reintroduced ${stale.join(', ')}`))
  return out
}

export function scaleCaveats(ctx) {
  const doc = byPath(ctx, 'scale/index.html')
  if (!doc) return []
  const text = prose(ctx, doc)
  const html = raw(ctx, doc)
  const required = ['SIFT1M', 'FAISS', 'recall@10', 's2_baselines.json', 'competitor-parity claim', 'cold', '1.0 s for flat']
  const missing = required.filter((phrase) => !text.includes(phrase) && !html.includes(phrase))
  return missing.length ? hit(doc, `scale page is missing ${missing.join(', ')}`) : []
}

export function legalPages(ctx) {
  const expected = {
    'privacy/index.html': ['localStorage', 'Cloudflare Zaraz', 'Google Analytics 4', 'GA4', '30-day', 'cookie-consent'],
    'terms/index.html': ['MIT', 'Mycelium Network', 'MyceliumDB', 'NOAA', 'not an offer', 'availability guarantee'],
  }
  return Object.entries(expected).flatMap(([path, phrases]) => {
    const doc = byPath(ctx, path)
    if (!doc) return []
    const text = prose(ctx, doc)
    const html = raw(ctx, doc)
    const missing = phrases.filter((phrase) => !text.includes(phrase) && !html.includes(phrase))
    if (text.includes('legal placeholder') || html.includes('legal placeholder')) missing.push('legal placeholder')
    return missing.length ? hit(doc, `${path} is missing ${missing.join(', ')}`) : []
  })
}

export function agentExitCodes(ctx) {
  const doc = byPath(ctx, 'agent/index.html')
  if (!doc) return []
  const html = raw(ctx, doc)
  const missing = ['0', '2', '3', '4', '5'].filter((code) => !html.includes(`>${code}<`))
  return missing.length ? hit(doc, `agent page is missing exit code(s) ${missing.join(', ')}`) : []
}

export function releaseLedger(ctx) {
  const doc = byPath(ctx, 'releases/index.html')
  if (!doc) return []
  const text = prose(ctx, doc)
  const html = raw(ctx, doc)
  const required = ['release ledger', 'Registry snapshot', 'changelog entries', 'mycelium-db', 'mycelium-db-native']
  const missing = required.filter((phrase) => !text.includes(phrase) && !html.includes(phrase))
  if (text.includes('SLSA provenance attestation')) missing.push('unexpected SLSA provenance claim')
  return missing.length ? hit(doc, `release ledger is missing ${missing.join(', ')}`) : []
}

export function sitemapComplete(ctx) {
  const sitemap = ctx.text('sitemap.xml') || ''
  const locs = [...sitemap.matchAll(/<loc>([^<]+)<\/loc>/g)].map((match) => match[1])
  const pages = htmlDocs(ctx)
  const rows = sitemap.split('<url>').slice(1)
  const problems = []
  if (locs.length !== pages.length) problems.push(`${locs.length} loc entries for ${pages.length} pages`)
  if (new Set(locs).size !== locs.length) problems.push('duplicate loc entry')
  if (locs.some((loc) => loc.endsWith('/404'))) problems.push('404 in sitemap')
  if (locs.some((loc) => !loc.startsWith('https://mycelium.creadev.org'))) problems.push('non-canonical loc')
  if (rows.some((row) => !row.includes('<lastmod>'))) problems.push('url without lastmod')
  return problems.length ? [{ page: 'sitemap.xml', message: `sitemap is incomplete: ${problems.join(', ')}`, level: 'fail' }] : []
}

export function themeBoot(ctx) {
  return everyPage(ctx, (doc) => {
    const html = raw(ctx, doc)
    const problems = []
    if (!html.includes('theme-boot.js')) problems.push('missing theme-boot.js')
    if (html.includes('theme-default.js')) problems.push('stale theme-default.js')
    return problems.length ? hit(doc, problems.join(', ')) : []
  })
}

export function staleCopy(ctx) {
  return everyPage(ctx, (doc) => {
    if (doc.path === 'releases/index.html') return []
    const text = prose(ctx, doc)
    const found = STALE.filter((phrase) => text.includes(phrase))
    return found.length ? hit(doc, `stale copy: ${found.join(', ')}`) : []
  })
}

export default {
  slug,
  checks: [
    { id: 'footer-credit', level: 'fail', run: footerCredit },
    { id: 'suite-apps', level: 'fail', run: suiteApps },
    { id: 'audience-pages', level: 'fail', run: audiencePages },
    { id: 'install-surfaces', level: 'fail', run: installSurfaces },
    { id: 'home-claims', level: 'fail', run: homeClaims },
    { id: 'scale-caveats', level: 'fail', run: scaleCaveats },
    { id: 'legal-pages', level: 'fail', run: legalPages },
    { id: 'agent-exit-codes', level: 'fail', run: agentExitCodes },
    { id: 'release-ledger', level: 'fail', run: releaseLedger },
    { id: 'sitemap-complete', level: 'fail', run: sitemapComplete },
    { id: 'theme-boot', level: 'fail', run: themeBoot },
    { id: 'stale-copy', level: 'fail', run: staleCopy },
  ],
}
