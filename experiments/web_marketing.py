"""Marketing and onboarding copy for the committed static site.

The site is generated, not hand-edited. These bodies are intentionally plain
HTML so ``experiments/build_web.py`` can keep one page shell, one stylesheet,
and one set of canonical/OG/sitemap rules for every route.
"""

from __future__ import annotations


def home_body() -> str:
    return """
<section class="hero">
  <div class="hero-copy">
    <span class="eyebrow">0.2.0 research preview &middot; MIT</span>
    <h1>A database engine for geometric vector codes.</h1>
    <p class="lead">mycelium stores vectors as compact, decodable E8 and D4
    codes. Python writes, Node reads and writes, and one checksummed snapshot
    moves between them without a service in the middle.</p>
    <div class="cta">
      <a class="btn primary" href="/hobbyist">Start locally</a>
      <a class="btn" href="/developer">Build with the API</a>
      <a class="btn ghost" href="/d4-store">See the proof</a>
    </div>
    <p class="small">Package <code>mycelium-db</code> on
    <a href="https://www.npmjs.com/package/mycelium-db">npm</a>,
    <a href="https://pypi.org/project/mycelium-db/">PyPI</a>, and
    <a href="https://crates.io/crates/mycelium-db">crates.io</a> &middot;
    Python import <code>mycelium</code> &middot; Node CLI <code>mycelium-db</code></p>
  </div>
  <div class="terminal" aria-label="Example session">
    <div class="terminal-bar"><span></span><span></span><span></span><em>quickstart</em></div>
    <pre><code><span class="prompt">$</span> pip install mycelium-db
<span class="prompt">$</span> python - &lt;&lt;'PY'
from mycelium import MyceliumDB

with MyceliumDB.open(
    "notes.npz", dim=64, compact=True
) as db:
    db.put_many(keys, vectors, payloads)
    hits = db.search(query, k=5)
    db.export_portable("notes.mycs")
PY</code></pre>
    <div class="terminal-foot">Python writes. Node reads the same
    <code>MYCS3</code> file.</div>
  </div>
</section>

<div class="stats">
  <div class="stat"><b>93 B</b><span>per 64D E8 code</span></div>
  <div class="stat"><b>0.953 MB</b><span>compact snapshot</span></div>
  <div class="stat"><b>99.0%</b><span>recall@10</span></div>
  <div class="stat"><b>21.5 ms</b><span>Node load</span></div>
</div>
<p class="small stats-note">Historical receipts from the named harnesses. The
compact figures are the 10k x 64D receipt; the Node load is the 918-chunk Vant
slice. Timings are one local core; results vary by host and corpus.</p>

<h2>Three properties</h2>
<div class="grid">
  <article class="card">
    <div class="bar" style="background:#ffbf69"></div>
    <h3>Codes you can decode</h3>
    <p>Every stored vector has a deterministic decoder and a measured error
    budget. Compact lanes are lossy: the decoder returns the quantized vector,
    not the original input. No opaque embedding blob and no vendor-only index
    format.</p>
  </article>
  <article class="card">
    <div class="bar" style="background:#6ab7ff"></div>
    <h3>Portable by default</h3>
    <p>A checksummed <code>MYCS3</code> snapshot is the interchange format.
    Python and Node read the same bytes, with the same keys and payloads.</p>
  </article>
  <article class="card">
    <div class="bar" style="background:#7ef0b2"></div>
    <h3>A measured frontier</h3>
    <p>E8, D4, residual, and packed lanes are measured on bytes, MSE, recall,
    and latency. The default lane is explicit and can be replaced.</p>
  </article>
</div>

<h2>How it works</h2>
<div class="grid">
  <article class="card"><div class="bar" style="background:#ffbf69"></div>
    <h3>1. Encode</h3><p>A vector is quantized to a compact E8 or D4 code.
    The code has a deterministic decoder and a measured error budget.</p></article>
  <article class="card"><div class="bar" style="background:#6ab7ff"></div>
    <h3>2. Snapshot</h3><p>The code, manifest, and fitted parameters become one
    checksummed <code>MYCS3</code> file. Deltas append to a <code>MYCD3</code>
    journal.</p></article>
  <article class="card"><div class="bar" style="background:#7ef0b2"></div>
    <h3>3. Search</h3><p>A query is encoded the same way, candidates come from
    the code or an index, and the decoded candidates are reranked with exact
    float32 distance. That is not exact original-vector recall.</p></article>
</div>

<h2>Pick your lane</h2>
<p class="lead">One engine, three surfaces. The core does not fork by audience;
the vocabulary, defaults, and on-ramp do.</p>
<div class="lane-grid">
  <a class="lane-card" href="/hobbyist">
    <span class="tag">hobbyist</span>
    <h3>Compact search</h3>
    <p>Index notes or images with one default lane. No codec tuning and no
    benchmark setup.</p>
    <span class="arrow">Start here &rarr;</span>
  </a>
  <a class="lane-card" href="/developer">
    <span class="tag">developer</span>
    <h3>Codec lanes</h3>
    <p>Choose a lane, prove it on your corpus, and ship Python or Node without
    rewriting stored bytes.</p>
    <span class="arrow">Build with it &rarr;</span>
  </a>
  <a class="lane-card" href="/agent">
    <span class="tag">agent</span>
    <h3>JSON operations</h3>
    <p>Deterministic commands, stable identifiers, explicit exit codes, and no
    interactive prompts.</p>
    <span class="arrow">Automate it &rarr;</span>
  </a>
</div>

<h2>Run it on your hardware</h2>
<p class="lead">A 60-second smoke, a 24-hour soak, or a SIFT 100k/1M profile
all use one command and a durable receipt. Opt in to data-only lane solves
while you test if you want to contribute to the frontier.</p>
<p><a class="btn" href="/audit">Open the community audit ladder</a></p>

<h2>Proof, not vibes</h2>
<p class="lead">The public holdout is 20 Newsgroups LSA. Recall is against exact
brute force, not a synthetic self-hit.</p>
<table class="proof-table">
<tr><th>lane</th><th>bytes / 64D vector</th><th>real holdout recall@10</th><th>role</th></tr>
<tr><td><code>packed-d4</code> 6-bit</td><td>48 B</td><td>92.9%</td><td>smallest code</td></tr>
<tr><td><code>packed-residual-e8</code> 6+5</td><td>93 B</td><td>96.8%</td><td>default</td></tr>
<tr><td><code>packed-e8</code> 7+5</td><td>101 B</td><td>97.4%</td><td>accuracy lane</td></tr>
</table>
<p><a href="/lanes">Open the full lane leaderboard</a> &middot;
<a href="/d4-store">Read the benchmark receipts</a>.</p>

<h2>What is real</h2>
<div class="split">
  <div class="panel">
    <h3>Shipping today</h3>
    <ul>
      <li>Python and Node read and write <code>MYCS3</code> snapshots.</li>
      <li><code>MYCD3</code> deltas replay puts and tombstones with CRC32.</li>
      <li>One-writer local DB with WAL, close-on-context, and checksums.</li>
      <li>Local 4-shard fanout and a bounded browser lab.</li>
      <li>Registry installs on npm, PyPI, and crates.io at 0.2.0.</li>
      <li>HTTP JSON API, PostgreSQL-wire SQL, branches, backups, transactions,
      replication, and vector shards.</li>
      <li>Version-gated release lane with npm and PyPI provenance.</li>
    </ul>
  </div>
  <div class="panel">
    <h3>Not yet</h3>
    <ul>
      <li>Multi-writer consensus or cross-shard transactions. Local one-way
      replication and an HTTP target exist, but they are not a cluster.</li>
      <li>Online shard rebalancing and a managed control plane.</li>
      <li>Universal ranking or competitor-parity claims beyond the recorded
      S2/S5 slices. The frontier is corpus-specific.</li>
    </ul>
  </div>
</div>

<h2>From the geometry lab</h2>
<p>mycelium started as a question about 4D geometry: can a lattice, a
quasicrystal, or the 600-cell become a useful storage primitive? The store is
the part that survived contact with benchmarks. The geometry notes, negative
results, and viewers are still public.</p>
<div class="cta">
  <a class="btn" href="/research">Research notes</a>
  <a class="btn ghost" href="/lab">Run the browser lab</a>
</div>
"""


