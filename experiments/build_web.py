"""Build the committed static site in /web/dist (Cloudflare Pages ready).

Run: python -m experiments.build_web

The output is plain HTML/JS with no build step or server code. Cloudflare Pages
uses ``web`` as the project root and serves ``web/dist`` as the output.
"""

from __future__ import annotations

import html
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np

from mycelium.geometry.duoprism import duoprism
from mycelium.geometry.intersection import hull_edges
from mycelium.geometry.penrose import PHI, penrose_tiling
from mycelium.geometry.regular_polytopes import cell24, cell600
from mycelium.geometry.rotation import isoclinic
from mycelium.viz import save_html, save_penrose_html
from experiments.d4_quantization import build_viewer as build_d4_viewer
from experiments.d4_store import run_benchmark as d4_store_benchmark
from experiments.duoprism_intersection import analyze, rot_xy_zw, viewer as duoprism_viewer
from experiments.og_image import render_og_png
from experiments.task_manifest import build_task_manifest

WEB = Path(__file__).resolve().parent.parent / "web" / "dist"

CSS = """
:root{--bg:#0b0d12;--panel:#11151f;--line:#232a3a;--ink:#cfd6e4;--dim:#7f8ba3;--hi:#e8edf7;
--blue:#4aa3ff;--amber:#ffb347;--green:#8affc1;--pink:#ff5d8f;--violet:#c792ff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
  font:15px/1.65 ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto,monospace}
a{color:var(--blue);text-decoration:none}
a:hover{text-decoration:underline}
nav{position:sticky;top:0;background:rgba(11,13,18,.9);border-bottom:1px solid var(--line);
  padding:12px 24px;display:flex;gap:18px;align-items:center;z-index:10}
nav .brand{font-weight:700;color:var(--hi);letter-spacing:.5px}
nav a{color:var(--dim);font-size:14px}
nav a.active,nav a[aria-current='page']{color:var(--hi)}
.skip{position:absolute;left:-9999px;top:0;background:var(--panel);color:var(--hi);
  border:1px solid var(--line);border-radius:8px;padding:8px 12px;z-index:100}
.skip:focus{left:12px;top:12px}
main{max-width:1000px;margin:0 auto;padding:40px 24px 80px}
h1{font-size:34px;line-height:1.15;color:var(--hi);margin:0 0 10px;letter-spacing:-.5px}
h2{font-size:20px;color:var(--hi);margin:38px 0 10px;border-bottom:1px solid var(--line);padding-bottom:6px}
h3{font-size:15px;color:var(--hi);margin:22px 0 6px}
p{max-width:78ch}
.lead{font-size:17px;color:#b9c2d4;max-width:78ch}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px;margin:24px 0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px 18px;
  transition:border-color .15s,transform .15s;display:block}
.card:hover{border-color:#3a4a6a;transform:translateY(-2px);text-decoration:none}
.card .bar{height:3px;border-radius:2px;margin-bottom:10px}
.card h3{margin:0 0 4px;color:var(--hi);font-size:16px}
.card p{margin:0;color:var(--dim);font-size:13px}
code{background:#0f131c;border:1px solid var(--line);border-radius:5px;padding:1px 5px;font-size:13px}
pre{background:#0f131c;border:1px solid var(--line);border-radius:8px;padding:14px;overflow:auto;font-size:13px}
table{border-collapse:collapse;margin:14px 0;font-size:14px}
th,td{padding:6px 12px;border-bottom:1px solid var(--line);text-align:left}
th{color:var(--dim);font-weight:500}
ul{max-width:78ch}
.note{background:#141a26;border-left:3px solid var(--amber);padding:10px 14px;border-radius:0 8px 8px 0;color:#c6cfe0}
.k{color:var(--dim)}
footer{color:var(--dim);font-size:12px;margin-top:50px;border-top:1px solid var(--line);padding-top:16px}
.links{display:flex;gap:18px;align-items:center}
.burger{display:none;margin-left:auto;background:none;border:1px solid var(--line);
  color:var(--hi);border-radius:8px;font-size:18px;line-height:1;padding:6px 10px;cursor:pointer}
@media (max-width:720px){
  nav{padding:10px 14px}
  .burger{display:block}
  .links{display:none;position:absolute;left:0;right:0;top:100%;
    background:#0b0d12;border-bottom:1px solid var(--line);
    box-shadow:0 14px 28px rgba(0,0,0,.55);
    flex-direction:column;align-items:stretch;gap:0;padding:6px 18px}
  .links.open{display:flex}
  .links a{padding:11px 0;width:100%;border-bottom:1px solid #1a2030}
  main{padding:26px 16px 60px}
  h1{font-size:26px}
  .lead{font-size:15px}
  .grid{grid-template-columns:1fr}
  table{display:block;overflow-x:auto;white-space:nowrap}
  pre{font-size:12px}
}
"""


# Cloudflare Pages response headers. Everything on this site is inline script
# and inline style, so the CSP has to allow 'unsafe-inline' for both; the
# Cloudflare beacon is the edge-injected analytics script. The worker-src line
# is what keeps lab.html's module Worker alive.
_HEADERS = """/*
  X-Frame-Options: DENY
  X-Content-Type-Options: nosniff
  Strict-Transport-Security: max-age=31536000; includeSubDomains; preload
  Referrer-Policy: strict-origin-when-cross-origin
  Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()
  Content-Security-Policy: default-src 'none'; script-src 'self' 'unsafe-inline' https://static.cloudflareinsights.com; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' https:; worker-src 'self'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'
  Cache-Control: no-cache

/js/*
  Cache-Control: public, max-age=3600

/data/*
  Access-Control-Allow-Origin: *
  Access-Control-Allow-Methods: GET, HEAD, OPTIONS
  Cache-Control: public, max-age=3600

/api/*
  Access-Control-Allow-Origin: *
  Access-Control-Allow-Methods: GET, POST, OPTIONS
  Access-Control-Allow-Headers: content-type

/sitemap.xml
  Cache-Control: public, max-age=86400

/robots.txt
  Cache-Control: public, max-age=86400
"""


SITE = "https://mycelium.creadev.org"
ORIGIN_SITE = "https://mycelium-pub.pages.dev"
HOST_POLICY = {
    "schema": "mycelium-host-policy@1",
    "canonical": SITE,
    "direct_origin": ORIGIN_SITE,
    "origins": [SITE, ORIGIN_SITE],
    "host_redirect": False,
    "canonical_metadata_only": True,
    "data_cors": {"path": "/data/*", "allow_origin": "*"},
    "shards": {
        "url_style": "relative",
        "allowed_origins": [SITE, ORIGIN_SITE],
        "fallback": ORIGIN_SITE,
    },
    "note": (
        "The canonical URL is for crawlers and stable links. The direct Pages "
        "origin serves the same bytes with no host redirect, so it remains a "
        "fallback. Shard manifests use relative filenames; do not rewrite them "
        "to an absolute canonical host."
    ),
}

# Bumped when the published content changes. The build clock is not a source
# of truth: a lastmod that moves on every rebuild tells crawlers nothing.
SITE_UPDATED = "2026-12-09"

DEFAULT_DESCRIPTION = (
    "mycelium - compact vector storage on D4 and E8 lattices, with public "
    "benchmark lanes, 4D geometry viewers, and a browser lab."
)

# (slug, label) - the URL segment is the slug, so links, canonical, and the
# sitemap all agree on one spelling. "" is the home route.
NAV = [
    ("", "home"),
    ("penrose", "penrose"),
    ("duoprism", "duoprisms"),
    ("600cell", "600-cell"),
    ("24cell", "24-cell"),
    ("d4", "D4"),
    ("d4-store", "store"),
    ("lanes", "lanes"),
    ("succession", "succession"),
    ("lab", "lab"),
    ("findings", "findings"),
]

DESCRIPTIONS = {
    "": "mycelium: compact vector storage on D4 and E8 lattices, with public benchmark lanes, 4D geometry viewers, and a browser lab.",
    "findings": "What the mycelium experiments found: quantizer recall, sharding costs, and where the lattice index wins or loses against brute force.",
    "duoprism": "Interactive 4D duoprism viewers: the {5}x{12} at three rotations, with the vertex intersection each one shares with the 600-cell.",
    "d4-store": "D4 and E8 store benchmarks: index recall, candidate fractions, block encoding, and speed against exact brute-force search.",
    "lanes": "The mycelium lane leaderboard: E8 and D4 codec candidates ranked by bytes per code, MSE, and decode cost, with a submission schema.",
    "succession": "Storage succession proof: one corpus survives exact, D4, E8, sharded, and portable generations, rollback, mutation, and tamper checks.",
    "lab": "The browser lab: run the lane codec in a Web Worker, measure it locally, and compare what you get with the Python benchmark.",
}


def _href(slug: str) -> str:
    return "/" if not slug else f"/{slug}"


