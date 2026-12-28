import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'

const DEFAULT_RELAY = 'https://mycelium-sync.creadev.org'
const CLIENT = '/js/colony-client.mjs'

function randomDeviceName() {
  try {
    const bytes = new Uint8Array(3)
    window.crypto.getRandomValues(bytes)
    return 'web-' + Array.from(bytes, (value) => value.toString(16).padStart(2, '0')).join('')
  } catch {
    return 'web-forager'
  }
}

function shortHash(value) {
  const text = String(value || '')
  return text.length > 16 ? `${text.slice(0, 12)}...` : text
}

export default function Colony() {
  const meta = routeMeta('/colony')
  usePageMeta({ siteUrl: site.url, path: '/colony', title: meta.title, description: meta.description })
  const clientRef = useRef(null)
  const [relay, setRelay] = useState(DEFAULT_RELAY)
  const [token, setToken] = useState('')
  const [passphrase, setPassphrase] = useState('')
  const [deviceName, setDeviceName] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [status, setStatus] = useState('Not connected. This page has not contacted the relay.')
  const [view, setView] = useState(null)

  useEffect(() => {
    setDeviceName((current) => current || randomDeviceName())
    return () => { clientRef.current = null }
  }, [])

  const resetClient = () => {
    clientRef.current = null
    setView(null)
    setStatus('Credentials or relay changed. Nothing is cached; read or join again.')
    setError('')
  }

  const forget = () => {
    clientRef.current = null
    setToken('')
    setPassphrase('')
    setView(null)
    setError('')
    setStatus('Credentials cleared from this tab.')
  }

  const connect = async (mode) => {
    if (!token.trim()) {
      setError('Enter the colony pairing token (GS1-...) first.')
      return
    }
    if (!passphrase) {
      setError('Enter the colony passphrase first.')
      return
    }
    if (mode === 'join' && !deviceName.trim()) {
      setError('Enter a device name to join.')
      return
    }
    setError('')
    setBusy(mode)
    setStatus(mode === 'join' ? 'Joining the colony...' : 'Reading the colony...')
    try {
      const client = await import(/* @vite-ignore */ new URL(CLIENT, window.location.origin).href)
      if (!clientRef.current) {
        clientRef.current = client.createColonyClient({
          relay,
          token: token.trim(),
          passphrase,
          deviceName: deviceName.trim(),
        })
      }
      const result = mode === 'join'
        ? await clientRef.current.joinColony()
        : await clientRef.current.readColony()
      setView({ mode, ...result })
      setStatus(
        mode === 'join'
          ? `Joined as ${clientRef.current.deviceName}. One encrypted snapshot was pushed.`
          : 'Colony read. Nothing was written to the relay.',
      )
    } catch (failure) {
      setView(null)
      setError(failure?.message || String(failure))
      setStatus('The request did not complete.')
    } finally {
      setBusy('')
    }
  }

  const roster = view?.devices?.devices || []
  const counts = view?.counts || null

  return (
    <>
      <section className="hero">
        <div className="wrap">
          <p className="eyebrow">Colony view</p>
          <h1>See who is foraging. It is a view, not an authority.</h1>
          <p className="lede">
            A colony is an encrypted Gistory chain carried by the relay. Paste a pairing token and
            passphrase to read the decrypted device roster in this tab, or join this browser as a
            device. Nothing is stored and nothing is sent until you press a button.
          </p>
          <div className="cta-row">
            <Link className="btn btn--primary" to="/pools">Local haul progress</Link>
            <a className="btn" href={`${site.docs.url}/forage`}>Forage contract</a>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">What is local, what is sent</h2>
          <div className="grid">
            <article className="card">
              <h3>Local with no token</h3>
              <p>
                This page loads and explains itself with no token, and it makes no relay request on
                its own. The roster needs a token because the chain is encrypted; the local haul view
                on the <Link to="/pools">pools page</Link> needs nothing.
              </p>
            </article>
            <article className="card">
              <h3>Encrypted in your tab</h3>
              <p>
                The passphrase stays in this tab. It derives the chain key with PBKDF2-SHA256, and
                snapshots are decrypted with AES-256-GCM. The relay stores ciphertext and never sees
                the passphrase or the plaintext.
              </p>
            </article>
            <article className="card">
              <h3>A view, not an authority</h3>
              <p>
                The roster is built from decrypted chain snapshots. Write access is chain-wide: any
                device with the token can write, and a device leaves by losing the credentials. There
                is no per-device membership to grant or revoke.
              </p>
            </article>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Connect to a colony</h2>
          <p className="sub">
            The token looks like <code>GS1-&lt;chainId&gt;.&lt;writeSecret&gt;</code>. Create one with
            the CLI (<code>mycelium forage join</code> docs) or reuse an existing colony token. The
            passphrase is separate and never travels in the token.
          </p>
          <div className="card colony-form-card">
            <div className="field">
              <label className="field__label" htmlFor="colony-relay">Relay URL</label>
              <input
                id="colony-relay"
                className="field__control"
                type="url"
                value={relay}
                spellCheck={false}
                autoComplete="off"
                onChange={(event) => { setRelay(event.target.value); resetClient() }}
              />
              <p className="field__help">Default: the public mycelium-sync relay. HTTPS is required (http only on localhost).</p>
            </div>
            <div className="field">
              <label className="field__label" htmlFor="colony-token">Pairing token</label>
              <input
                id="colony-token"
                className="field__control"
                type="password"
                value={token}
                placeholder="GS1-..."
                spellCheck={false}
                autoComplete="off"
                onChange={(event) => { setToken(event.target.value); resetClient() }}
              />
              <p className="field__help">Kept in memory for this page only. It is sent to the relay as the chain write secret.</p>
            </div>
            <div className="field">
              <label className="field__label" htmlFor="colony-passphrase">Passphrase</label>
              <input
                id="colony-passphrase"
                className="field__control"
                type="password"
                value={passphrase}
                spellCheck={false}
                autoComplete="off"
                onChange={(event) => { setPassphrase(event.target.value); resetClient() }}
              />
              <p className="field__help">Stays in this tab and decrypts snapshots locally. It is never sent to the relay.</p>
            </div>
            <div className="field">
              <label className="field__label" htmlFor="colony-device">Device name</label>
              <input
                id="colony-device"
                className="field__control"
                type="text"
                value={deviceName}
                spellCheck={false}
                autoComplete="off"
                onChange={(event) => { setDeviceName(event.target.value); resetClient() }}
              />
              <p className="field__help">Used only when you join. The device id is the first 16 hex characters of its SHA-256, the same as the CLI.</p>
            </div>
            <div className="community-actions">
              <button className="btn btn--primary" type="button" onClick={() => connect('read')} disabled={Boolean(busy)}>
                {busy === 'read' ? 'Reading...' : 'Read colony'}
              </button>
              <button className="btn" type="button" onClick={() => connect('join')} disabled={Boolean(busy)}>
                {busy === 'join' ? 'Joining...' : 'Join as this device'}
              </button>
              <button className="btn btn--ghost" type="button" onClick={forget} disabled={Boolean(busy)}>
                Forget credentials
              </button>
            </div>
            <p className="field__help">
              Read sends <code>status</code> and <code>pull</code> with a random viewer id and writes
              nothing. Join runs <code>handshake</code>, pulls the chain, adds this device&apos;s
              record, and pushes one encrypted snapshot. Both send the token to the relay.
            </p>
            <p className="sub" role="status">{status}</p>
            {error && <p className="field__error" role="alert">{error}</p>}
          </div>
        </div>
      </section>

      {view && (
        <section className="section">
          <div className="wrap">
            <h2 className="section-title">Device roster</h2>
            <p className="sub">
              Chain <code>{view.chain}</code> · head <code>{view.head}</code> · pulled{' '}
              <code>{view.pulled}</code> snapshot{view.pulled === 1 ? '' : 's'}
              {view.mode === 'join' ? <> · pushed seq <code>{view.seq}</code> as <code>{view.device}</code></> : <> · read-only</>}
            </p>
            {counts && (
              <p className="sub">
                Devices <code>{counts.devices}</code> · claims <code>{counts.claims}</code> ·
                receipts <code>{counts.receipts}</code> · forays <code>{counts.forays}</code> ·
                delegations <code>{counts.delegations}</code> · summaries <code>{counts.summaries}</code>
                {' '}· relay roster <code>{view.relayDevices?.length ?? 0}</code>
              </p>
            )}
            {view.mode === 'read' && view.relayDevices?.length === 0 && roster.length > 0 && (
              <p className="sub">
                The relay returned no member roster for this token. The rows below come from the
                decrypted snapshots, which still pulled with this passphrase.
              </p>
            )}
            {roster.length > 0 ? (
              <div className="table-wrap">
                <table className="attacks" data-testid="colony-roster">
                  <thead>
                    <tr>
                      <th>device</th>
                      <th>last seen</th>
                      <th>current shard</th>
                      <th>claims</th>
                      <th>receipts</th>
                    </tr>
                  </thead>
                  <tbody>
                    {roster.map((device) => (
                      <tr key={device.id}>
                        <td>
                          <strong>{device.name}</strong>
                          {device.this && <span className="colony-tag">this device</span>}
                          <br />
                          <code>{device.id}</code>
                        </td>
                        <td>{device.lastSeen || '—'}</td>
                        <td>
                          {device.currentShard
                            ? <code title={device.currentShard}>{shortHash(device.currentShard)}</code>
                            : '—'}
                        </td>
                        <td>{device.claims}</td>
                        <td>{device.receipts}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="card">
                <h3>No device records yet</h3>
                <p>The chain has no registered devices in its decrypted state. Join from this page or the CLI to add one.</p>
              </div>
            )}
            <p className="sub">
              This roster is a view of decrypted chain snapshots, not an authority. It shows the same
              fields as <code>mycelium forage devices</code>: name, last seen, current shard, claim
              count, and receipt count. Current shard is the recorded shard or the newest unexpired
              claim. Write access is chain-wide and the roster is advisory.
            </p>
          </div>
        </section>
      )}

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Same chain as the CLI</h2>
          <pre className="code">{`mycelium forage join --relay ${DEFAULT_RELAY}
mycelium forage devices
mycelium forage status`}</pre>
          <p className="sub">
            The browser client speaks the same protocol as <code>gistory-sync</code>: PBKDF2-SHA256
            with 100,000 iterations over the passphrase and chain id, AES-256-GCM, and raw DEFLATE
            with a raw fallback. It reads and writes the same colony snapshots, so a device joined
            here appears in <code>forage devices</code>, and a device joined there appears here.
          </p>
          <p className="sub">
            Need to check receipts or recompute metrics? Run <code>mycelium forage verify ./haul</code>
            . The browser shows counts; the CLI verifies.
          </p>
        </div>
      </section>
    </>
  )
}
