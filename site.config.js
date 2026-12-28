/**
 * site.config.js - THE site identity, authored once, read everywhere.
 *
 * This is the one file an adopter edits for identity. Everything else derives
 * from it: the JS surfaces import it directly (no generation, no drift), and
 * `npm run sync` fans the non-JS surfaces out of it (web/ssr.config.js,
 * docs/freestruct.config.yml, docs/_config.yml,
 * web/public/site.webmanifest). The brand census gate refuses an identity
 * literal that lives anywhere else, so replacing every identity value is
 * mechanical, not a manual hunt across three languages.
 *
 * Named site.config.js, not mycelium.config.js, on purpose: the config is
 * named for the CONCERN (the site), never the tool. prestruct reads
 * web/ssr.config.js and freestruct discovers docs/freestruct.config.yml - both
 * engine-owned, both DERIVED here. A product-named config would force those
 * engines to depend on this repo; this shape keeps the dependency pointing
 * from shell to engines, never the reverse (the derivation model, PRD 5.1).
 *
 * The docs identity (docs/_config.yml, freestruct.config.yml) and the landing
 * identity (ssr.config.js, webmanifest) come from ONE block below, so
 * the landing and the docs cannot disagree about who they are.
 */
const npmUrl = 'https://www.npmjs.com/package/mycelium-db'