def _page(
    title: str,
    body: str,
    active: str = "",
    *,
    description: str = "",
    noindex: bool = False,
) -> str:
    slug = active[:-5] if active.endswith(".html") else active
    if slug == "index":
        slug = ""
    desc = description or DESCRIPTIONS.get(slug, DEFAULT_DESCRIPTION)
    canonical = SITE + _href(slug)
    ld = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "WebSite" if slug == "" else "WebPage",
            "name": "mycelium",
            "url": canonical,
            "description": desc,
        }
    )
    head = (
        f'<meta name="description" content="{html.escape(desc, quote=True)}">'
        + ("" if noindex else f'<link rel="canonical" href="{canonical}">')
        + ('<meta name="robots" content="noindex">' if noindex else "")
        + f'<script type="application/ld+json">{ld}</script>'
        + (
            ""
            if noindex
            else (
                '<meta property="og:type" content="website">'
                '<meta property="og:site_name" content="mycelium">'
                '<meta property="og:locale" content="en_US">'
                f'<meta property="og:title" content="{html.escape(title, quote=True)}">'
                f'<meta property="og:description" content="{html.escape(desc, quote=True)}">'
                f'<meta property="og:url" content="{canonical}">'
                f'<meta property="og:image" content="{SITE}/og.png">'
                '<meta property="og:image:width" content="1200">'
                '<meta property="og:image:height" content="630">'
                '<meta property="og:image:alt" content="A Penrose tiling drawn in amber and blue on a dark panel.">'
                '<meta name="twitter:card" content="summary_large_image">'
                f'<meta name="twitter:title" content="{html.escape(title, quote=True)}">'
                f'<meta name="twitter:description" content="{html.escape(desc, quote=True)}">'
                f'<meta name="twitter:image" content="{SITE}/og.png">'
            )
        )
    )

    def link(href: str, label: str) -> str:
        cur = ' aria-current="page"' if href == _href(slug) else ""
        return f"<a href='{href}'{cur}>{label}</a>"

    nav = "\n".join(link(_href(s), label) for s, label in NAV)

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>{head}<style>{CSS}</style></head>
<body>
<a class="skip" href="#main">skip to content</a>
<nav aria-label="site"><span class="brand">mycelium</span>
<button class="burger" id="burger" aria-label="Toggle menu" aria-expanded="false">&#9776;</button>
<div class="links" id="links">
{nav}
</div>
</nav>
<main id="main" tabindex="-1">{body}</main>
<footer>mycelium &middot; 4D geometry experiments &middot; <a href="/host-policy.json">hosts</a> &middot; built by OpenHands</footer>
<script>
(function(){{
  var b=document.getElementById('burger'),l=document.getElementById('links');
  if(b&&l){{
    b.addEventListener('click',function(){{
      var open=l.classList.toggle('open');
      b.setAttribute('aria-expanded',open?'true':'false');
    }});
    l.addEventListener('click',function(e){{
      if(e.target.tagName==='A'){{l.classList.remove('open');b.setAttribute('aria-expanded','false');}}
    }});
  }}
}})();
</script>
</body></html>"""


def _card(href: str, title: str, subtitle: str, color: str) -> str:
    return (
        f"<a class='card' href='{href}'>"
        f"<div class='bar' style='background:{color}'></div>"
        f"<h3>{title}</h3><p>{subtitle}</p></a>"
    )


def build_index() -> str:
    cards = "".join(
        [
            _card("penrose.html", "Penrose tiling", "2D aperiodic, 5-fold, golden ratio", "#ffb347"),
            _card("duoprism.html", "Duoprism intersections", "{5}x{12} in 4D, rotated copies", "#4aa3ff"),
            _card("600cell.html", "600-cell", "120 vertices = the unit quaternions", "#c792ff"),
            _card("24cell.html", "24-cell", "the D4 lattice cell (densest 4D packing)", "#8affc1"),
            _card("d4.html", "D4 quantizer", "exact 4D nearest-point keys, 24-cell cells", "#4aa3ff"),
            _card("d4-store.html", "D4 store benchmark", "recall, candidates, speed vs brute force", "#ffd166"),
            _card("lanes.html", "Lane leaderboard", "Pareto frontier of E8/D4 codecs", "#8affc1"),
            _card("lab.html", "Browser lab", "opt-in local E8/D4 sweep in a worker", "#ff5d8f"),
            _card("findings.html", "Findings & roadmap", "what worked, what didn't, what's next", "#ff5d8f"),
        ]
    )
    body = f"""
<h1>mycelium</h1>
<p class="lead">Experiments in 4D geometry, looking for a computational primitive
richer than the ordinary vector. Everything here is a real, interactive view
built from exact coordinates &mdash; drag to orbit, scroll to zoom.</p>

<h2>Explore</h2>
<div class="grid">{cards}</div>

<h2>The idea</h2>
<p>A Penrose tiling &ldquo;makes everything fit&rdquo; because it is a slice of a
5D cubic lattice. The same recipe runs in other dimensions: 3D icosahedral
quasicrystals are slices of 6D, and the 4D analogue is tied to the 600-cell and
the unit quaternions. The 600-cell is the cleanest &ldquo;successor to
vectors&rdquo; candidate here: its 120 vertices are numbers you can multiply,
and they close under multiplication.</p>
<p class="note">Honest status: the 2D Penrose tiling, the duoprism doubling
theorem, and the 600-cell/24-cell constructions are verified exactly. The 3D and
4D cut-and-project quasicrystals are a first pass and still need validation
against known diffraction data. See <a href="findings.html">findings</a>.</p>

<h2>Headline results</h2>
<ul>
<li>Intersecting a duoprism <code>{{p}}x{{q}}</code> with a half-step rotation
gives the duoprism <code>{{2p}}x{{q}}</code>; half steps in both planes give
<code>{{2p}}x{{2q}}</code>. Verified on 120 cases.</li>
<li>Generic rotations give new 240-vertex polytopes; the combinatorics are
quantized to 60/120/240 vertices and 17/22/29/34 facets.</li>
<li>The duoprism intersection with 120 vertices is <em>not</em> the 600-cell and
<em>not</em> a quaternion group. The real 600-cell is, and you can see both.</li>
</ul>
"""
    return _page("mycelium - 4D geometry experiments", body, "index.html")


def build_findings() -> str:
    body = """
<h1>Findings &amp; roadmap</h1>
<p class="lead">What the experiments show, including the negative
results. Reproduce everything with the commands at the bottom.</p>

<h2>1. Duoprism intersections in 4D</h2>
<p>A duoprism <code>{5}x{12}</code> has 60 vertices, 120 edges, 17 facets.
Intersecting it with a rotated copy gives a convex polytope whose combinatorics
are strongly quantized.</p>
<table>
<tr><th>rotation</th><th>intersection</th><th>vertices</th><th>facets</th></tr>
<tr><td>half step in the p-plane (pi/p)</td><td>{2p} x {q}</td><td>2pq</td><td>2p+q</td></tr>
<tr><td>half steps in both planes</td><td>{2p} x {2q}</td><td>4pq</td><td>2p+2q</td></tr>
<tr><td>generic (e.g. isoclinic 6 deg)</td><td>new polytope</td><td>240</td><td>34</td></tr>
</table>
<p>The half-step result is exact: a regular p-gon intersected with its pi/p
rotation is a regular 2p-gon. All 120 tested <code>{p}x{q}</code> cases match on
vertex count, facet count, volume, and the fact that every vertex lies on a
common 3-sphere. The generic 240-vertex polytopes are genuinely new and not
duoprisms.</p>

<h2>2. Penrose tilings</h2>
<p>The Penrose rhombus tiling is generated exactly from de Bruijn's pentagrid:
five families of equally spaced lines. Every edge has length 1, every rhombus is
72&deg; (thick) or 36&deg; (thin), and the thick/thin ratio converges to
&phi; = 1.618. The tiling is the dual of the grid: each pentagonal cell becomes
a vertex at <code>P(k) = sum k_j xi_j</code>.</p>
<p>This is the &ldquo;everything fits&rdquo; property: the golden ratio is
irrational, so the pattern never repeats, yet the matching rules force a perfect
tiling with no gaps.</p>

<h2>3. D4 vector quantization (the store thread)</h2>
<p>D4 = <code>{x in Z^4 : sum(x) even}</code> is the densest lattice packing in
4D: kissing number 24, Voronoi cell the 24-cell. We implemented an exact
nearest-point decoder and an integer key for every lattice point.</p>
<ul>
<li><b>Exact decoder.</b> 0 mismatches against brute force on 300 random
queries. Quantizing is O(1) per vector.</li>
<li><b>Better error than Z^4.</b> The scale-free second moment is 0.0767 versus
0.0839 for Z^4, an 8.6% reduction at equal point density.</li>
<li><b>Integer keys.</b> A bijective encode/decode maps each D4 point to one
integer; 20,000 quantized vectors produced 19,967 unique keys (max bucket 2).</li>
<li><b>ANN index.</b> Quantize the query to a cell, search that cell plus its 24
neighbours: 99% recall@1 while examining 36 candidates out of 20,000 (0.18%).
Brute force is 0.52 ms/query.</li>
</ul>
<p>This is the concrete database primitive: keys are integers, decoding is
exact, and the search is bounded by the 24-cell's 24 facets.</p>
<p><b>From quantizer to index.</b> <code>D4Index</code> searches the query cell
plus nearby cells and reranks exactly. On 20k clustered 4D vectors: 86.8%
recall@10 at 1.8% of candidates (radius 1.5), 99.7% at 8.8% (radius 2.5), and
about 3x faster than brute force. For higher dimensions, <code>D4PQIndex</code>
splits a vector into 4D blocks and stores one D4 integer per block; on 64D data
(16 codes/vector, 11.8x compression) ADC plus exact rerank keeps 98.6%
recall@10 at 300 candidates. Naive block voting is a negative result: it
shortlists 76% of the data and still loses recall. Pure-Python ADC is not
faster than numpy brute force; the win there is memory.</p>

<h2>4. Higher dimensions</h2>
<p>A Penrose tiling is a 2D slice of a 5D cubic lattice. The dimension count is
<code>n = d + (number of internal dimensions)</code>:</p>
<ul>
<li><b>2D Penrose</b>: 5D &rarr; 2D (3 internal dimensions).</li>
<li><b>3D icosahedral quasicrystal</b>: 6D &rarr; 3D (3 internal dimensions).</li>
<li><b>4D H4 / 600-cell</b>: 8D &rarr; 4D (4 internal dimensions).</li>
</ul>
<p>The 600-cell is the discrete backbone of the 4D case: its 120 vertices are
exactly the unit quaternions of the binary icosahedral group, and they are closed
under quaternion multiplication (0 bad products out of 14,400). This is the
strongest concrete version of &ldquo;4D as a successor to vectors&rdquo; we have
found so far.</p>
<p class="note">Caveat: the cut-and-project code for 3D/4D is implemented and
runs, but the generated 3D point set has not yet been validated as the standard
icosahedral quasicrystal (its coordination statistics look sparse). Treat the
3D/4D cut-and-project as a framework, not a confirmed result. The 2D pentagrid
and the 600-cell/24-cell are confirmed.</p>

<h2>5. Negative results</h2>
<ul>
<li>The 120-vertex duoprism intersection is <em>not</em> the 600-cell: quaternion
multiplication is not closed on it (14,400/14,400 products leave the set), and
its minimum angular separation is 22.7&deg; versus 36&deg; for the 600-cell.</li>
<li>The 120-count is a coincidence of 2pq, not an exceptional-group identity.</li>
<li>Generic duoprism intersections are not duoprisms.</li>
</ul>

