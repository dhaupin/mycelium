/**
 * The site's nav vocabulary - ONE list that the header and burger sidebar
 * render from. Sourced from site.config.js (the single identity file) plus the
 * site-owned pages/nav.js extension, so the surfaces cannot drift from the
 * brand or the content.
 *
 * Group semantics: 'site' = internal route (NavLink-active), 'out' = external
 * surface. The header keeps the GitHub icon and pages/nav.js filters npm and
 * GitHub out of the inline row; the footer renders footerExtras plus npm and
 * Docs, not this list.
 */
import site from '../site.js'
import { extraNav, headerLinks, sidebarSections } from '../pages/nav.js'

export const NAV_ITEMS = [...site.nav, ...extraNav]

/** Footer-only extras (legal + provenance). */
export const FOOTER_EXTRAS = site.footerExtras

/** The header's inline links; a site override wins over the shell default. */
export const HEADER_LINKS = headerLinks || NAV_ITEMS.filter(i => i.label !== 'GitHub')

/** Extra drawer sections ({ title, links }) authored by the site. */
export const SIDEBAR_SECTIONS = sidebarSections