def install_body() -> str:
    return """
<h1>Install mycelium-db.</h1>
<p class="lead">The same package name on npm, PyPI, and crates.io. Start from a
registry, or clone the repository when you want the examples, experiments,
browser lab, and site build.</p>
<div class="grid">
  <a class="card" href="https://pypi.org/project/mycelium-db/">
    <div class="bar" style="background:#6ab7ff"></div>
    <h3>Python</h3>
    <p><code>pip install mycelium-db</code><br>Import <code>mycelium</code>.
    Optional native wheel: <code>mycelium-db-native</code>.</p>
  </a>
  <a class="card" href="https://www.npmjs.com/package/mycelium-db">
    <div class="bar" style="background:#7ef0b2"></div>
    <h3>Node</h3>
    <p><code>npm install mycelium-db</code><br>CLI <code>mycelium-db</code>.
    Reads and writes the same <code>MYCS3</code> snapshots.</p>
  </a>
  <a class="card" href="https://crates.io/crates/mycelium-db">
    <div class="bar" style="background:#ffbf69"></div>
    <h3>Rust</h3>
    <p><code>cargo add mycelium-db</code><br>Library crate
    <code>mycelium_core</code>.</p>
  </a>
</div>

<h2>From a checkout</h2>
<p>Clone when you want the research tree, runnable examples, and the generated
site source:</p>
<pre><code>git clone https://github.com/dhaupin/mycelium.git
cd mycelium
pip install -e ".[dev,plot,experiments]"
python -m examples.quickstart</code></pre>

<h2>Pick a lane</h2>
<div class="grid">
  <a class="card" href="/hobbyist"><div class="bar" style="background:#7ef0b2"></div>
    <h3>Start locally</h3><p>Install, index your notes, search locally,
    and export one portable snapshot.</p></a>
  <a class="card" href="/developer"><div class="bar" style="background:#6ab7ff"></div>
    <h3>Build with the API</h3><p>Choose a codec lane, prove it on your corpus,
    and ship Python or Node without rewriting stored bytes.</p></a>
  <a class="card" href="/agent"><div class="bar" style="background:#ffbf69"></div>
    <h3>Automate it</h3><p>Stable JSON commands, explicit exit codes, and no
    interactive prompts.</p></a>
</div>

<h2>What is published</h2>
<table>
<tr><th>surface</th><th>version</th><th>install</th></tr>
<tr><td>Python</td><td>0.2.0</td><td><code>pip install mycelium-db</code></td></tr>
<tr><td>Node</td><td>0.2.0</td><td><code>npm install mycelium-db</code></td></tr>
<tr><td>Rust</td><td>0.2.0</td><td><code>cargo add mycelium-db</code></td></tr>
<tr><td>Native Python</td><td>0.2.0</td><td><code>pip install mycelium-db-native</code></td></tr>
</table>
<p class="small">0.2.0 is the first tagged, provenance-bearing release. npm
and both PyPI projects carry attestations. 0.1.0 was the untagged bootstrap.</p>
"""


