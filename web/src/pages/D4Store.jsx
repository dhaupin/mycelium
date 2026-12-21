import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import tables from '../data/d4_tables.json'

function DataTable({ table }) {
  return (
    <div className="table-wrap">
      <table className="attacks">
        <thead>
          <tr>{table.header.map((cell) => <th key={cell}>{cell}</th>)}</tr>
        </thead>
        <tbody>
          {table.rows.map((row, i) => (
            <tr key={i}>{row.map((cell, j) => <td key={j} className={j === 0 ? 'mod' : undefined}>{cell}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function D4Store() {
  const meta = routeMeta('/d4-store')
  usePageMeta({ siteUrl: site.url, path: '/d4-store', title: meta.title, description: meta.description })
  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">The store proof</p>
          <h1>The codes have to survive real data.</h1>
          <p className="lede">
            These are historical receipts: recall against exact brute force, candidate fractions,
            snapshot size, and Python/Node parity. They were recorded with the named corpora and
            code versions; they are not current defaults or universal claims. Two indexes are built on D4 cells: a direct 4D
            index with exact reranking, and a product-quantized index for higher dimensions.
            Synthetic clustered data comes first, then real text embeddings. The early D4, E8, KV,
            and compact-snapshot sections use pure Python/numpy timings on one core; the Vant and
            Node cards are historical local runs.
          </p>
          <div className="chips">
            <span className="chip">recall@10</span>
            <span className="chip">candidate fraction</span>
            <span className="chip">snapshot bytes</span>
            <span className="chip">Python / Node parity</span>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">4D index (20,000 vectors)</h2>
          <DataTable table={tables[0]} />
          <p className="sub">
            Brute force is 1.39 ms/query. At radius 2.5 the index keeps 99.7% recall@10 while
            touching 8.8% of the data, and is about 3.5x faster.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Scaling (4D, radius 2.5)</h2>
          <DataTable table={tables[1]} />
          <p className="sub">
            The candidate fraction stays near 10% as N grows, so the speedup holds (2.9-3.8x): the
            index examines a fixed share of the data instead of all of it.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">64D product quantization (10,000 vectors, 16 blocks)</h2>
          <p className="sub">
            Reconstruction MSE 9.67; mean code length 151 bits versus 2048 bits for float32, a
            13.5x compression. Brute force is 1.12 ms/query.
          </p>
          <DataTable table={tables[2]} />
          <p className="sub">
            ADC over decoded blocks plus exact rerank keeps 96.0% recall@10 at 300 candidates.
            Naive block voting is a negative result: it shortlists most of the data and still
            loses recall. The win here is memory, not wall-clock.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">IVF coarse quantizer (64D)</h2>
          <p className="sub">
            A k-means coarse quantizer assigns vectors to 128 cells. Search scans only the nearest
            cells with residual D4-PQ, then reranks. 10,000 vectors; brute force is 1.11 ms/query.
          </p>
          <DataTable table={tables[3]} />
          <p className="sub">
            At nprobe=8 the index keeps 99.9% recall@10 while scanning 5.9% of the data, about
            4.6x faster than brute force. This is the sublinear step flat ADC was missing.
          </p>
          <h3>IVF scaling</h3>
          <DataTable table={tables[4]} />
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Real embeddings (20 Newsgroups LSA)</h2>
          <p className="sub">
            11,314 documents, 64D LSA embeddings (explained variance 8.6%); 8,000 train, 300
            held-out queries, seed 7. This is real text, not synthetic clusters.
          </p>
          <h3>4D index on a PCA-4 projection</h3>
          <p className="sub">PCA-4 explains 14.6% of the variance. Brute force is 0.54 ms/query.</p>
          <DataTable table={tables[5]} />
          <h3>64D D4-PQ with affine per-block normalization</h3>
          <p className="sub">
            Mean code 131 bits versus 2048 bits for float32 (15.6x); reconstruction MSE 0.098.
            Brute force is 0.92 ms/query.
          </p>
          <DataTable table={tables[6]} />
          <h3>Fixed-width packed codes</h3>
          <DataTable table={tables[7]} />
          <p className="sub">
            The affine fit is not optional. Raw D4-PQ on these embeddings produced a mean code of
            0.1 bits and 5% recall, because all coordinates fell inside one lattice cell and the
            code was nearly constant. Per-block center/scale fixes it. Packed codes are larger than
            the variable-length keys but much more accurate at 6 bits and allow O(1) random access.
          </p>
          <h3>IVF coarse quantizer</h3>
          <p className="sub">nlist=64, brute force 0.92 ms/query.</p>
          <DataTable table={tables[8]} />
          <p className="sub">
            nprobe=16 matches flat ADC recall (96.9% versus 97.1%) while scanning 28% of the data,
            about 2.1x faster than flat ADC. nprobe=4 is about 4.6x faster than flat ADC at 90.6%
            recall.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">E8 vs D4 for 8D product quantization</h2>
          <p className="sub">
            E8 is the densest lattice in 8D. At equal point density its normalized second moment is
            0.0716 versus 0.0765 for D4, a 6.4% lower reconstruction error. Matched density uses
            an E8 cell scale of 2^(1/8) = 1.0905.
          </p>
          <h3>Synthetic 64D</h3>
          <DataTable table={tables[9]} />
          <h3>Real LSA 64D</h3>
          <DataTable table={tables[10]} />
          <p className="sub">
            E8 cuts reconstruction error by about a third at the same cell scale and lifts
            synthetic recall at 300 candidates from 96.8% to 99.1%. On real LSA the 300-candidate
            rerank already saturates near 97%, so the gain there is small. Code size is not
            directly comparable: D4's variable-length key uses Cantor pairing (151 bits) while the
            E8 code stores doubled coordinates (93 bits); D4's raw coordinate sum is 54 bits.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Packed E8 at matched bytes</h2>
          <p className="sub">
            A fixed-width E8 code has to be compared with packed D4 at the same bytes. Naively
            packing doubled coordinates spends one bit per coordinate on a parity that all eight
            coordinates share, and loses. Storing the D8 floor plus one parity bit per 8D block
            costs 49 bytes per 64D vector (D4: 48) and wins.
          </p>
          <h3>Synthetic 64D</h3>
          <DataTable table={tables[11]} />
          <h3>Real LSA 64D (packed E8 run: 11,114 vectors after 200 query rows)</h3>
          <DataTable table={tables[12]} />
          <p className="sub">
            At 6 bits E8 lowers MSE 30% on synthetic data and 21% on real LSA for one extra byte;
            at 8 bits it uses 65 versus 64 bytes, with 31% lower synthetic MSE and 27% lower
            real-LSA MSE. Recall is unchanged because the 300-candidate rerank already saturates.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Persistent KV store</h2>
          <p className="sub">
            MyceliumKV supports put, get, delete, nearest, and bulk put_many. The KV snapshot is
            one compressed .npz with float32 vectors plus a JSON manifest; portable exports are a
            separate MYCS3 file. 10,000 vectors, 64D, 200 queries.
          </p>
          <pre className="code">{`store = MyceliumKV(64, index="e8ivf", nlist=128, nprobe=8)
store.put("doc-1", vector, {"title": "..."})
vector, payload = store.get("doc-1")
hits = store.nearest(query, k=10)
store.save("data/mycelium.npz")`}</pre>
          <DataTable table={tables[13]} />
          <p className="sub">
            IVF and E8-IVF are the latency choice: 0.27-0.28 ms per query at 99.7% recall. E8-PQ is
            the accuracy choice on a flat index: 99.1% versus 96.8% for D4-PQ. Snapshots carry the index state:
            the first query after load is 4-6 ms instead of 1.3-1.8 s, for a 10-20% size increase.
            A snapshot saved before the index is built still rebuilds lazily. Set compact=True to
            store compact codes instead of float32 vectors.
          </p>
          <p className="sub">
            Writes append to a binary WAL before mutating memory: 114 us per 32D put without fsync,
            1.46 ms with fsync. 5,000 puts make a 0.769 MB log and replay in 48 ms; a 5k batch is
            one frame and one fsync (65 ms). The 0.61 MB snapshot truncates the log.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Code-only compact snapshots</h2>
          <p className="sub">
            compact=True stores a 6-bit E8 base plus a 5-bit packed residual per coordinate instead
            of float32 vectors. The code is 93 bytes per 64D vector; get and rerank use the decoded
            vector. 10,000 vectors, 64D, 200 queries.
          </p>
          <DataTable table={tables[14]} />
          <p className="sub">
            Compact flat is the sweet spot: 0.953 MB, 99.0% recall versus 100% for exact flat, and
            a 6.2 ms first query. Exact E8-PQ is 2.76 MB at 99.1% and warm (4.1 ms); compact
            E8-PQ is 0.953 MB at 98.0% but cold (1.3 s) in that early receipt, when compact
            snapshots skipped index state. Current compact snapshots persist a built index by
            default unless <code>persist_index=False</code>. A 4-bit residual reaches 98.8% at
            0.863 MB, only 0.2 points below 5-bit.
          </p>
          <p className="sub">
            After the first compact save, new vectors encode once against the fitted base and
            append put_code records to the WAL; flush encodes only missing codes. A 1,000-vector
            batch on a 9,000-vector store took 0.51 s plus a 35 ms flush, 9.2x faster than a full
            4.95 s save. The code WAL was 0.165 MB, the snapshot 0.953 MB, and crash replay
            restored 10,000 codes in 0.54 s at 99.4% recall.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Vant sidecar and portable snapshots</h2>
          <p className="sub">
            Vant's VectorStorage connector boundary ran a real workload: 120 Markdown files became
            918 chunks at 384D. Batch index 287 ms, compact snapshot 0.746 MB, exact-chunk
            self-hit True, average search 26.6 ms. In the same historical local test run, a
            per-document addBulk path took 19.9 s for the same corpus; this is not a general Vant
            benchmark.
          </p>
          <DataTable table={tables[15]} />
          <p className="sub">
            The connector is async; Vant's sync surfaces refuse it instead of silently reading
            local memory. The hash embedder is lexical, so relevance is modest. In that historical
            run the index exported to a 0.747 MB MYCS2 file; Node loaded it in 21.5 ms and
            searched in 0.8 ms without the sidecar. Exact-chunk self-hit: True. The export is one
            Python step; reads are Python-free. The current exporter writes checksummed MYCS3.
          </p>
          <div className="grid">
            <article className="card"><h3>Writable snapshot</h3><p>Node encoded the E8 base/residual and rewrote the snapshot itself: 918 to 919 vectors, 58 ms add including embedding, 30.5 ms save. Reload took 14 ms; live and reloaded self-hits are True.</p></article>
            <article className="card"><h3>Batch write</h3><p>100 vectors in one save: 75 ms batch, 32.4 ms save (0.75 ms/vector). Reload took 16.6 ms; 100/100 exact self-hits; 0.803 MB file.</p></article>
            <article className="card"><h3>Delete and batch delete</h3><p>918 to 917 vectors: 55 ms delete including save, 29.9 ms save, 20.8 ms reload. 100 IDs in one save: 30 ms batch, 27.5 ms save (0.3 ms/ID), 918 to 818 vectors; deleted IDs still present: 0.</p></article>
            <article className="card"><h3>Durable save</h3><p>MYCS3 adds SHA-256. Save with fsync: 38.6 ms; without: 31.9 ms (6.7 ms overhead). Reload 12.4 ms. Truncated rejected: True; bit-flip rejected: True.</p></article>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Codec lanes and deltas</h2>
          <div className="grid">
            <article className="card"><h3>Vertical slice</h3><p>500 puts, 25 adds and 10 deletes replayed from 3196 bytes of WAL: 515 vectors. Batch put 16.95 ms, get 0.002 ms, search 0.338 ms, replay 28.8 ms, export 0.051 MB. Node load 10 ms, search 3 ms, top doc-500.</p></article>
            <article className="card"><h3>Codec lanes</h3><p>E8 residual: 93 bytes/code, 0.026 MB, Node top lane-000. D4: 48 bytes/code, 0.015 MB, Node top lane-000. Both checksummed; unknown codec rejected: True.</p></article>
            <article className="card"><h3>Lane frontier</h3><p>56/56 candidates passed conformance; 15 are Pareto non-dominated. Frontier runs 16 B to 133 B per code. Real holdout: 22 lanes on 300 held-out queries from 20newsgroups-lsa.</p></article>
            <article className="card"><h3>Delta journal</h3><p>100 appends in 30.3 ms to a 0.16 MB journal; reload applies them to 1018 vectors with 100/100 self-hits. Full save compacts in 40.1 ms to 0.802 MB. MYCD3 CRC32: corrupt True, truncated True.</p></article>
            <article className="card"><h3>Tombstones and replay</h3><p>20 tombstones in 5.3 ms; reload 938 vectors, deleted absent True, survivor self-hits 20. 200 records (100 tombstones): batch 26.3 ms vs 145.6 ms sequential, 5.5x, same keys True.</p></article>
            <article className="card"><h3>Python / Node parity</h3><p>Python and Node match on 938 keys from a 60-record delta with 40 puts and 20 tombstones; Python load 409.9 ms, full save 133.5 ms. For Python-written deltas, 20 puts plus 20 tombstones make 40 records (0.033 MB), and Node reports 918 matching keys.</p></article>
          </div>
        </div>
      </section>

      <section className="band band-cta">
        <div className="wrap">
          <h2>Read the receipts</h2>
          <p className="sub">
            The lane frontier is on the leaderboard. The scale baseline and the succession proof
            are separate pages, with their raw reports committed.
          </p>
          <div className="cta-row">
            <Link className="btn btn-primary" to="/lanes">Open the lane leaderboard</Link>
            <Link className="btn btn-ghost" to="/succession">Read the succession proof</Link>
          </div>
        </div>
      </section>
    </>
  )
}
