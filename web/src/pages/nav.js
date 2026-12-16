/**
 * nav.js - the site's extra nav vocabulary.
 *
 * extraNav appends to site.config.js's nav list. headerLinks overrides the
 * header's inline links (null keeps the shell's default: every nav item except
 * GitHub). sidebarSections render under the drawer's main nav, each
 * { title, links } with the same { label, to | href } shape as nav items.
 *
 * Site-owned: `update` never overwrites this file.
 */
import site from '../site.js'

export const extraNav = []
// The header keeps the docs link and the GitHub icon; the npm and GitHub text
// links stay in the drawer so the inline row does not duplicate the GitHub
// icon or carry two outbound labels. The footer renders npm and Docs.
export const headerLinks = site.nav.filter(item => !['npm', 'GitHub'].includes(item.label))
export const sidebarSections = []
