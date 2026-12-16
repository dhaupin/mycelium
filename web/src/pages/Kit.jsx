/**
 * pages/Kit.jsx - the style guide.
 *
 * Every primitive the shell ships that renders without a real asset, on one
 * page, so a change to the theme can be seen instead of inferred. Video, Audio
 * and Embed need a source of their own; the frames here are the substrate they
 * ride, which is why this page shows the frame rather than faking a file.
 *
 * It is the page that keeps the CSS honest: if a class is not good enough to
 * put here, it is not good enough to ship.
 *
 * Site-owned: `update` never overwrites this file.
 */
import { useState } from 'react'
import usePageMeta from '../hooks/usePageMeta.js'
import site, { routeMeta } from '../site.js'
import { Spinner, Skeleton, Progress, Empty } from '../components/Feedback.jsx'
import { Dialog, Toast, Popover } from '../components/Overlay.jsx'
import { AspectBox, Figure } from '../components/Media.jsx'
import { Tooltip } from '../components/Tooltip.jsx'
import { Icon, ICON_NAMES } from '../components/Icon.jsx'

const SWATCHES = [
  ['paper', '--paper'],
  ['surface', '--surface'],
  ['raised', '--raised'],
  ['ink', '--ink'],
  ['ink-soft', '--ink-soft'],
  ['accent', '--accent'],
  ['moss', '--moss'],
  ['err', '--err'],
  ['line', '--line'],
]

