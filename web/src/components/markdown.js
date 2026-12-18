/**
 * components/markdown.js - the shared-content renderer (pure, no React).
 *
 * A page that appears on both halves lives once, as `web/src/shared/<name>.md`:
 * the landing renders it through Markdown.jsx and `coreforge sync` projects the same file into
 * the docs lane. The subset is deliberately small (headings, paragraphs, lists,
 * fenced code, quotes, inline code/bold/italic/links) because the docs lane has
 * no React: anything richer than this could not survive the projection.
 */

const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }
const esc = (s) => s.replace(/[&<>"]/g, (c) => ESC[c])

/** Split the leading `---` fence from the body; the projection reads it too. */
export function parseFrontmatter(text) {
  if (!text.startsWith('---\n')) return { data: {}, body: text }
  const end = text.indexOf('\n---\n', 4)
  if (end === -1) return { data: {}, body: text }
  const data = {}
  for (const line of text.slice(4, end).split('\n')) {
    const m = line.match(/^([a-z_]+):\s*(.*)$/)
    if (m) data[m[1]] = m[2].replace(/^['"]|['"]$/g, '')
  }
  return { data, body: text.slice(end + 5).replace(/^\n+/, '') }
}

const inline = (s) => esc(s)
  .replace(/`([^`]+)`/g, '<code>$1</code>')
  .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  .replace(/(^|[^*])\*([^*]+)\*/g, '$1<em>$2</em>')
  .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, '<a href="$2">$1</a>')

export function renderMarkdown(source) {
  const lines = parseFrontmatter(source).body.split('\n')
  const out = []
  const para = []
  let list = null
  const flushPara = () => {
    if (para.length) out.push(`<p>${inline(para.join(' '))}</p>`)
    para.length = 0
  }
  const closeList = () => {
    if (list) out.push(`</${list}>`)
    list = null
  }
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    if (line.startsWith('```')) {
      flushPara()
      closeList()
      const lang = line.slice(3).trim()
      const buf = []
      for (i++; i < lines.length && !lines[i].startsWith('```'); i++) buf.push(lines[i])
      out.push(`<pre><code${lang ? ` class="language-${esc(lang)}"` : ''}>${esc(buf.join('\n'))}</code></pre>`)
      continue
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/)
    if (heading) {
      flushPara()
      closeList()
      const level = Math.max(2, Math.min(6, heading[1].length))
      out.push(`<h${level}>${inline(heading[2])}</h${level}>`)
      continue
    }
    const item = line.match(/^\s*(?:[-*]|\d+[.)])\s+(.*)$/)
    if (item) {
      flushPara()
      const kind = /^\s*\d/.test(line) ? 'ol' : 'ul'
      if (list !== kind) {
        closeList()
        out.push(`<${kind}>`)
        list = kind
      }
      out.push(`<li>${inline(item[1])}</li>`)
      continue
    }
    if (!line.trim()) {
      flushPara()
      closeList()
      continue
    }
    if (/^>\s?/.test(line)) {
      flushPara()
      closeList()
      out.push(`<blockquote>${inline(line.replace(/^>\s?/, ''))}</blockquote>`)
      continue
    }
    if (/^---+$/.test(line.trim())) {
      flushPara()
      closeList()
      out.push('<hr />')
      continue
    }
    para.push(line.trim())
  }
  flushPara()
  closeList()
  return out.join('\n')
}