<h2>Roadmap</h2>
<ul>
<li><b>D4 / 24-cell vector quantization.</b> D4 is the densest lattice in 4D and
the 24-cell is its Voronoi cell. This is the most store-relevant thread:
quantize keys to D4, decode nearest neighbours exactly.</li>
<li><b>Validate the 3D/4D cut-and-project.</b> Fix the window/density and check
against known icosahedral diffraction peaks.</li>
<li><b>Parameter sweeps.</b> Vary p, q, radii, and rotations; score candidates on
symmetry, volume ratio, vertex count, and computation cost.</li>
<li><b>Find the exceptional polytopes.</b> Intersect three or more duoprisms and
look for the 24-cell, 120-cell, or 600-cell.</li>
<li><b>Define an operation.</b> A real &ldquo;vector successor&rdquo; needs an
algebra or algorithm that beats vector math. Quaternion multiplication and D4
decoding are the two candidates.</li>
</ul>

<h2>Reproduce</h2>
<pre>python -m experiments.duoprism_intersection
python -m experiments.duoprism_family_scan
python -m experiments.penrose_tiling
python -m experiments.regular_polytopes
python -m experiments.build_web
python -m pytest -q</pre>
"""
    return _page("mycelium - findings", body, "findings.html")


def build_duoprism_hub() -> str:
    cards = "".join(
        [
            _card("duoprism-halfstep-p.html", "half-step (p-plane)",
                  "intersection is the duoprism {10}x{12}", "#4aa3ff"),
            _card("duoprism-halfstep-both.html", "half-step (both planes)",
                  "intersection is the duoprism {10}x{24}", "#4aa3ff"),
            _card("duoprism-generic-6deg.html", "generic 6 degrees",
                  "a new 240-vertex polytope, not a duoprism", "#ff5d8f"),
            _card("compare120.html", "120 vs 120",
                  "600-cell and the duoprism intersection side by side", "#c792ff"),
        ]
    )
    body = f"""
<h1>Duoprisms in 4D</h1>
<p class="lead">Two copies of the <code>{{5}}x{{12}}</code> duoprism at different
4D orientations. Blue and orange are the inputs; gold is their convex
intersection.</p>
<div class="grid">{cards}</div>
<p class="note">Each viewer is a self-contained canvas renderer: a 4D rotation,
then a perspective projection to 3D, then to the screen. Drag to orbit, scroll
to zoom, and slide the xy/zw controls.</p>
"""
    return _page("mycelium - duoprisms", body, "duoprism.html")


BENCH_CACHE = Path(__file__).resolve().parent.parent / "labs" / "data" / "d4_store_bench.json"


def _d4_store_report() -> dict:
    """Read the committed benchmark, or take a fresh one when asked.

    Wall-clock timings rendered live made every build differ from the commit
    (a drift gate could never pass) and presented one machine's numbers as if
    they were stable. The measurement is therefore a committed receipt;
    refresh it with `python -m experiments.build_web --refresh-bench`.
    """
    if "--refresh-bench" in sys.argv or not BENCH_CACHE.exists():
        result = d4_store_benchmark()
        BENCH_CACHE.parent.mkdir(parents=True, exist_ok=True)
        BENCH_CACHE.write_text(
            json.dumps(
                {"_measured": date.today().isoformat(), **result},
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        return result
    return json.loads(BENCH_CACHE.read_text(encoding="utf-8"))


def build_d4_store() -> str:
    report = _d4_store_report()
    four = report["index_4d"]
    scaling = report["scaling_4d"]
    six = report["pq_64d"]

    rows4 = "".join(
        f"<tr><td>{p}</td><td>{four[f'probes_{p}']['recall'] * 100:.1f}%</td>"
        f"<td>{four[f'probes_{p}']['avg_candidates']:.0f}</td>"
        f"<td>{four[f'probes_{p}']['candidate_fraction'] * 100:.2f}%</td>"
        f"<td>{four[f'probes_{p}']['ms_per_query']:.3f}</td></tr>"
        for p in (0.0, 1.5, 2.5)
    )
    rows_scale = "".join(
        f"<tr><td>{int(n):,}</td><td>{scaling[str(n)]['recall'] * 100:.1f}%</td>"
        f"<td>{scaling[str(n)]['candidate_fraction'] * 100:.1f}%</td>"
        f"<td>{scaling[str(n)]['ms_per_query']:.2f}</td>"
        f"<td>{scaling[str(n)]['brute_ms']:.2f}</td>"
        f"<td>{scaling[str(n)]['brute_ms'] / scaling[str(n)]['ms_per_query']:.1f}x</td></tr>"
        for n in (20000, 100000, 400000)
    )
    pq_rows = "".join(
        f"<tr><td>{label}</td><td>{six[key]['recall'] * 100:.1f}%</td>"
        f"<td>{six[key]['avg_candidates']:.0f}</td>"
        f"<td>{six[key]['candidate_fraction'] * 100:.1f}%</td>"
        f"<td>{six[key]['ms_per_query']:.2f}</td></tr>"
        for label, key in (
            ("ADC, 100 candidates", "adc_100"),
            ("ADC, 300 candidates", "adc_300"),
            ("block voting, 300", "voting_300"),
        )
    )

    ivf = report["ivf_64d"]
    rows_ivf = "".join(
        f"<tr><td>{p}</td><td>{ivf[f'nprobe_{p}']['recall'] * 100:.1f}%</td>"
        f"<td>{ivf[f'nprobe_{p}']['avg_scanned']:.0f}</td>"
        f"<td>{ivf[f'nprobe_{p}']['scanned_fraction'] * 100:.1f}%</td>"
        f"<td>{ivf[f'nprobe_{p}']['ms_per_query']:.3f}</td></tr>"
        for p in (1, 2, 4, 8)
    )
    rows_ivf_scale = "".join(
        f"<tr><td>{int(n):,}</td><td>{row['nlist']}</td>"
        f"<td>{row['recall'] * 100:.1f}%</td>"
        f"<td>{row['scanned_fraction'] * 100:.1f}%</td>"
        f"<td>{row['ms_per_query']:.2f}</td><td>{row['brute_ms']:.2f}</td>"
        f"<td>{row['brute_ms'] / row['ms_per_query']:.1f}x</td></tr>"
        for n, row in sorted(report["ivf_scaling"].items(), key=lambda kv: int(kv[0]))
    )

    real_section = ""
    real_path = Path(__file__).resolve().parent.parent / "labs/data/d4_real_report.json"
    if real_path.exists():
        real = json.loads(real_path.read_text(encoding="utf-8"))
        meta = real["dataset"]
        four_real = real["index_4d"]
        pq_real = real["pq_64d"]
        packed_real = real["packed_64d"]
        ivf_real = real["ivf_64d"]
        rows_ivf_real = "".join(
            f"<tr><td>{p}</td><td>{ivf_real[f'nprobe_{p}']['recall'] * 100:.1f}%</td>"
            f"<td>{ivf_real[f'nprobe_{p}']['avg_scanned']:.0f}</td>"
            f"<td>{ivf_real[f'nprobe_{p}']['scanned_fraction'] * 100:.1f}%</td>"
            f"<td>{ivf_real[f'nprobe_{p}']['ms_per_query']:.3f}</td></tr>"
            for p in (2, 4, 8, 16)
        )
        rows_real4 = "".join(
            f"<tr><td>{p}</td><td>{four_real[f'probes_{p}']['recall'] * 100:.1f}%</td>"
            f"<td>{four_real[f'probes_{p}']['avg_candidates']:.0f}</td>"
            f"<td>{four_real[f'probes_{p}']['candidate_fraction'] * 100:.1f}%</td>"
            f"<td>{four_real[f'probes_{p}']['ms_per_query']:.3f}</td></tr>"
            for p in (0.0, 1.5, 2.5)
        )
        rows_realpq = "".join(
            f"<tr><td>ADC, {cap} candidates</td>"
            f"<td>{pq_real[f'adc_{cap}']['recall'] * 100:.1f}%</td>"
            f"<td>{pq_real[f'adc_{cap}']['avg_candidates']:.0f}</td>"
            f"<td>{pq_real[f'adc_{cap}']['candidate_fraction'] * 100:.1f}%</td>"
            f"<td>{pq_real[f'adc_{cap}']['ms_per_query']:.2f}</td></tr>"
            for cap in (100, 300)
        )
        rows_packed = "".join(
            f"<tr><td>{int(key.split('_')[1])} bits</td>"
            f"<td>{packed_real[key]['bytes_per_vector']}</td>"
            f"<td>{packed_real[key]['compression_ratio']:.1f}x</td>"
            f"<td>{packed_real[key]['reconstruction_mse']:.4f}</td>"
            f"<td>{packed_real[key]['adc_300']['recall'] * 100:.1f}%</td></tr>"
            for key in ("bits_6", "bits_8")
        )
        real_section = f"""
<h2>Real embeddings (20 Newsgroups LSA)</h2>
<p>{meta['documents']:,} documents, {meta['dim']}D LSA embeddings
(explained variance {meta['explained_variance'] * 100:.1f}%);
{meta['train']:,} train, {meta['queries']} held-out queries, seed
{meta['seed']}. This is real text, not synthetic clusters.</p>

<h3>4D index on a PCA-4 projection</h3>
<p>PCA-4 explains {four_real['explained_variance'] * 100:.1f}% of the variance.
Brute force is {four_real['brute_ms']:.2f} ms/query.</p>
<table>
<tr><th>probes</th><th>recall@10</th><th>candidates</th><th>fraction</th><th>ms/query</th></tr>
{rows_real4}
</table>

<h3>64D D4-PQ with affine per-block normalization</h3>
<p>Mean code {pq_real['mean_code_bits']:.0f} bits versus 2048 bits for float32
({pq_real['compression_ratio']:.1f}x); reconstruction MSE
{pq_real['reconstruction_mse']:.3f}. Brute force is
{pq_real['brute_ms']:.2f} ms/query.</p>
<table>
<tr><th>mode</th><th>recall@10</th><th>candidates</th><th>fraction</th><th>ms/query</th></tr>
{rows_realpq}
</table>