def hobbyist_body() -> str:
    return """
<h1>Search your own notes locally.</h1>
<p class="lead">One install, one default lane, one portable file. You do not
need to know what E8 means to use it.</p>
<div class="cta">
  <a class="btn primary" href="#install">Install</a>
  <a class="btn ghost" href="/developer">I need the API</a>
</div>

<h2 id="install">1. Install</h2>
<pre><code>pip install mycelium-db</code></pre>
<p class="small">Python 3.11+ and numpy. No server, no account, no network
calls at query time. From a checkout, use <code>git clone
https://github.com/dhaupin/mycelium.git</code> and <code>pip install -e .</code>.</p>

<h2>2. Index and search</h2>
<pre><code>from mycelium import MyceliumDB

with MyceliumDB.open("notes.npz", dim=64, compact=True) as db:
    db.put_many(
        ["note-1", "note-2"],
        [vector_a, vector_b],
        [{"title": "First note"}, {"title": "Second note"}],
    )
    hits = db.search(query, k=5)
    for hit in hits:
        print(hit.key, hit.distance, hit.payload)
    db.export_portable("notes.mycs")</code></pre>
<p class="small">The default lane is <code>packed-residual-e8</code> 6+5:
93 bytes per 64D vector, with a decoded vector for exact reranking.</p>

<h2>3. Read it anywhere</h2>
<pre><code>mycelium-db search notes.mycs --vector "[0.1, 0.2, ...]" --k 5 --json</code></pre>
<p>Node reads the same file. There is no Python sidecar and no conversion step.</p>

<h2>What you get</h2>
<div class="grid">
  <article class="card"><div class="bar" style="background:#7ef0b2"></div>
    <h3>Compact</h3><p>A code-only snapshot is a fraction of float32 storage.</p></article>
  <article class="card"><div class="bar" style="background:#6ab7ff"></div>
    <h3>Exact enough</h3><p>The decoded vector reranks candidates, so search
    returns real neighbours, not approximate labels.</p></article>
  <article class="card"><div class="bar" style="background:#ffbf69"></div>
    <h3>Portable</h3><p>One checksummed file moves between Python and Node.</p></article>
  <article class="card"><div class="bar" style="background:#c6a2ff"></div>
    <h3>Fast</h3><p>Local reads and searches; no network hop in the query path.</p></article>
</div>

<h2>What stays out of your way</h2>
<ul>
  <li>No codec tuning, lane sweeps, or benchmark setup.</li>
  <li>No service to run and no account to create.</li>
  <li>One writer per path, with a lock that fails closed.</li>
  <li>Checksummed saves and exports; corrupt files are rejected.</li>
</ul>

<h2>Help test it while you use it</h2>
<p>Run the 60-second soak on your laptop, or opt in to a few data-only lane
solves. Nothing uploads automatically, and the commands work offline.</p>
<p><a class="btn ghost" href="/audit">Run a community audit</a></p>

<h2>When you outgrow the default</h2>
<p>The developer lane exposes the codec registry, the <code>MYCS3</code> and
<code>MYCD3</code> formats, and the lane benchmark harness. You can swap search
policy without changing the bytes already on disk.</p>
<p><a class="btn" href="/developer">Open the developer lane</a></p>
"""


