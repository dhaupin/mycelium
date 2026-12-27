/**
 * components/markdown.js - the shared-content renderer (pure, no React).
 *
 * A page that appears on both halves lives once, as `web/src/shared/<name>.md`:
 * the landing renders it through Markdown.jsx and `coreforge sync` projects the same file into
 * the docs lane. The subset is deliberately small (headings, paragraphs, lists,
 * fenced code, quotes, pipe tables, inline code/bold/italic/links) because the
 * docs lane has no React: anything richer than this could not survive the
 * projection. GFM pipe tables are part of the subset the shared pages use.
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

const safeHref = (href) => {
  if (/^\/\//.test(href)) return '#'
  const scheme = /^([a-z][a-z0-9+.-]*):/i.exec(href)
  if (!scheme) return href
  return /^(https?|mailto|tel)$/i.test(scheme[1]) ? href : '#'
}
const inline = (s) => esc(s)
  .replace(/`([^`]+)`/g, '<code>$1</code>')
  .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  .replace(/(^|[^*])\*([^*]+)\*/g, '$1<em>$2</em>')
  .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, label, href) => `<a href="${safeHref(href)}">${label}</a>`)

const isTableRow = (text) => text.includes('|')
const isTableSep = (text) => /^\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?$/.test(text.trim())
const tableCells = (text) => text.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((cell) => cell.trim())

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
    if (isTableRow(line) && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      flushPara()
      closeList()
      const head = tableCells(line)
      const rows = []
      let j = i + 2
      while (j < lines.length && lines[j].trim() && isTableRow(lines[j]) && !isTableSep(lines[j])) {
        rows.push(tableCells(lines[j]))
        j++
      }
      const cell = (tag, value) => `<${tag}>${inline(value ?? '')}</${tag}>`
      const headHtml = head.map((value) => cell('th', value)).join('')
      const rowsHtml = rows.map((row) =>
        `<tr>${Array.from({ length: head.length }, (_, c) => cell('td', row[c])).join('')}</tr>`).join('')
      out.push(`<div class="table-scroll"><table><thead><tr>${headHtml}</tr></thead>` +
        (rows.length ? `<tbody>${rowsHtml}</tbody>` : '') + '</table></div>')
      i = j - 1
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