<h3>Fixed-width packed codes</h3>
<table>
<tr><th>bits/coordinate</th><th>bytes/vector</th><th>compression</th><th>MSE</th><th>recall@10 (300)</th></tr>
{rows_packed}
</table>
<p>The affine fit is not optional. Raw D4-PQ on these embeddings produced a
mean code of 0.1 bits and 5% recall, because all coordinates fell inside one
lattice cell and the code was nearly constant. Per-block center/scale fixes it.
Packed codes are larger than the variable-length keys but much more accurate at
6 bits and allow O(1) random access.</p>

<h3>IVF coarse quantizer</h3>
<p>nlist={ivf_real['nlist']}, brute force {ivf_real['brute_ms']:.2f} ms/query.</p>
<table>
<tr><th>nprobe</th><th>recall@10</th><th>scanned</th><th>scanned fraction</th><th>ms/query</th></tr>
{rows_ivf_real}
</table>
<p>nprobe=16 matches flat ADC recall (96.9% versus 97.1%) while scanning 28% of
the data, 2.1x faster. nprobe=4 is 4.8x faster at 90.6% recall.</p>
"""

    e8_section = ""
    e8_path = Path(__file__).resolve().parent.parent / "labs/data/e8_report.json"
    if e8_path.exists():
        e8r = json.loads(e8_path.read_text(encoding="utf-8"))
        theory = e8r["theory"]
        syn = e8r["synthetic"]
        real8 = e8r["real"]

        def _e8_row(label, row):
            return (
                f"<tr><td>{label}</td><td>{row['blocks']}</td>"
                f"<td>{row['mse']:.4f}</td><td>{row['bits']:.1f}</td>"
                f"<td>{row['recall_100']['recall'] * 100:.1f}%</td>"
                f"<td>{row['recall_300']['recall'] * 100:.1f}%</td></tr>"
            )

        rows_e8_syn = (
            _e8_row("D4 (4D blocks)", syn["d4"])
            + _e8_row("E8, same scale", syn["e8"]["same_scale"])
            + _e8_row("E8, matched density", syn["e8"]["matched_density"])
        )
        rows_e8_real = (
            _e8_row("D4 (4D blocks)", real8["d4"])
            + _e8_row("E8, same scale", real8["e8"]["same_scale"])
            + _e8_row("E8, matched density", real8["e8"]["matched_density"])
        )
        e8_section = f"""
<h2>E8 vs D4 for 8D product quantization</h2>
<p>E8 is the densest lattice in 8D. At equal point density its normalized
second moment is {theory['g_e8']:.4f} versus {theory['g_d4']:.4f} for D4, a
{theory['e8_advantage_pct']:.1f}% lower reconstruction error. Matched density
uses an E8 cell scale of 2^(1/8) = 1.0905.</p>

<h3>Synthetic 64D</h3>
<table>
<tr><th>quantizer</th><th>blocks</th><th>MSE</th><th>bits</th><th>recall@10 (100)</th><th>recall@10 (300)</th></tr>
{rows_e8_syn}
</table>

<h3>Real LSA 64D</h3>
<table>
<tr><th>quantizer</th><th>blocks</th><th>MSE</th><th>bits</th><th>recall@10 (100)</th><th>recall@10 (300)</th></tr>
{rows_e8_real}
</table>
<p>E8 cuts reconstruction error by about a third at the same cell scale and
lifts synthetic recall at 300 candidates from 96.8% to 99.1%. On real LSA the
300-candidate rerank already saturates near 97%, so the gain there is small.
Code size is not directly comparable: D4's variable-length key uses Cantor
pairing ({syn['d4']['bits']:.0f} bits) while the E8 code stores doubled
coordinates ({syn['e8']['same_scale']['bits']:.0f} bits); D4's raw coordinate
sum is {syn['d4']['coord_bits']:.0f} bits. The packed E8 section below compares
the two at matched bytes.</p>
"""

    packed_section = ""
    packed_path = (
        Path(__file__).resolve().parent.parent / "labs/data/packed_e8_report.json"
    )
    if packed_path.exists():
        packed = json.loads(packed_path.read_text(encoding="utf-8"))

        def _packed_rows(dataset):
            return "".join(
                f"<tr><td>{name}</td><td>{row['bytes']}</td>"
                f"<td>{row['compression']:.2f}x</td>"
                f"<td>{row['mse']:.5f}</td>"
                f"<td>{row['recall_10'] * 100:.1f}%</td>"
                f"<td>{row['search_ms']:.2f}</td></tr>"
                for name, row in dataset["codecs"].items()
            )

        packed_section = f"""
<h2>Packed E8 at matched bytes</h2>
<p>A fixed-width E8 code has to be compared with packed D4 at the same bytes.
Naively packing doubled coordinates spends one bit per coordinate on a parity
that all eight coordinates share, and loses. Storing the D8 floor plus one
parity bit per 8D block costs 49 bytes per 64D vector (D4: 48) and wins.</p>

<h3>Synthetic 64D</h3>
<table>
<tr><th>codec</th><th>bytes</th><th>compression</th><th>MSE</th><th>recall@10</th><th>ms/query</th></tr>
{_packed_rows(packed['synthetic'])}
</table>

<h3>Real LSA 64D ({packed['real']['n']:,} vectors)</h3>
<table>
<tr><th>codec</th><th>bytes</th><th>compression</th><th>MSE</th><th>recall@10</th><th>ms/query</th></tr>
{_packed_rows(packed['real'])}
</table>
<p>At 6 bits E8 lowers MSE 30% on synthetic data and 21% on real LSA for one
extra byte; at 8 bits it is 65 versus 64 bytes and 31% lower. Recall is
unchanged because the 300-candidate rerank already saturates.</p>
"""

    kv_section = ""
    kv_path = Path(__file__).resolve().parent.parent / "labs/data/kv_report.json"
    if kv_path.exists():
        kvr = json.loads(kv_path.read_text(encoding="utf-8"))
        rows_kv = "".join(
            f"<tr><td>{name}</td><td>{row['build_ms']:.0f}</td>"
            f"<td>{row['nearest_ms']:.2f}</td>"
            f"<td>{row['recall_10'] * 100:.1f}%</td>"
            f"<td>{row['get_us']:.2f}</td>"
            f"<td>{row['snapshot_mb']:.2f}</td>"
            f"<td>{row['load_ms']:.0f}</td>"
            f"<td>{row['reload_query_ms']:.0f}</td></tr>"
            for name, row in kvr["indexes"].items()
        )
        wal_note = ""
        wal_path = Path(__file__).resolve().parent.parent / "labs/data/wal_report.json"
        if wal_path.exists():
            walr = json.loads(wal_path.read_text(encoding="utf-8"))
            wal_note = (
                f"<p>Writes append to a binary WAL before mutating memory: "
                f"{walr['put_us_wal']:.0f} us per 32D put without fsync, "
                f"{walr['put_us_wal_fsync'] / 1000:.2f} ms with fsync. "
                f"{walr['n']:,} puts make a {walr['wal_mb']:.3f} MB log and replay "
                f"in {walr['replay_ms']:.0f} ms; a 5k batch is one frame and one "
                f"fsync ({walr['put_many_fsync_ms']:.0f} ms). The "
                f"{walr['snapshot_mb']:.2f} MB snapshot truncates the log.</p>"
            )
        kv_section = f"""
<h2>Persistent KV store</h2>
<p><code>MyceliumKV</code> supports <code>put</code>, <code>get</code>,
<code>delete</code>, <code>nearest</code>, and bulk <code>put_many</code>.
Snapshots are one compressed <code>.npz</code>: float32 vectors plus a JSON
manifest. {kvr['dataset']['n']:,} vectors, {kvr['dataset']['dim']}D,
{kvr['dataset']['queries']} queries.</p>
<pre><code>store = MyceliumKV(64, index="e8ivf", nlist=128, nprobe=8)
store.put("doc-1", vector, {{"title": "..."}})
vector, payload = store.get("doc-1")
hits = store.nearest(query, k=10)
store.save("data/mycelium.npz")
</code></pre>
<table>
<tr><th>index</th><th>build ms</th><th>nearest ms</th><th>recall@10</th><th>get us</th><th>snapshot MB</th><th>load ms</th><th>first query after load ms</th></tr>
{rows_kv}
</table>
<p>IVF is the latency choice: 0.27 ms per query at 99.7% recall. E8-PQ is the
accuracy choice on a flat index: 99.1% versus 96.8% for D4-PQ. Snapshots now
carry the index state: the first query after load is 4-6 ms instead of
1.3-1.8 s, for a 10-20% size increase (2.49-2.73 MB). A snapshot saved before
the index is built still rebuilds lazily. Set <code>compact=True</code> for a
code-only snapshot (below).</p>
{wal_note}
"""

    compact_section = ""
    compact_path = (
        Path(__file__).resolve().parent.parent / "labs/data/compact_report.json"
    )
    if compact_path.exists():
        compact = json.loads(compact_path.read_text(encoding="utf-8"))
        labels = {
            "exact_flat": "exact flat",
            "exact_e8pq": "exact E8-PQ",
            "compact_flat_6_5": "compact flat, 6+5",
            "compact_e8pq_6_5": "compact E8-PQ, 6+5",
            "compact_flat_6_4": "compact flat, 6+4",
        }
        rows_compact = "".join(
            f"<tr><td>{labels.get(name, name)}</td>"
            f"<td>{row['snapshot_mb']:.3f}</td>"
            f"<td>{row['bytes_per_vector']:.1f}</td>"
            f"<td>{row['mse']:.6f}</td>"
            f"<td>{row['recall_10'] * 100:.1f}%</td>"
            f"<td>{row['first_query_ms']:.1f}</td></tr>"
            for name, row in compact["modes"].items()
        )
        compact_section = f"""