export default function Kit() {
  const meta = routeMeta('/kit')
  usePageMeta({ siteUrl: site.url, path: '/kit', title: meta.title, description: meta.description })
  const [dialog, setDialog] = useState(false)
  const [toast, setToast] = useState(false)
  const [progress, setProgress] = useState(40)

  return (
    <div className="kit">
      <section className="section">
        <div className="wrap">
          <p className="eyebrow">the style guide</p>
          <h1>The primitives, on one page.</h1>
          <p className="lede">
            The theme is a contract, not a mood board. This page renders each class the pack
            ships so a change is something you can look at. The gates read the same surfaces:
            if it is here, it is checked.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Color</h2>
          <p className="sub">Semantic names, four schemes, two halves. Nothing names a hue.</p>
          <ul className="kit-swatches">
            {SWATCHES.map(([name, token]) => (
              <li key={name} className="kit-swatch">
                <span className="kit-swatch__chip" style={{ background: `var(${token})` }} />
                <span className="kit-swatch__name">{name}</span>
                <code className="kit-swatch__token">{token}</code>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section className="section" id="type">
        <div className="wrap">
          <h2 className="section-title">Type</h2>
          <p className="sub">The h1 at the top of the page is the page's own. A body starts at h2 and steps down.</p>
          <h3>Heading three</h3>
          <h4>Heading four</h4>
          <h5>Heading five</h5>
          <h6>Heading six</h6>
          <p className="lede">A lede carries the argument of the page in one breath.</p>
          <p>
            Body copy sits on the pack's leading. <strong>Strong</strong>, <em>emphasis</em>,{' '}
            <code>inline code</code>, <kbd>K</kbd>, <mark>marked</mark>,{' '}
            <abbr title="Web Content Accessibility Guidelines">WCAG</abbr>, and a{' '}
            <a href="#type">link</a>.
          </p>
          <blockquote>One idea, one sentence, and the reader keeps their place.</blockquote>
          <hr />
          <dl>
            <dt>Token</dt>
            <dd>A named value the theme owns. A layout never writes the value.</dd>
            <dt>Gate</dt>
            <dd>A refusal that names its cause, run before a build ships.</dd>
          </dl>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Actions and chips</h2>
          <div className="kit-row">
            <button type="button" className="btn btn-primary">Primary</button>
            <button type="button" className="btn btn-ghost">Ghost</button>
            <button type="button" className="btn" disabled>Disabled</button>
            <span className="chip">chip</span>
            <span className="chip">another chip</span>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Forms</h2>
          <p className="sub">Every control opts into a class the stylesheet declares.</p>
          <form className="form-grid" onSubmit={(event) => event.preventDefault()}>
            <div className="field">
              <label className="field__label" htmlFor="kit-name">Name</label>
              <input className="field__control" id="kit-name" name="name" placeholder="Ada" />
            </div>
            <div className="field">
              <label className="field__label" htmlFor="kit-email">Email</label>
              <input className="field__control" id="kit-email" name="email" type="email" placeholder="ada@example.com" />
            </div>
            <div className="field">
              <label className="field__label" htmlFor="kit-role">Role</label>
              <select className="field__control" id="kit-role" name="role" defaultValue="builder">
                <option value="builder">Builder</option>
                <option value="reviewer">Reviewer</option>
              </select>
            </div>
            <div className="field">
              <label className="field__label" htmlFor="kit-notes">Notes</label>
              <textarea className="field__control" id="kit-notes" name="notes" rows={3} placeholder="What should change?" />
            </div>
            <fieldset className="field">
              <legend className="field__label">Notify me</legend>
              <label className="field__check"><input className="field__check-input" type="checkbox" defaultChecked /> Build failures</label>
              <label className="field__check"><input className="field__check-input" type="checkbox" /> Weekly digest</label>
            </fieldset>
            <div className="field">
              <button type="submit" className="btn btn-primary">Submit</button>
            </div>
          </form>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Feedback</h2>
          <p className="sub">Each of these announces itself; none needs the page to remember.</p>
          <div className="kit-row">
            <Spinner label="Loading the style guide" />
            <Progress value={progress} label="Progress" />
            <button type="button" className="btn btn-ghost" onClick={() => setProgress((p) => (p >= 100 ? 0 : p + 20))}>
              Advance
            </button>
          </div>
          <Skeleton lines={3} label="Loading rows" />
          <Empty title="Nothing here yet">An empty state is a sentence, not a shrug.</Empty>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Overlays</h2>
          <p className="sub">A dialog traps Tab and returns focus. A toast is announced. A popover closes on Escape.</p>
          <div className="kit-row">
            <button type="button" className="btn btn-ghost" onClick={() => setDialog(true)}>Open dialog</button>
            <button type="button" className="btn btn-ghost" onClick={() => setToast(true)}>Raise toast</button>
            <Popover
              label="Popover example"
              trigger={<button type="button" className="btn btn-ghost">Open popover</button>}
            >
              <p>Popover content sits in the themed pane.</p>
            </Popover>
          </div>
          <Dialog open={dialog} onClose={() => setDialog(false)} title="A labelled dialog">
            <p>The first Tab stays inside, Escape closes, and focus returns to the trigger.</p>
          </Dialog>
          <Toast open={toast} onDismiss={() => setToast(false)}>Saved. The toast is announced, not just drawn.</Toast>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Media</h2>
          <p className="sub">A frame holds its shape before the bytes arrive.</p>
          <Figure caption="A 16:9 frame. Swap the placeholder for Video, Embed, or an image; Audio sits inline and needs a source of its own.">
            <AspectBox ratio="16x9">
              <div className="kit-placeholder">16:9</div>
            </AspectBox>
          </Figure>
          <Figure caption="A square frame keeps a grid even when the art is not.">
            <AspectBox ratio="1x1">
              <div className="kit-placeholder">1:1</div>
            </AspectBox>
          </Figure>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <h2 className="section-title">Tooltips and icons</h2>
          <p className="sub">A tooltip describes; it never becomes the trigger's name.</p>
          <div className="kit-row">
            <Tooltip label="The tooltip opens on hover and on keyboard focus, and Escape dismisses it.">
              <button type="button" className="btn btn-ghost">Hover or focus me</button>
            </Tooltip>
            {ICON_NAMES.map((name) => (
              <Tooltip key={name} label={name}>
                <span className="kit-icon"><Icon name={name} size="md" /></span>
              </Tooltip>
            ))}
          </div>
        </div>
      </section>
    </div>
  )
}