def developer_body() -> str:
    return """
<h1>Choose a lane. Prove it. Ship it.</h1>
<p class="lead">The installed package is small on purpose: <code>MyceliumDB</code>,
<code>MyceliumKV</code>, <code>LaneSpec</code>, and <code>SearchSpec</code>. The
benchmark harness and the browser lab stay outside it.</p>
<div class="cta">
  <a class="btn primary" href="#install">Install</a>
  <a class="btn ghost" href="/d4-store">See the benchmarks</a>
</div>

<h2 id="install">Install</h2>
<pre><code>pip install mycelium-db        # Python
npm install mycelium-db        # Node
cargo add mycelium-db          # Rust; library crate is mycelium_core</code></pre>
<p class="small">0.2.0 ships on all three registries. From a checkout, use
<code>pip install -e .</code> and the research tree stays available.</p>

<h2>Python API</h2>
<pre><code>from mycelium import LaneSpec, MyceliumDB, MyceliumKV, SearchSpec

with MyceliumDB.open("demo.npz", dim=64, compact=True) as db:
    db.put_many(keys, vectors, payloads)
    hits = db.search(query, k=10, where={"bucket": 2})
    db.export_portable("demo.mycs")</code></pre>
<p><code>MyceliumKV</code> is the lower-level store; <code>MyceliumDB</code>
adds the one-writer lifecycle, WAL replay, and portable export. A
<code>LaneSpec</code> names the codec, transform, search policy, and public/private
scope without changing the on-disk bytes.</p>

<h2>Node API</h2>
<pre><code>const { MyceliumSnapshot } = require("mycelium-db");

const snap = await MyceliumSnapshot.load("demo.mycs");
const hits = snap.search(query, 5);
console.log(hits[0].id, hits[0].distance);</code></pre>
<p>The Node CLI exposes the same operations with stable JSON:</p>
<pre><code>mycelium-db inspect demo.mycs --json
mycelium-db search demo.mycs --vector "[0.1, 0.2, ...]" --k 5 --json</code></pre>

<h2>The file is the contract</h2>
<table>
<tr><th>surface</th><th>what it validates</th></tr>
<tr><td><code>MYCS3</code></td><td>magic, compressed manifest, codes, and a
SHA-256 checksum over the body.</td></tr>
<tr><td><code>MYCD3</code></td><td>append-only puts and tombstones with a CRC32
per journal.</td></tr>
<tr><td>codec manifest</td><td>codec id, dimension, bits, block count, fitted
center/scale, and code width.</td></tr>
<tr><td>portable shards</td><td>relative filenames, per-shard SHA-256, and a
checksummed top-level manifest.</td></tr>
</table>
<p>Readers reject an unknown codec, a code width that disagrees with the
manifest, a bad checksum, a truncated file, or a delta with a broken CRC. Those
are errors, not silent fallbacks.</p>

<h2>Prove a lane</h2>
<p>The research tree ships the sweep and submission harness:</p>
<pre><code>python -m experiments.lane_sweep
python -m experiments.lane_worker --lane e8.v1.d64.b8.q6.r5
python -m experiments.lane_submit --result labs/data/lane_worker_submission.json
python scripts/ops/audit.py solve --jobs 20</code></pre>
<p>Each lane is a data-only spec: codec, bits, transform, search policy, and
visibility. A private lane stays local until <code>mycelium export ...
--release-lane</code> publishes the codec recipe for one portable file. The
output is bytes per code, MSE, recall, and latency. The public leaderboard keeps
the Pareto frontier and the negative results.</p>
<p><a class="btn" href="/lanes">Open the lane leaderboard</a>
<a class="btn ghost" href="/audit">Run a community audit</a></p>

<h2>What can change without rewriting bytes</h2>
<ul>
  <li>Search policy: flat, D4, E8-PQ, IVF, or a reranked candidate budget.</li>
  <li>Payload filters and key ranges, evaluated before or after ranking.</li>
  <li>Shard fanout, as long as the per-shard snapshots and manifest stay valid.</li>
  <li>Runtime: Python and Node read the same portable file.</li>
</ul>

<h2>Read next</h2>
<ul>
  <li><a href="https://github.com/dhaupin/mycelium/blob/main/docs/DB.md">DB contract</a>
  and <a href="https://github.com/dhaupin/mycelium/blob/main/docs/CLI.md">CLI reference</a>.</li>
  <li><a href="https://github.com/dhaupin/mycelium/blob/main/docs/FORMAT.md">Byte formats</a>
  and <a href="https://github.com/dhaupin/mycelium/blob/main/docs/SHARDING.md">shard contract</a>.</li>
  <li><a href="https://github.com/dhaupin/mycelium/blob/main/docs/LANES.md">Lane program</a>
  and <a href="https://github.com/dhaupin/mycelium/blob/main/labs/TASKS.md">task queue</a>.</li>
</ul>
"""