<h2>Code-only compact snapshots</h2>
<p><code>compact=True</code> stores a 6-bit E8 base plus a 5-bit packed residual
per coordinate instead of float32 vectors. The code is 93 bytes per 64D vector;
<code>get</code> and rerank use the decoded vector. {compact['n']:,} vectors,
{compact['dim']}D, {compact['queries']} queries.</p>
<table>
<tr><th>mode</th><th>snapshot MB</th><th>bytes/vector</th><th>MSE</th><th>recall@10</th><th>first query ms</th></tr>
{rows_compact}
</table>
<p>Compact flat is the sweet spot: 0.953 MB, 99.0% recall versus 100% for exact
flat, and the same 6.2 ms first query. Exact E8-PQ is 2.76 MB at 99.1% and warm
(4.1 ms); compact E8-PQ is 0.953 MB at 98.1% but cold (1.3 s) because compact
snapshots skip index state. A 4-bit residual reaches 98.8% at 0.863 MB, only
0.2 points below 5-bit. Saving 10k takes ~5 s; incremental writes are below.</p>
"""

    incremental_section = ""
    incremental_path = (
        Path(__file__).resolve().parent.parent
        / "labs/data/incremental_compact_report.json"
    )
    if incremental_path.exists():
        incremental = json.loads(incremental_path.read_text(encoding="utf-8"))
        incremental_section = f"""
<h3>Incremental compact writes</h3>
<p>After the first compact save, new vectors encode once against the fitted base
and append <code>put_code</code> records to the WAL; flush encodes only missing
codes. A {incremental['n_new']:,}-vector batch on a {incremental['n_initial']:,}-
vector store took {incremental['incremental_put_ms'] / 1000:.2f} s plus a
{incremental['incremental_flush_ms']:.0f} ms flush, {incremental['speedup_vs_full_save']:.1f}x
faster than a full {incremental['full_save_10k_ms'] / 1000:.2f} s save. The code
WAL was {incremental['wal_mb']:.3f} MB, the snapshot
{incremental['snapshot_mb']:.3f} MB, and crash replay restored
{incremental['replay_count']:,} codes in {incremental['replay_ms'] / 1000:.2f} s
at {incremental['replay_recall_10'] * 100:.1f}% recall. The binary code WAL
holds 5k x 64D in {walr['compact_wal_mb']:.3f} MB and parses in
{walr['compact_parse_ms']:.1f} ms; decoding codes dominates the
{walr['compact_load_ms']:.0f} ms load.</p>
"""

    vant_section = ""
    vant_path = (
        Path(__file__).resolve().parent.parent / "labs/data/vant_sidecar_report.json"
    )
    if vant_path.exists():
        vant = json.loads(vant_path.read_text(encoding="utf-8"))
        query_rows = "".join(
            f"<tr><td>{html.escape(query['query'])}</td>"
            f"<td>{query['ms']} ms</td>"
            f"<td>{html.escape(query['hits'][0]['title'])}</td>"
            f"<td><code>{html.escape(query['hits'][0]['path'])}</code></td>"
            f"<td>{query['hits'][0]['score']:.3f}</td></tr>"
            for query in vant["queries"]
        )
        vant_section = f"""
<h2>Vant sidecar</h2>
<p>Vant's <code>VectorStorage</code> connector boundary ran a real workload:
{vant['files']} Markdown files became {vant['documents']:,} chunks at
{vant['dim']}D. Batch index {vant['index_ms']} ms, compact snapshot
{vant['flush']['snapshot_mb']:.3f} MB, exact-chunk self-hit
{vant['self_hit']}, average search {vant['search_ms_avg']} ms. Vant's
per-document <code>addBulk</code> path took 19.9 s for the same corpus.</p>
<table>
<tr><th>query</th><th>ms</th><th>top title</th><th>top path</th><th>cosine</th></tr>
{query_rows}
</table>
<p>The connector is async; Vant's sync surfaces refuse it instead of silently
reading local memory. The hash embedder is lexical, so relevance is modest.
T18 targets a portable JS snapshot so reads no longer need the Python
sidecar.</p>
"""

    vant_snapshot_section = ""
    snapshot_path = (
        Path(__file__).resolve().parent.parent / "labs/data/vant_snapshot_report.json"
    )
    if snapshot_path.exists():
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        vant_snapshot_section = f"""
<h3>Portable snapshot</h3>
<p>The same index exports to a {snapshot['snapshot_mb']:.3f} MB
<code>MYCS1</code> file; Node loads it in {snapshot['load_ms']} ms and searches
in {snapshot['search_ms_avg']} ms without the sidecar. Exact-chunk self-hit:
{snapshot['self_hit']}. The export is one Python step; reads are Python-free.</p>
"""

    vant_writable_section = ""
    writable_path = (
        Path(__file__).resolve().parent.parent / "labs/data/vant_writable_report.json"
    )
    if writable_path.exists():
        writable = json.loads(writable_path.read_text(encoding="utf-8"))
        vant_writable_section = f"""
<h3>Writable snapshot</h3>
<p>Node encoded the E8 base/residual and rewrote the snapshot itself:
{writable['count_before']} -> {writable['count_after']} vectors, {writable['add_ms']} ms
add including embedding, {writable['save_ms']} ms save. Reload took
{writable['reload_load_ms']} ms; live and reloaded self-hits are
{writable['live_self_hit']} / {writable['reload_self_hit']}. No Python or
sidecar is involved.</p>
"""

    vant_batch_section = ""
    batch_path = (
        Path(__file__).resolve().parent.parent / "labs/data/vant_batch_report.json"
    )
    if batch_path.exists():
        batch = json.loads(batch_path.read_text(encoding="utf-8"))
        vant_batch_section = f"""
<h3>Batch write</h3>
<p>{batch['batch_size']} vectors in one save: {batch['batch_ms']} ms batch,
{batch['save_ms']} ms save ({batch['per_vector_ms']} ms/vector). Reload took
{batch['reload_load_ms']} ms; {batch['self_hits']}/{batch['batch_size']} exact
self-hits; {batch['snapshot_mb']} MB file. Vant's <code>addBulk</code> delegates
to the connector batch after the local patch.</p>
"""

    vant_delete_section = ""
    delete_path = (
        Path(__file__).resolve().parent.parent / "labs/data/vant_delete_report.json"
    )
    if delete_path.exists():
        deleted = json.loads(delete_path.read_text(encoding="utf-8"))
        vant_delete_section = f"""
<h3>Delete</h3>
<p>{deleted['count_before']} -> {deleted['count_after']} vectors: {deleted['delete_ms']}
ms delete including save, {deleted['save_ms']} ms save, {deleted['reload_load_ms']}
ms reload. Deleted ID removed: {deleted['deleted_removed']}; remaining self-hits:
{deleted['remaining_self_hits']}/{deleted['remaining_checked']}; file
{deleted['snapshot_mb']} MB.</p>
"""

    vant_batch_delete_section = ""
    batch_delete_path = (
        Path(__file__).resolve().parent.parent
        / "labs/data/vant_batch_delete_report.json"
    )
    if batch_delete_path.exists():
        batch_delete = json.loads(batch_delete_path.read_text(encoding="utf-8"))
        vant_batch_delete_section = f"""
<h3>Batch delete</h3>
<p>{batch_delete['batch_size']} IDs in one save: {batch_delete['batch_ms']} ms
batch, {batch_delete['save_ms']} ms save ({batch_delete['per_id_ms']} ms/ID),
{batch_delete['count_before']} -> {batch_delete['count_after']} vectors.
Deleted IDs still present: {batch_delete['still_present']}; deleted IDs in
top-5: {batch_delete['deleted_query_hits']}; remaining self-hits:
{batch_delete['remaining_self_hits']}/{batch_delete['remaining_checked']};
{batch_delete['snapshot_mb']} MB file.</p>
"""

    durable_section = ""
    durable_path = (
        Path(__file__).resolve().parent.parent / "labs/data/durable_report.json"
    )
    if durable_path.exists():
        durable = json.loads(durable_path.read_text(encoding="utf-8"))
        durable_section = f"""
<h3>Durable save</h3>
<p>{durable['target_format']} adds {durable['checksum']}. Save with fsync:
{durable['save_ms_fsync']} ms; without: {durable['save_ms_no_fsync']} ms
({durable['fsync_overhead_ms']} ms overhead). Reload {durable['load_ms']} ms.
Truncated rejected: {durable['truncated_rejected']}; bit-flip rejected:
{durable['bitflip_rejected']}; {durable['file_mb']} MB.</p>
"""

    vertical_section = ""
    vertical_path = (
        Path(__file__).resolve().parent.parent / "labs/data/vertical_slice_report.json"
    )
    if vertical_path.exists():
        vertical = json.loads(vertical_path.read_text(encoding="utf-8"))
        vertical_section = f"""
<h3>Vertical slice</h3>
<p>{vertical['initial_count']} puts, {vertical['added_unsaved']} adds and
{vertical['deleted_unsaved']} deletes replayed from {vertical['wal_bytes_before_reopen']}
bytes of WAL: {vertical['count_after_replay']} vectors. Batch put
{vertical['put_batch_ms']} ms, get {vertical['get_ms_avg']} ms, search
{vertical['search_ms_avg']} ms, replay {vertical['reopen_ms']} ms, export
{vertical['portable_mb']} MB. Node load {vertical['node_load_ms']} ms, search
{vertical['node_search_ms']} ms, top {vertical['node_top_id']}.</p>
"""

    codec_lane_section = ""
    lane_path = Path(__file__).resolve().parent.parent / "labs/data/lane_report.json"
    if lane_path.exists():
        lanes = json.loads(lane_path.read_text(encoding="utf-8"))
        e8 = lanes["lanes"]["e8"]
        d4 = lanes["lanes"]["d4"]
        codec_lane_section = f"""
<h3>Codec lanes</h3>
<p>E8 residual: {e8['code_nbytes']} bytes/code, {e8['file_mb']} MB, Node top
{e8['node_top']}. D4: {d4['code_nbytes']} bytes/code, {d4['file_mb']} MB, Node top
{d4['node_top']}. Both checksummed; unknown codec rejected:
{lanes['unknown_codec_rejected']}.</p>
"""

    delta_section = ""
    delta_path = Path(__file__).resolve().parent.parent / "labs/data/delta_report.json"
    if delta_path.exists():
        delta = json.loads(delta_path.read_text(encoding="utf-8"))
        delta_section = f"""
<h3>Delta journal</h3>
<p>{delta['appended']} appends in {delta['append_ms']} ms to a
{delta['delta_mb']} MB journal; reload applies them to {delta['count_after_append']}
vectors with {delta['self_hits']}/{delta['appended']} self-hits. Full save
compacts in {delta['full_save_ms']} ms to {delta['compacted_mb']} MB.</p>
"""

    integrity_section = ""
    integrity_path = (
        Path(__file__).resolve().parent.parent / "labs/data/delta_integrity_report.json"
    )
    if integrity_path.exists():
        integrity = json.loads(integrity_path.read_text(encoding="utf-8"))
        integrity_section = f"""