export default {
  // --- identity -----------------------------------------------------------
  name: 'mycelium',
  wordmark: { accent: 'my', rest: 'celium' },
  badge: 'research preview',
  tagline: 'A database engine for geometric vector codes.',
  description:
    'Mycelium is a local vector database and research project built on E8 and D4 lattice codes.',
  url: 'https://mycelium.creadev.org',
  docsOnly: false,
  release: { publishers: ['npm', 'pypi', 'pypi:native', 'crates'], refuseZero: false, cratesPackage: 'mycelium-db', tagTrigger: true, environments: { crates: 'crates-io' } },
  repo: 'https://github.com/dhaupin/mycelium',
  npm: npmUrl,
  author: 'Mycelium contributors',
  license: 'MIT',
  keywords:
    'vector database, E8, D4, Python, Node, Rust, Cloudflare',

  // AI-crawler policy: prestruct writes dist/robots.txt from this block.
  robots: { aeo: { aiBots: 'allow' } },

  // The maker line + org (footer + the docs layout's provenance row).
  maker: { label: 'Creadev.org', url: 'https://creadev.org' },
  org: { name: 'Creadev.org', url: 'https://creadev.org' },

  // --- docs ---------------------------------------------------------------
  // docsUrl is the full public docs URL; docsHost is the Jekyll `url` (the
  // freestruct layer reads host + path separately).
  profile: 'landing',

  mount: {
    path: '/',
    mode: 'root',
  },

  docs: {
    enabled: true,
    title: 'mycelium docs',
    url: 'https://docs.creadev.org/mycelium',
    host: 'https://docs.creadev.org',
    baseurl: '/mycelium',
  },

  // --- theme --------------------------------------------------------------
  // The two axes as data. themeKey/schemeKey are protocol constants shared by
  // the pre-paint bootstrap, both switches, and the docs layout - they are NOT
  // brand, so they stay stable across rebrands.
  layout: {
    kit: 'default',
  },

  theme: {
    pack: 'default',
    themeKey: 'site-theme',
    schemeKey: 'site-paint-scheme',
    defaultMode: 'light',
    defaultScheme: 'bestiary',
  },

  web: {
    mode: 'shell',
  },

  // --- build lifecycle (the site's engine runs inside mycelium) ----------
  build: {
    prebuild: [],
    check: [],
    verify: [],
  },

  // --- performance budget (gzip KB) ----------------------------------------
  performance: {
    jsKb: 200,
    cssKb: 30,
  },

  // --- nav vocabulary -----------------------------------------------------
  // ONE list the header and burger sidebar render from. 'site' = internal
  // route (NavLink-active); 'out' = external surface. The header keeps the
  // GitHub icon and pages/nav.js filters npm and GitHub out of the inline row;
  // the footer renders footerExtras plus npm and Docs, not this list.
  nav: [
    { label: 'Home', to: '/', end: true, group: 'site' },
    { label: 'Install', to: '/install', group: 'site' },
    { label: 'Developer', to: '/developer', group: 'site' },
    { label: 'Agent', to: '/agent', group: 'site' },
    { label: 'Lanes', to: '/lanes', group: 'site' },
    { label: 'Pools', to: '/pools', group: 'site' },
    { label: 'Colony', to: '/colony', group: 'site' },
    { label: 'Community', to: '/community', group: 'site' },
    { label: 'Lab', to: '/lab', group: 'site' },
    { label: 'Ideas', to: '/ideas', group: 'site' },
    { label: 'Docs', href: 'https://docs.creadev.org/mycelium', group: 'out' },
    ...(npmUrl ? [{ label: 'npm', href: npmUrl, group: 'out' }] : []),
    { label: 'GitHub', href: 'https://github.com/dhaupin/mycelium', group: 'out' },
  ],
  // Footer-only extras (legal + provenance). Keep legal labels smaller than
  // the nav; provenance links belong in the footer, not the header.
  footerExtras: [
    { label: 'Releases', href: '/releases' },
    { label: 'Terms', href: '/terms' },
    { label: 'Privacy', href: '/privacy' },
  ],

  // --- suite launcher -----------------------------------------------------
  // One list feeds both headers; the launcher sits LEFT of the burger.
  // The struct family members that carry this site's build, docs, and QA.
  apps: [
    { order: 10, id: 'vant', name: 'Vant', url: 'https://vant.creadev.org', blurb: 'The agent OS that remembers its own work.' },
    { order: 20, id: 'coreforge', name: 'Coreforge', url: 'https://coreforge.creadev.org', blurb: 'The site rig: one config, two surfaces.' },
    { order: 30, id: 'monoforge', name: 'Monoforge', url: 'https://monoforge.creadev.org', blurb: 'The stamp: new, cut, doctor, and lock.' },
    { order: 40, id: 'crashtest', name: 'Crashtest', url: 'https://crashtest.creadev.org', blurb: 'Adversarial in-process QA with named verdicts.' },
    { order: 50, id: 'eyestruct', name: 'Eyestruct', url: 'https://eyestruct.creadev.org', blurb: 'Deterministic look and diff for rendered surfaces.' },
    { order: 60, id: 'poststruct', name: 'Poststruct', url: 'https://poststruct.creadev.org', blurb: 'Audit what shipped: HTML, links, feeds, prose.' },
    { order: 70, id: 'govstruct', name: 'Govstruct', url: 'https://govstruct.creadev.org', blurb: 'The controller layer for suite members.' },
    { order: 80, id: 'memstruct', name: 'Memstruct', url: 'https://memstruct.creadev.org', blurb: 'The memory interchange format and merge contract.' },
    { order: 90, id: 'gamestruct', name: 'Gamestruct', url: 'https://gamestruct.creadev.org', blurb: 'One semantic tree for human and agent lanes.' },
    { order: 100, id: 'prestruct', name: 'Prestruct', url: 'https://prestruct.creadev.org', blurb: 'Build-time prerendering and structured data.' },
    { order: 110, id: 'freestruct', name: 'Freestruct', url: 'https://freestruct.creadev.org', blurb: 'The after-build SEO layer for the baked tree.' },
    { order: 120, id: 'gistory', name: 'Gistory', url: 'https://gistory.creadev.org', blurb: 'The prompt keeper and prototype factory.' },
    { order: 130, id: 'stegoframe', name: 'Stegoframe', url: 'https://stegoframe.creadev.org', blurb: 'A steganography frame for payloads inside images.' },
    { order: 140, id: 'audithole', name: 'Audithole', url: 'https://audithole.creadev.org', blurb: 'A hole to drop an audit through.' },
    { order: 150, id: 'migrare', name: 'Migrare', url: 'https://migrare.creadev.org', blurb: 'A migration tool, parked.' },
    { order: 160, id: 'packstruct', name: 'Packstruct', url: 'https://packstruct.creadev.org', blurb: 'The shared /packs spec and lint CLI.' },
    { order: 170, id: 'creadev', name: 'Creadev.org', url: 'https://creadev.org', blurb: 'The shop and the home site.' },
    { order: 180, id: 'synmergia', name: 'Synmergia', url: 'https://synmergia.com', blurb: 'The reference deployment and declaration graph.' },
    { order: 190, id: 'tresridge', name: 'Tresridge', url: 'https://tresridge.creadev.org', blurb: 'The .tres relation standard.' },
    { order: 200, id: 'railyard', name: 'Railyard', url: 'https://github.com/dhaupin/railyard', blurb: 'The composer that declares and dispatches the suite.' },
  ],

  // --- routes -------------------------------------------------------------
  // One entry per client route in web/src/pages/routes.jsx; drives the sitemap,
  // the prerender list, and the per-page meta. `title`/`description` are the
  // canonical per-route meta; the page component may override via usePageMeta.
  routes: [
    {
      path: '/',
      priority: '1.0',
      changefreq: 'monthly',
      meta: {
        title: 'mycelium - compact vector codes for Python and Node',
        description:
          'A local vector database that stores decodable E8 and D4 codes, with portable MYCS3 snapshots shared by Python and Node.',
      },
    },
    {
      path: '/install',
      priority: '0.9',
      changefreq: 'monthly',
      meta: {
        title: 'Install mycelium-db | Python, Node, Rust',
        description:
          'Install mycelium-db from npm, PyPI, or crates.io, or clone the repository for the examples, experiments, and browser lab.',
      },
    },
    {
      path: '/hobbyist',
      priority: '0.8',
      changefreq: 'monthly',
      meta: {
        title: 'Search your own notes locally | mycelium',
        description:
          'One install, one default setting, and one portable file. Local vector search with no server or account.',
      },
    },
    {
      path: '/developer',
      priority: '0.8',
      changefreq: 'monthly',
      meta: {
        title: 'Choose a lane, prove it, ship it | mycelium',
        description:
          'The MyceliumDB and MyceliumKV API, MYCS3 and MYCD3 formats, codec lanes, and the benchmark harness for Python and Node.',
      },
    },
    {
      path: '/agent',
      priority: '0.8',
      changefreq: 'monthly',
      meta: {
        title: 'Machine-readable local vector DB | mycelium',
        description:
          'Stable JSON commands, explicit exit codes, and no prompts or hidden network calls in the Mycelium CLI.',
      },
    },
    {
      path: '/succession',
      priority: '0.7',
      changefreq: 'monthly',
      meta: {
        title: 'Storage succession proof | mycelium',
        description:
          'One deterministic corpus through exact, D4, E8, chained, sharded, and portable generations, with rollback and tamper rejection.',
      },
    },
    {
      path: '/scale',
      priority: '0.7',
      changefreq: 'monthly',
      meta: {
        title: 'SIFT1M scale and baselines | mycelium',
        description:
          'SIFT1M flat and E8-IVF results beside FAISS, pgvector, and Qdrant on one million 128D vectors.',
      },
    },
    {
      path: '/releases',
      priority: '0.7',
      changefreq: 'weekly',
      meta: {
        title: 'Releases | mycelium',
        description:
          'The release ledger generated from CHANGELOG.md, with published npm, PyPI, native PyPI, and crates.io versions and verification commands.',
      },
    },
    {
      path: '/lanes',
      priority: '0.8',
      changefreq: 'monthly',
      meta: {
        title: 'Lane leaderboard | mycelium',
        description:
          'The fixed synthetic lane frontier, the real 20 Newsgroups LSA holdout, opt-in high-recall lanes, and the promotion dry run.',
      },
    },
    {
      path: '/pools',
      priority: '0.8',
      changefreq: 'weekly',
      meta: {
        title: 'Official pools | mycelium',
        description:
          'Public foray selections for local contribution: the mycelium-pools@1 catalog, local receipts, pool progress, and the colony device view.',
      },
    },
    {
      path: '/colony',
      priority: '0.7',
      changefreq: 'weekly',
      meta: {
        title: 'Colony view | mycelium',
        description:
          'Read a colony roster in the browser over an encrypted Gistory chain: device names, last seen, current shard, claims, and receipts. It is a view, not an authority.',
      },
    },
    {
      path: '/findings',
      priority: '0.7',
      changefreq: 'monthly',
      meta: {
        title: 'Findings and roadmap | mycelium',
        description:
          'Duoprism intersections, Penrose tilings, D4 quantization, higher-dimensional slices, and the negative results that shaped the store.',
      },
    },
    {
      path: '/d4-store',
      priority: '0.8',
      changefreq: 'monthly',
      meta: {
        title: 'The store proof | mycelium',
        description:
          'D4 and E8 index receipts: recall against brute force, candidate fractions, snapshot size, compact codes, and Python/Node parity.',
      },
    },
    {
      path: '/community',
      priority: '0.7',
      changefreq: 'weekly',
      meta: {
        title: 'Community store | mycelium',
        description:
          'A read-only MYCS3 snapshot generated from MyceliumDB: open roster collection, ballot, vote, tally, decision, and receipt records, with no invented voters.',
      },
    },
    {
      path: '/lab',
      priority: '0.7',
      changefreq: 'monthly',
      meta: {
        title: 'Browser lab | mycelium',
        description:
          'Run a local-only E8/D4 lane sweep in a Web Worker: 56 reviewed lanes, opt-in high-recall lanes, exact recall, bytes, and no upload path.',
      },
    },
    {
      path: '/ideas',
      priority: '0.7',
      changefreq: 'monthly',
      meta: {
        title: 'Codec ideas and negative results | mycelium',
        description:
          'Starter lane hypotheses with committed evidence, plus a searchable archive of codec and search experiments that were rejected, reverted, or deferred.',
      },
    },
    {
      path: '/bench',
      priority: '0.7',
      changefreq: 'monthly',
      meta: {
        title: 'Browser benchmark arena | mycelium',
        description:
          'Fixed browser workloads at 1k to 1M rows: p50/p95/p99, QPS, a 512 MiB memory estimate, and opt-in aggregate field reports with no raw vectors.',
      },
    },
    {
      path: '/research',
      priority: '0.8',
      changefreq: 'monthly',
      meta: {
        title: 'Research | mycelium',
        description:
          'The geometry behind Mycelium: Penrose tilings, duoprisms, the 600-cell, D4/E8 lattices, and the findings that survived.',
      },
    },
    {
      path: '/penrose',
      priority: '0.7',
      changefreq: 'monthly',
      meta: {
        title: 'Penrose tiling | mycelium',
        description:
          'A Penrose pentagrid: 4,293 rhombi with five-fold symmetry and a thick/thin ratio near the golden ratio, rendered in an interactive 2D canvas.',
      },
    },
    {
      path: '/duoprism',
      priority: '0.7',
      changefreq: 'monthly',
      meta: {
        title: 'Duoprisms in 4D | mycelium',
        description:
          'Interactive 4D duoprism viewers: half-step and generic rotations of the {5}x{12} duoprism, with their convex intersections and a 600-cell comparison.',
      },
    },
    {
      path: '/duoprism-halfstep-p',
      priority: '0.6',
      changefreq: 'monthly',
      meta: {
        title: '{5}x{12}: half-step (p-plane) | mycelium',
        description:
          'The {5}x{12} duoprism with one plane at half-step: the intersection is the {10}x{12} duoprism, shown in an interactive 4D viewer.',
      },
    },
    {
      path: '/duoprism-halfstep-both',
      priority: '0.6',
      changefreq: 'monthly',
      meta: {
        title: '{5}x{12}: half-step (both planes) | mycelium',
        description:
          'The {5}x{12} duoprism with both planes at half-step: the intersection is the {10}x{24} duoprism, shown in an interactive 4D viewer.',
      },
    },
    {
      path: '/duoprism-generic-6deg',
      priority: '0.6',
      changefreq: 'monthly',
      meta: {
        title: '{5}x{12}: generic 6 degrees | mycelium',
        description:
          'A generic 6-degree rotation of two {5}x{12} duoprisms produces a new 240-vertex polytope, not a duoprism, in an interactive 4D viewer.',
      },
    },
    {
      path: '/600cell',
      priority: '0.6',
      changefreq: 'monthly',
      meta: {
        title: '600-cell | mycelium',
        description:
          'The 600-cell: 120 vertices, the unit quaternions, and a closed multiplication table, shown in an interactive 4D viewer.',
      },
    },
    {
      path: '/24cell',
      priority: '0.6',
      changefreq: 'monthly',
      meta: {
        title: '24-cell | mycelium',
        description:
          'The 24-cell: the Voronoi cell of the D4 lattice, the densest 4D lattice packing, and the geometry behind the D4 quantizer.',
      },
    },
    {
      path: '/d4',
      priority: '0.7',
      changefreq: 'monthly',
      meta: {
        title: 'D4 quantizer | mycelium',
        description:
          'The D4 quantizer: the 24-cell Voronoi cell, the 24 kissing vectors, and exact nearest-point keys in an interactive 4D viewer.',
      },
    },
    {
      path: '/compare120',
      priority: '0.6',
      changefreq: 'monthly',
      meta: {
        title: '120 vertices: 600-cell vs duoprism intersection | mycelium',
        description:
          'The 600-cell and the {5}x{12} duoprism intersection side by side: both have 120 vertices, but they are different polytopes.',
      },
    },
    {
      path: '/kit',
      priority: '0.6',
      changefreq: 'monthly',
      meta: {
        title: 'Style guide - every primitive the shell ships | mycelium',
        description:
          'Color, type, forms, feedback, overlays, media, tooltips, and icons on one page: the theme as a contract you can look at.',
      },
    },
    {
      path: '/terms',
      priority: '0.3',
      changefreq: 'yearly',
      meta: {
        title: 'Terms | mycelium',
        description: 'Terms for this independent site, the MIT software license, acceptable use, public receipts, and the absence of a service warranty.',
      },
    },
    {
      path: '/privacy',
      priority: '0.3',
      changefreq: 'yearly',
      meta: {
        title: 'Privacy | mycelium',
        description: 'What the mycelium site stores locally, how Cloudflare Zaraz and Google Analytics 4 process usage data, and how lane receipts work.',
      },
    },
  ],

  // The static 404 the host serves every miss; the shape + copy match
  // pages/NotFound.jsx so the host-not-found and the hydrate-not-found read
  // as one page, not two.
  notFound: {
    heading: '404',
    body: 'That page does not exist here.',
    primaryCta: { label: 'Back home', href: '/' },
  },
}