def agent_body() -> str:
    return """
<h1>Machine-readable by default.</h1>
<p class="lead">Every local operation has a stable JSON form and an explicit
exit code. No prompts, no scraping, and no hidden network calls.</p>
<p class="small">Install with <code>pip install mycelium-db</code> or
<code>npm install mycelium-db</code>. Registry links are on the
<a href="/install">install page</a>.</p>
<div class="cta">
  <a class="btn primary" href="#loop">See the loop</a>
  <a class="btn ghost" href="https://github.com/dhaupin/mycelium/blob/main/AGENTS.md">Read AGENTS.md</a>
</div>

<h2 id="loop">Plan, execute, verify</h2>
<pre><code>mycelium init demo.npz --dim 64 --json
mycelium put-many demo.npz --file batch.jsonl --json
mycelium search demo.npz --vector "$QUERY" -k 5 --where '{"bucket": 2}' --json
mycelium verify demo.npz --json
mycelium export demo.npz demo.mycs
mycelium-db inspect demo.mycs --json
python scripts/ops/audit.py soak --level smoke --solve-jobs 5</code></pre>
<p>Writes are explicit. Reads are deterministic. A verification step exists
before a result is reported.</p>

<h2>Exit codes</h2>
<table>
<tr><th>code</th><th>meaning</th></tr>
<tr><td><code>0</code></td><td>success</td></tr>
<tr><td><code>2</code></td><td>usage or validation error</td></tr>
<tr><td><code>3</code></td><td>missing path or key</td></tr>
<tr><td><code>5</code></td><td>integrity or verification failure</td></tr>
</table>
<p>Errors are machine-readable and include a remediation hint where the
command can offer one. A missing key is not a crash.</p>

<h2>Stable identifiers</h2>
<ul>
  <li>String keys are preserved exactly; duplicate keys in one batch are rejected.</li>
  <li><code>LaneSpec</code> has a canonical hash used by reports and receipts.
  Private lanes end in <code>.private</code>; non-default search adds
  <code>.search-v1-...</code>.</li>
  <li><code>MYCS3</code> carries a SHA-256 checksum over the compressed body.</li>
  <li>Portable shard manifests carry per-shard SHA-256 and relative filenames.</li>
  <li>JSON output is stable enough to diff across runs.</li>
</ul>

<h2>No hidden side effects</h2>
<ul>
  <li>No interactive prompts in the installed CLI.</li>
  <li>No network access in the local DB path.</li>
  <li>One writer per path; a second writer fails closed.</li>
  <li>Close flushes pending WAL; reopen replays it.</li>
  <li>Exports are checksummed and verified before success is reported.</li>
</ul>
<p>The opt-in audit runner follows the same rule: no background upload, no
network in the local path, and a receipt for every run.</p>
<p><a class="btn ghost" href="/audit">Run a community audit</a></p>

<h2>Agent-friendly surfaces</h2>
<pre><code>mycelium --json stats demo.npz
mycelium --json search demo.npz --vector "[0.1, 0.2, ...]" -k 5
mycelium-db --json inspect demo.mycs
mycelium-db --json scan demo.mycs --prefix note- --limit 20</code></pre>
<p><a class="btn" href="https://github.com/dhaupin/mycelium/blob/main/AGENTS.md">Open the agent contract</a>
<a class="btn ghost" href="https://github.com/dhaupin/mycelium/blob/main/docs/CLI.md">CLI reference</a></p>
"""