<h3>Delta integrity</h3>
<p>{integrity['delta_magic'].strip()} CRC32: corrupt
{integrity['corrupt_rejected']}, truncated {integrity['truncated_rejected']}.
Auto-compaction at {integrity['auto_records_before']} records in
{integrity['auto_save_ms']} ms; manual save {integrity['manual_save_ms']} ms.</p>
"""

    delete_section = ""
    delete_path = (
        Path(__file__).resolve().parent.parent / "labs/data/delta_delete_report.json"
    )
    if delete_path.exists():
        deleted = json.loads(delete_path.read_text(encoding="utf-8"))
        delete_section = f"""
<h3>Delta tombstones</h3>
<p>{deleted['tombstoned']} tombstones in {deleted['delete_ms']} ms; reload
{deleted['reload_count']} vectors, deleted absent {deleted['deleted_absent']},
survivor self-hits {deleted['survivor_hits']}. Auto-compaction
{deleted['auto_save_ms']} ms, manual save {deleted['manual_save_ms']} ms.</p>
"""

    replay_section = ""
    replay_path = (
        Path(__file__).resolve().parent.parent / "labs/data/delta_replay_report.json"
    )
    if replay_path.exists():
        replay = json.loads(replay_path.read_text(encoding="utf-8"))
        replay_section = f"""
<h3>Batched replay</h3>
<p>{replay['records']} records ({replay['deletes']} tombstones): batch
{replay['batch_load_ms']} ms vs {replay['sequential_total_ms']} ms sequential,
{replay['speedup']}x, same keys {replay['same_keys']}.</p>
"""

    python_section = ""
    python_path = (
        Path(__file__).resolve().parent.parent / "labs/data/python_delta_report.json"
    )
    if python_path.exists():
        python_delta = json.loads(python_path.read_text(encoding="utf-8"))
        python_section = f"""
<h3>Python delta replay</h3>
<p>{python_delta['python_count']} keys match Node {python_delta['node_count']};
{python_delta['delta_records']} records, {python_delta['delta_deletes']} tombstones;
load {python_delta['load_ms']} ms, full save {python_delta['save_ms']} ms.</p>
"""

    writer_section = ""
    writer_path = (
        Path(__file__).resolve().parent.parent / "labs/data/python_delta_write_report.json"
    )
    if writer_path.exists():
        writer = json.loads(writer_path.read_text(encoding="utf-8"))
        writer_section = f"""
<h3>Python delta writer</h3>
<p>{writer['appended']} puts + {writer['deleted']} tombstones = {writer['delta_records']}
records / {writer['delta_mb']} MB; Node count {writer['node_count']}, keys match
{writer['keys_match']}; Node compaction {writer['node_save_ms']} ms.</p>
"""

    lane_section = ""
    lane_path = (
        Path(__file__).resolve().parent.parent / "labs/data/lane_sweep_report.json"
    )
    if lane_path.exists():
        lane = json.loads(lane_path.read_text(encoding="utf-8"))
        low = lane["pareto"][0] if lane.get("pareto") else None
        high = lane["pareto"][-1] if lane.get("pareto") else None
        real_line = ""
        real_path = Path(__file__).resolve().parent.parent / "labs/data/lane_real_report.json"
        if real_path.exists():
            real = json.loads(real_path.read_text(encoding="utf-8"))
            real_line = f" Real holdout: {real['pareto_count']} lanes on {real['dataset']['queries']} held-out queries from {real['dataset']['source']}."
        lane_section = f"""
<h3>Lane frontier</h3>
<p>{lane['passed']} / {lane['candidates']} candidates passed conformance;
{lane['pareto_count']} are Pareto non-dominated. Frontier runs
{low['metrics']['bytes_per_code']} B to {high['metrics']['bytes_per_code']} B per code.{real_line} <a href='lanes.html'>Open the leaderboard</a>.</p>
"""

    body = f"""
<h1>D4 store benchmark</h1>
<p>Two indexes built on D4 cells: a direct 4D index with exact reranking, and a
product-quantized index for higher dimensions (each 4D block becomes one D4
integer). Synthetic clustered data first, then real text embeddings; recall is
against exact brute force. Timings are pure Python/numpy on one core.</p>

<h2>4D index (20,000 vectors)</h2>
<table>
<tr><th>probes (cell radius)</th><th>recall@10</th><th>candidates</th><th>fraction</th><th>ms/query</th></tr>
{rows4}
</table>
<p>Brute force is {four['brute_ms']:.2f} ms/query. At radius 2.5 the index keeps
99.7% recall@10 while touching 8.8% of the data, and is about
{four['brute_ms'] / four['probes_2.5']['ms_per_query']:.1f}x faster.</p>

<h2>Scaling (4D, radius 2.5)</h2>
<table>
<tr><th>vectors</th><th>recall@10</th><th>fraction</th><th>index ms</th><th>brute ms</th><th>speedup</th></tr>
{rows_scale}
</table>
<p>The candidate fraction stays near 10% as N grows, so the speedup holds
(2-3x): the index examines a fixed share of the data instead of all of it.</p>

<h2>64D product quantization (10,000 vectors, 16 blocks)</h2>
<p>Reconstruction MSE {six['reconstruction_mse']:.2f}; mean code length
{six['mean_code_bits']:.0f} bits versus {six['raw_bits_float32']} bits for
float32, a {six['compression_ratio']:.1f}x compression. Brute force is
{six['brute_ms']:.2f} ms/query.</p>
<table>
<tr><th>mode</th><th>recall@10</th><th>candidates</th><th>fraction</th><th>ms/query</th></tr>
{pq_rows}
</table>
<p>ADC over decoded blocks plus exact rerank keeps 96.0% recall@10 at 300
candidates. Naive block voting is a negative result: it shortlists most of the
data and still loses recall. The win here is memory, not wall-clock.</p>

<h2>IVF coarse quantizer (64D)</h2>
<p>A k-means coarse quantizer assigns vectors to {ivf['nlist']} cells. Search
scans only the nearest cells with residual D4-PQ, then reranks.
{ivf['n']:,} vectors; brute force is {ivf['brute_ms']:.2f} ms/query.</p>
<table>
<tr><th>nprobe</th><th>recall@10</th><th>scanned</th><th>scanned fraction</th><th>ms/query</th></tr>
{rows_ivf}
</table>
<p>At nprobe=8 the index keeps 99.9% recall@10 while scanning 5.9% of the data,
about 4.3x faster than brute force. This is the sublinear step flat ADC was
missing.</p>

<h3>IVF scaling</h3>
<table>
<tr><th>vectors</th><th>nlist</th><th>recall@10</th><th>scanned</th><th>index ms</th><th>brute ms</th><th>speedup</th></tr>
{rows_ivf_scale}
</table>
{real_section}
{e8_section}
{packed_section}
{kv_section}
{compact_section}
{incremental_section}
{vant_section}
{vant_snapshot_section}
{vant_writable_section}
{vant_batch_section}
{vant_delete_section}
{vant_batch_delete_section}
{durable_section}
{vertical_section}
{codec_lane_section}
{lane_section}
{delta_section}
{integrity_section}
{delete_section}
{replay_section}
{python_section}
{writer_section}
"""
    return _page("mycelium - D4 store", body, "d4-store.html")


def build_lanes() -> str:
    report = json.loads(
        (Path(__file__).resolve().parent.parent / "labs/data/lane_sweep_report.json").read_text(
            encoding="utf-8"
        )
    )
    rows = ""
    for row in report.get("pareto", []):
        metrics = row["metrics"]
        rows += (
            "<tr>"
            f"<td><code>{html.escape(row['lane_id'])}</code></td>"
            f"<td>{html.escape(row['spec']['kernel'])}</td>"
            f"<td>{metrics['bytes_per_code']}</td>"
            f"<td>{metrics['mse']:.8f}</td>"
            f"<td>{metrics['self_hit']:.3f}</td>"
            f"<td>{metrics['encode_ms']:.1f}</td>"
            f"<td>{metrics['decode_ms']:.1f}</td>"
            f"<td><code>{html.escape(row['spec_hash'][:12])}</code></td>"
            "</tr>"
        )

    real_section = ""
    real_path = Path(__file__).resolve().parent.parent / "labs/data/lane_real_report.json"
    if real_path.exists():
        real = json.loads(real_path.read_text(encoding="utf-8"))
        real_rows = ""
        for row in real.get("pareto", []):
            metrics = row["metrics"]
            real_rows += (
                "<tr>"
                f"<td><code>{html.escape(row['lane_id'])}</code></td>"
                f"<td>{metrics['bytes_per_code']}</td>"
                f"<td>{metrics['mse']:.8f}</td>"
                f"<td>{metrics['recall_at_10'] * 100:.1f}%</td>"
                f"<td>{metrics['encode_ms']:.0f}</td>"
                f"<td>{metrics['decode_ms']:.0f}</td>"
                f"<td>{metrics['search_ms']:.1f}</td>"
                f"<td><code>{html.escape(row['spec_hash'][:12])}</code></td>"
                "</tr>"
            )
        real_section = f"""
<h2>Real-corpus holdout</h2>
<p class='lead'>20 Newsgroups LSA, {real['dataset']['train']} fit vectors and
{real['dataset']['queries']} held-out queries. This is the honest check that the
synthetic self-hit table cannot provide. The metric is recall@10 against exact
brute force on the source vectors.</p>
<p><span class="k">source</span> <code>{html.escape(real['dataset']['source'])}</code>
&middot; <span class="k">dim</span> {real['dataset']['dim']}
&middot; <span class="k">train</span> {real['dataset']['train']}
&middot; <span class="k">queries</span> {real['dataset']['queries']}
&middot; <span class="k">pareto</span> {real['pareto_count']}/{real['candidates']}
&middot; <span class="k">corpus</span> <code>{html.escape(real['corpus']['hash'][:16])}</code></p>
<table>
<tr><th>lane</th><th>bytes</th><th>MSE</th><th>recall@10</th>
<th>encode ms</th><th>decode ms</th><th>search ms</th><th>spec</th></tr>
{real_rows}
</table>
<p>Full real-corpus scores:
<a href="data/lane_real_scores.jsonl"><code>lane_real_scores.jsonl</code></a>.
Raw report: <a href="data/lane_real_report.json"><code>lane_real_report.json</code></a>.</p>
"""

    vote_section = ""
    vote_path = Path(__file__).resolve().parent.parent / "labs/data/lane_promotion_vote.json"
    if vote_path.exists():
        vote = json.loads(vote_path.read_text(encoding="utf-8"))
        counts = vote["tally"]["counts"]
        objections = "".join(
            f"<li>{html.escape(item)}</li>" for item in vote.get("objections", [])
        )
        vote_section = f"""
