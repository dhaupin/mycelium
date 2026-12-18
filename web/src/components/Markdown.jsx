/**
 * components/Markdown.jsx - the React wrapper around the shared-content renderer.
 *
 * The parser lives in markdown.js so the battery can import it without a JSX
 * transform; this file is only the component the landing pages use.
 */
import { renderMarkdown } from './markdown.js'

export { parseFrontmatter, renderMarkdown } from './markdown.js'

export default function Markdown({ source, className = 'prose' }) {
  return <div className={className} dangerouslySetInnerHTML={{ __html: renderMarkdown(source) }} />
}