def research_body() -> str:
    return """
<h1>The geometry behind the store.</h1>
<p class="lead">mycelium started as a question about 4D geometry. Some of those
experiments became a codec; some stayed negative results. Both are part of the
record.</p>

<div class="grid">
  <a class="card" href="/penrose.html"><div class="bar" style="background:#ffbf69"></div>
    <h3>Penrose tiling</h3><p>2D aperiodic, five-fold, golden ratio.</p></a>
  <a class="card" href="/duoprism.html"><div class="bar" style="background:#6ab7ff"></div>
    <h3>Duoprisms</h3><p>{5}x{12} intersections and rotated copies in 4D.</p></a>
  <a class="card" href="/600cell.html"><div class="bar" style="background:#c6a2ff"></div>
    <h3>600-cell</h3><p>120 vertices, the unit quaternions, closed under multiplication.</p></a>
  <a class="card" href="/24cell.html"><div class="bar" style="background:#7ef0b2"></div>
    <h3>24-cell</h3><p>The D4 lattice cell and the densest 4D packing.</p></a>
  <a class="card" href="/d4.html"><div class="bar" style="background:#6ab7ff"></div>
    <h3>D4 quantizer</h3><p>Exact nearest-point keys and 24-cell search.</p></a>
  <a class="card" href="/findings.html"><div class="bar" style="background:#ff7aa2"></div>
    <h3>Findings</h3><p>What worked, what did not, and what is still open.</p></a>
  <a class="card" href="/succession.html"><div class="bar" style="background:#ffbf69"></div>
    <h3>Succession</h3><p>One corpus across exact, D4, E8, shard, and portable generations.</p></a>
  <a class="card" href="/d4-store.html"><div class="bar" style="background:#7ef0b2"></div>
    <h3>Store proof</h3><p>Recall, candidates, snapshot size, and runtime parity.</p></a>
  <a class="card" href="/lanes.html"><div class="bar" style="background:#c6a2ff"></div>
    <h3>Lane frontier</h3><p>Measured E8/D4 codecs and the promotion rules.</p></a>
  <a class="card" href="/lab.html"><div class="bar" style="background:#ff7aa2"></div>
    <h3>Browser lab</h3><p>Opt-in local lane sweep in a Web Worker.</p></a>
</div>

<h2>What is verified</h2>
<ul>
  <li>The 2D Penrose pentagrid, the duoprism doubling theorem, and the
  600-cell/24-cell constructions are exact in the committed tests.</li>
  <li>D4 quantization matches brute force on the tested cells; the integer key
  is bijective on the sampled range.</li>
  <li>Python and Node round-trip the same <code>MYCS3</code> snapshots and
  <code>MYCD3</code> deltas.</li>
  <li>The lane frontier and real-corpus holdout are reproducible from committed
  reports.</li>
</ul>

<h2>What is still a first pass</h2>
<ul>
  <li>The 3D/4D cut-and-project code runs, but has not been validated against
  known icosahedral diffraction data.</li>
  <li>Generic duoprism intersections are not duoprisms; the 120-vertex case is
  not the 600-cell.</li>
  <li>Network shards, multi-writer replication, consensus, and cross-shard
  transactions are outside the current contract. Local one-way replication and
  an HTTP target exist.</li>
  <li>Synthetic 100% recall is not a real-corpus claim.</li>
</ul>

<h2>Why a store cares</h2>
<p>The useful thread is not that 4D is exotic. It is that a lattice gives a
decodable code with a bounded error and an integer key. D4 and E8 make that
concrete: a vector becomes a short code, the code decodes back to a vector, and
a reranker can use the decoded value. The geometry lab is where those choices
were tested.</p>
<p><a class="btn" href="/d4-store">Read the store proof</a>
<a class="btn ghost" href="/findings.html">Read the findings</a></p>
"""