<h2>Promotion dry run</h2>
<p class='lead'><b>Simulated role panel, not a community vote.</b> This exercises
the proposal, evidence, ballot, dissent, and quorum mechanics. It is advisory
and cannot change the default.</p>
<p><span class="k">proposal</span> <code>{html.escape(vote['proposal']['from'])}</code>
&rarr; <code>{html.escape(vote['proposal']['to'])}</code>
&middot; <span class="k">simulated voters</span> {vote['tally']['total']}
&middot; <span class="k">keep</span> {counts['keep']}
&middot; <span class="k">promote</span> {counts['promote']}
&middot; <span class="k">abstain</span> {counts['abstain']}
&middot; <span class="k">recommendation</span> <code>{html.escape(vote['recommendation'])}</code>
&middot; <span class="k">binding</span> {vote['binding']}</p>
<p>The split is the useful part: storage/migration roles kept 6+5; accuracy and
agent roles promoted 7+5. The real holdout gain is +0.6 recall points for
+8 B/code. The default remains <code>packed-residual-e8</code> 6+5.</p>
<ul>{objections}</ul>
<p>Raw vote: <a href="data/lane_promotion_vote.json"><code>lane_promotion_vote.json</code></a>.
Mechanism: <code>docs/PROMOTION.md</code>.</p>
"""

    body = f"""
<h1>Lane leaderboard</h1>
<p class="lead">Two frontiers: the fixed synthetic corpus used by the community
worker, and a real 20 Newsgroups LSA holdout. Neither is a universal ranking. A
lane enters only after conformance passes; promotion to the default requires
review, a holdout check, and a release.</p>

<h2>Synthetic fixed corpus (T33)</h2>
<p><span class="k">corpus</span> <code>{html.escape(report['corpus']['hash'][:16])}</code>
&middot; <span class="k">dim</span> {report['corpus']['dim']}
&middot; <span class="k">samples</span> {report['corpus']['samples']}
&middot; <span class="k">code</span> {html.escape(report['code_version'])}
&middot; <span class="k">passed</span> {report['passed']}/{report['candidates']}</p>

<table>
<tr><th>lane</th><th>kernel</th><th>bytes</th><th>MSE</th><th>self-hit</th>
<th>encode ms</th><th>decode ms</th><th>spec</th></tr>
{rows}
</table>
{real_section}
{vote_section}
<h2>Status ladder</h2>
<pre><code>proposed -> measured -> reproduced -> vetted -> accepted -> default
                                                     &rarr; deprecated</code></pre>
<p><b>measured</b> means a schema-valid data submission. <b>reproduced</b> means
the fixed-corpus metrics match a known score row. <b>vetted</b> requires review,
a real-corpus holdout, and conformance in Python and Node. <b>accepted</b> and
<b>default</b> require a release, never a silent rewrite of existing collections.</p>

<h2>Submit a result</h2>
<p>Submit data, not code. The validator never executes the command.</p>
<pre><code>python -m experiments.lane_submit --result path/to/submission.json</code></pre>
<p>Reference payload:
<a href="data/lane_submission_example.json"><code>lane_submission_example.json</code></a>.
Full scores: <a href="data/lane_scores.jsonl"><code>lane_scores.jsonl</code></a>.
Raw report: <a href="data/lane_sweep_report.json"><code>lane_sweep_report.json</code></a>.
Schema: <a href="data/lane_submission.schema.json"><code>lane_submission.schema.json</code></a>.</p>

<h2>Current default</h2>
<p><code>packed-residual-e8</code>, base 6 + residual 5. See
<code>labs/LANE_DEFAULT.md</code> for the promotion checklist.</p>
"""
    return _page("mycelium - lane leaderboard", body, "lanes.html")



def build_succession() -> str:
    report = json.loads(
        (Path(__file__).resolve().parent.parent / "labs/data/succession_report.json").read_text(
            encoding="utf-8"
        )
    )
    rows = ""
    for item in report["generations"]:
        rows += (
            "<tr>"
            f"<td><code>{html.escape(item['generation'])}</code></td>"
            f"<td>{item['count']}</td>"
            f"<td>{item['vector_mse']:.8f}</td>"
            f"<td>{item['max_abs_error']:.6f}</td>"
            f"<td>{item['recall_at_k'] * 100:.1f}%</td>"
            f"<td>{item['bytes']}</td>"
            f"<td>{item['bytes_per_vector']:.2f}</td>"
            "</tr>"
        )
    checks = "".join(
        f"<li><b>{'PASS' if item['ok'] else 'FAIL'}</b> {html.escape(item['name'])}</li>"
        for item in report["checks"]
    )
    dynamic = report["dynamic"]
    body = f"""
<h1>Storage succession</h1>
<p class="lead">A corpus must survive the storage mechanism. This proof moves one
deterministic corpus through an exact snapshot, D4, E8, a chained lossy
transition, four shards, and a portable <code>MYCS3</code> file. Keys and
payloads stay exact; compact generations report reconstruction error and recall
instead of claiming byte equality.</p>

<p><span class="k">status</span> <code>{html.escape(report['status'])}</code>
&middot; <span class="k">records</span> {report['dataset']['count']}
&middot; <span class="k">dim</span> {report['dataset']['dim']}
&middot; <span class="k">seed</span> {report['dataset']['seed']}
&middot; <span class="k">selected successor</span>
<code>{html.escape(report['policy']['selected'])}</code></p>

<table>
<tr><th>generation</th><th>count</th><th>MSE</th><th>max error</th>
<th>recall@10</th><th>bytes</th><th>B/vector</th></tr>
{rows}
</table>

<h2>What else is checked</h2>
<ul>{checks}</ul>
<p>Post-migration mutation: <b>{dynamic['count']}</b> records after 16 inserts
and 8 deletes, MSE <b>{dynamic['vector_mse']:.8f}</b>, recall@10
<b>{dynamic['recall_at_k'] * 100:.1f}%</b>.</p>

<h2>Least-volatile policy</h2>
<p>Fewest changed generation fields wins first, then reconstruction loss, then
bytes. The proof selects <code>{html.escape(report['policy']['selected'])}</code>:
it changes only <code>compact</code> from the exact generation, while D4 also
changes the codec. A candidate that exceeds <code>{report['policy']['max_mse']}</code>
MSE, falls below <code>{report['policy']['min_recall']}</code> recall, or changes
more than <code>{report['policy']['max_changes']}</code> fields is rejected.</p>

<h2>Boundaries</h2>
<p>This is a local, one-writer proof. It does not claim distributed succession,
online migration under load, arbitrary third-party codecs, or real-embedding
quality. The report is evidence, not a default-lane change. Raw report:
<a href="data/succession_report.json"><code>succession_report.json</code></a>.
Method: <code>docs/SUCCESSION.md</code>.</p>
"""
    return _page("mycelium - storage succession", body, "succession.html")


def build_lab() -> str:
    body = r"""
<style>
.labbox{background:#11151f;border:1px solid #232a3a;border-radius:12px;padding:18px;margin:18px 0}
.labrow{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:10px 0}
.labrow label{display:flex;gap:8px;align-items:flex-start;max-width:78ch;color:#b9c2d4}
.labrow input{margin-top:4px}
button{background:#182033;color:#e8edf7;border:1px solid #33415f;border-radius:8px;padding:8px 12px;font:inherit;cursor:pointer}
button:disabled{opacity:.45;cursor:not-allowed}
button:hover:not(:disabled){border-color:#4aa3ff}
progress{width:min(100%,520px);height:10px;accent-color:#8affc1}
.badges{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}
.badge{border:1px solid #33415f;border-radius:999px;padding:3px 9px;font-size:12px;color:#cfd6e4;background:#0f131c}
.badge.on{border-color:#8affc1;color:#8affc1}
.pareto td{background:rgba(138,255,193,.06)}
.muted{color:#7f8ba3;font-size:13px}
#results tr{cursor:default}
</style>
<h1>Browser lab</h1>
<p class="lead">A local-only E8/D4 lane sweep. The fixed synthetic corpus and
every codec run stay in this tab; there is no upload endpoint and no background
worker after the tab closes.</p>

<div class="labbox">
  <div class="labrow">
    <label><input type="checkbox" id="consent">
      <span><b>Use this device for this job.</b> I understand the tab will use
      one CPU worker while it is open. I can stop it at any time. The page pauses
      when hidden and stops when closed.</span></label>
  </div>
  <div class="labrow">
    <label style="max-width:none">Runs
      <input id="runs" type="number" min="1" max="1000" value="1" style="width:72px;background:#0f131c;color:#e8edf7;border:1px solid #33415f;border-radius:6px;padding:5px 7px;font:inherit"
        title="Each run uses a new deterministic corpus seed; 100 runs is 5,600 lane evaluations.">
    </label>
    <button id="run" disabled>Run job</button>
    <button id="stop" disabled>Stop</button>
    <button id="export" disabled>Export JSON</button>
    <span id="status" class="muted">Idle. Nothing is running.</span>
  </div>
  <progress id="progress" value="0" max="1"></progress>
  <div id="stats" class="muted">0 / 1 run &middot; 0 lanes &middot; frontier 0</div>
  <div class="badges" id="badges">
    <span class="badge" data-badge="first">first sweep</span>
    <span class="badge" data-badge="pareto">pareto hunter</span>
    <span class="badge" data-badge="small">byte forager</span>
    <span class="badge" data-badge="full">full grid</span>
  </div>
</div>

<div class="note"><b>What is being computed?</b> 56 reviewed E8/D4 lane parameter
combinations on a deterministic 192-vector corpus with 64 held-out queries.
Each run gets a new corpus seed; 100 runs is 5,600 lane evaluations. Bytes,
reconstruction MSE, and exact recall@10 are measured locally. A 100% result here
is possible on this synthetic corpus; it is not a real-corpus claim or a
promotion vote.</div>

<h2>Results</h2>
<p class="muted" id="corpus">No sweep yet.</p>
<table id="results"><thead><tr><th>lane</th><th>pareto runs</th><th>bytes</th><th>mean MSE</th><th>mean recall@10</th><th>mean search ms</th></tr></thead><tbody></tbody></table>

<script type="module">
const consent = document.getElementById('consent');
const runButton = document.getElementById('run');
const runsInput = document.getElementById('runs');
const stopButton = document.getElementById('stop');
const exportButton = document.getElementById('export');
const status = document.getElementById('status');
const progress = document.getElementById('progress');
const stats = document.getElementById('stats');
const badges = document.getElementById('badges');
const results = document.querySelector('#results tbody');
const corpusLabel = document.getElementById('corpus');
let worker = null;
let lastResult = null;

function setBadge(name, on) {
  const node = badges.querySelector(`[data-badge="${name}"]`);
  if (node) node.classList.toggle('on', Boolean(on));
}
function stopWorker(message) {
  if (worker) {
    worker.terminate();
    worker = null;
  }
  runButton.disabled = !consent.checked;
  runsInput.disabled = false;
  stopButton.disabled = true;
  if (message) status.textContent = message;
}
function renderRow(row, paretoIds) {
  const tr = document.createElement('tr');
  if (paretoIds.has(row.lane_id)) tr.className = 'pareto';
  const cells = [
    row.lane_id,
    `${row.pareto_runs}/${row.runs}`,
    row.bytes,
    row.mse.toExponential(2),
    `${(row.recall_at_10 * 100).toFixed(1)}%`,
    row.search_ms.toFixed(1),
  ];
  for (const value of cells) {
    const td = document.createElement('td');
    td.textContent = value;
    tr.appendChild(td);
  }
  results.appendChild(tr);
}
function start() {
  if (!consent.checked) return;
  stopWorker();
  const runs = Math.max(1, Math.min(1000, Math.floor(Number(runsInput.value) || 1)));
  runsInput.value = String(runs);
  results.textContent = '';
  progress.value = 0;
  progress.max = runs;
  stats.textContent = `0 / ${runs} run${runs === 1 ? '' : 's'} · 0 lanes · frontier 0`;
  status.textContent = `Starting local job (${runs} run${runs === 1 ? '' : 's'})…`;
  exportButton.disabled = true;
  lastResult = null;
  setBadge('first', true);
  setBadge('pareto', false);
  setBadge('small', false);
  setBadge('full', false);
  runsInput.disabled = true;
  worker = new Worker(new URL('js/lane-lab-worker.mjs', document.baseURI), { type: 'module' });
  worker.onmessage = (event) => {
    const message = event.data;
    if (message.type === 'run-progress') {
      progress.value = message.run;
      progress.max = message.runs;
      stats.textContent = `${message.run} / ${message.runs} run${message.runs === 1 ? '' : 's'} · ${message.lanes} lanes · frontier ${message.frontier}`;
    } else if (message.type === 'done') {
      try {
        lastResult = message;
        const rows = message.rows || [];
        const paretoIds = new Set(message.pareto_ids || []);
        for (const row of rows) renderRow(row, paretoIds);
        progress.value = message.runs || 1;
        const best = message.best_bytes && Number.isFinite(message.best_bytes.bytes) ? `${message.best_bytes.bytes} B` : 'n/a';
        stats.textContent = `${message.runs || 1} run${(message.runs || 1) === 1 ? '' : 's'} · ${rows.length} lanes · frontier ${paretoIds.size} · best ${best}`;
        status.textContent = `Done in ${Number(message.elapsed_ms || 0).toFixed(0)} ms. ${message.runs || 1} run${(message.runs || 1) === 1 ? '' : 's'} local only; nothing was uploaded.`;
        corpusLabel.textContent = `${message.corpus.source} · ${message.corpus.train} fit · ${message.corpus.queries} queries · ${message.corpus.dim}D · ${message.runs || 1} run${(message.runs || 1) === 1 ? '' : 's'}`;
        setBadge('pareto', paretoIds.size > 0);
        setBadge('small', rows.some((row) => row.bytes <= 32));
        setBadge('full', rows.length === 56);
        exportButton.disabled = false;
        runButton.disabled = false;
        runsInput.disabled = false;
        stopButton.disabled = true;
        worker = null;
      } catch (error) {
        status.textContent = `Result error: ${error.message || error}`;
      }
    }
  };
  worker.onerror = (error) => {
    status.textContent = `Worker error: ${error.message || 'unknown'}`;
    stopWorker('Stopped after error.');
  };
  runButton.disabled = true;
  stopButton.disabled = false;
  worker.postMessage({ type: 'run', dim: 64, train: 192, queries: 64, seed: 39, runs });
}
consent.addEventListener('change', () => {
  runButton.disabled = !consent.checked || Boolean(worker);
});
runButton.addEventListener('click', start);
stopButton.addEventListener('click', () => stopWorker('Stopped. No worker is running.'));
exportButton.addEventListener('click', () => {
  if (!lastResult) return;
  const blob = new Blob([JSON.stringify(lastResult, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'mycelium-local-lane-sweep.json';
  a.click();
  URL.revokeObjectURL(url);
});
document.addEventListener('visibilitychange', () => {
  if (document.hidden && worker) stopWorker('Paused because the tab is hidden. Click Run to resume.');
});
window.addEventListener('beforeunload', () => { if (worker) worker.terminate(); });
</script>
"""
    return _page("mycelium - browser lab", body, "lab.html")


def main() -> None:
    WEB.mkdir(parents=True, exist_ok=True)

    # Penrose
    tiling = penrose_tiling(radius=34.0)
    save_penrose_html(WEB / "penrose.html", tiling, "Penrose tiling (pentagrid)")

    # Duoprism viewers
    A = duoprism(5, 12)
    cases = {
        "halfstep-p": rot_xy_zw(np.pi / 5, 0.0),
        "halfstep-both": rot_xy_zw(np.pi / 5, np.pi / 12),
        "generic-6deg": isoclinic(2 * np.pi / 60, "right"),
    }
    intersections = {}
    for slug, R in cases.items():
        rep, B, iv, metrics = analyze(slug, A, R)
        intersections[slug] = iv
        duoprism_viewer(WEB / f"duoprism-{slug}.html", f"{{5}}x{{12}} - {slug}", A, B, iv)

    # D4 quantizer viewer
    build_d4_viewer(WEB / "d4.html")

    # 600-cell and 24-cell
    p600 = cell600()
    save_html(
        WEB / "600cell.html",
        groups=[{"name": "600-cell", "color": "#c792ff", "alpha": 0.5,
                 "vertices": p600.vertices, "edges": p600.edges}],
        title="600-cell (120 vertices = unit quaternions)",
    )
    p24 = cell24()
    save_html(
        WEB / "24cell.html",
        groups=[{"name": "24-cell (D4 roots)", "color": "#8affc1", "alpha": 0.7,
                 "vertices": p24.vertices, "edges": p24.edges}],
        title="24-cell (D4 lattice cell)",
    )

    # 120 vs 120 comparison
    iv = intersections["halfstep-p"]
    save_html(
        WEB / "compare120.html",
        groups=[
            {"name": "600-cell (closed under quaternions)", "color": "#c792ff",
             "alpha": 0.35, "vertices": p600.vertices, "edges": p600.edges},
            {"name": "duoprism intersection (not a group)", "color": "#ffb347",
             "alpha": 0.45, "vertices": iv, "edges": hull_edges(iv)},
        ],
        title="120 vertices: 600-cell vs duoprism intersection",
    )

    (WEB / "index.html").write_text(build_index(), encoding="utf-8")
    (WEB / "findings.html").write_text(build_findings(), encoding="utf-8")
    (WEB / "duoprism.html").write_text(build_duoprism_hub(), encoding="utf-8")
    (WEB / "d4-store.html").write_text(build_d4_store(), encoding="utf-8")
    (WEB / "lanes.html").write_text(build_lanes(), encoding="utf-8")
    (WEB / "succession.html").write_text(build_succession(), encoding="utf-8")
    (WEB / "lab.html").write_text(build_lab(), encoding="utf-8")

    data_dir = WEB / "data"
    data_dir.mkdir(exist_ok=True)
    for name in ("lane_sweep_report.json", "lane_scores.jsonl", "lane_submission_example.json", "lane_submission.schema.json", "lane_real_report.json", "lane_real_scores.jsonl", "lane_promotion_vote.json", "succession_report.json"):
        source = Path(__file__).resolve().parent.parent / "labs/data" / name
        if source.exists():
            (data_dir / name).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

    # The Pages contract. Without a 404.html, Pages answers every unknown path
    # with the home document at 200 - which is what made /sitemap.xml and
    # /robots.txt return HTML before these files existed.
    (WEB / "404.html").write_text(
        _page(
            "404 - not found",
            "<h1>404</h1><p>That page does not exist here.</p>"
            "<p><a href='/'>Back home</a></p>",
            noindex=True,
        ),
        encoding="utf-8",
    )
    pages = sorted(p.stem for p in WEB.glob("*.html") if p.stem != "404")
    urls = [SITE + ("/" if slug == "index" else f"/{slug}") for slug in pages]
    sitemap = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{u}</loc><lastmod>{SITE_UPDATED}</lastmod></url>\n" for u in urls)
        + "</urlset>\n"
    )
    render_og_png(WEB / "og.png")
    (WEB / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    (WEB / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n", encoding="utf-8"
    )
    (WEB / "_headers").write_text(_HEADERS, encoding="utf-8")
    (WEB / "_routes.json").write_text(
        json.dumps({"version": 1, "include": ["/api/*"], "exclude": []}, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    (WEB / "host-policy.json").write_text(
        json.dumps(HOST_POLICY, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (WEB / "task-manifest.json").write_text(
        json.dumps(build_task_manifest(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    print(f"built static site in {WEB}")
    for path in sorted(WEB.glob("*.html")):
        print(f"  {path.name:32} {path.stat().st_size//1024:5d} KB")


if __name__ == "__main__":
    main()