def releases_body() -> str:
    return """
<h1>Releases.</h1>
<p class="lead"><code>0.2.0</code> is the first tagged, provenance-bearing
release. It is live on npm, PyPI, and crates.io, and the native PyPI wheel is
live for Linux, macOS, and Windows.</p>

<div class="grid">
  <a class="card" href="https://www.npmjs.com/package/mycelium-db/v/0.2.0">
    <div class="bar" style="background:#ffbf69"></div>
    <h3>npm</h3>
    <p><code>mycelium-db@0.2.0</code><br>SLSA provenance attestation.</p>
  </a>
  <a class="card" href="https://pypi.org/project/mycelium-db/0.2.0/">
    <div class="bar" style="background:#6ab7ff"></div>
    <h3>PyPI</h3>
    <p><code>mycelium-db==0.2.0</code><br>Wheel and sdist with integrity
    bundles.</p>
  </a>
  <a class="card" href="https://pypi.org/project/mycelium-db-native/0.2.0/">
    <div class="bar" style="background:#7ef0b2"></div>
    <h3>Native PyPI</h3>
    <p><code>mycelium-db-native==0.2.0</code><br>Linux, macOS, and Windows
    wheels.</p>
  </a>
  <a class="card" href="https://crates.io/crates/mycelium-db/0.2.0">
    <div class="bar" style="background:#c6a2ff"></div>
    <h3>crates.io</h3>
    <p><code>mycelium-db 0.2.0</code><br>Published through trusted
    publishing.</p>
  </a>
</div>

<h2>0.2.0 &middot; 2026-12-12</h2>
<p>First tagged release. The tag is <code>v0.2.0</code>; it is immutable.</p>
<ul>
  <li>Remote replication over HTTP and a resumable key cursor.</li>
  <li>Change-feed rotation, durable consumer checkpoints, and pruning.</li>
  <li><code>MYCS4</code> codec descriptors and range-readable sections.</li>
  <li>SQL planner, <code>EXPLAIN</code>, and writable PostgreSQL-wire stage 1.</li>
  <li>Branches, three-way merge, transactions, backups, and vector shards.</li>
  <li>Fail-closed hardening for <code>MYCS3</code>, <code>MYCS4</code>, and
  <code>MYCD3</code>.</li>
</ul>
<p>Full notes:
<a href="https://github.com/dhaupin/mycelium/blob/main/CHANGELOG.md">CHANGELOG.md</a>
&middot; release evidence:
<a href="https://github.com/dhaupin/mycelium/blob/main/labs/reports/T119_RELEASE.md">T119_RELEASE.md</a>.</p>

<h2>0.1.0 &middot; bootstrap</h2>
<p>The untagged first upload. It proved the package names and the install
paths, but it has no release tag and the npm upload has no provenance. Use
0.2.0.</p>

<h2>Verify a release</h2>
<pre><code>pip install mycelium-db==0.2.0
npm install mycelium-db@0.2.0
cargo add mycelium-db@0.2.0
python scripts/check_published.py</code></pre>
<p>The check compares all four public projects with the local version. The
release lane is <code>.github/workflows/release.yml</code>; every publish job
uses OIDC or trusted publishing, with no long-lived registry token.</p>
"""
