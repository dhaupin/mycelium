/**
 * nav.js - the site's extra nav vocabulary.
 *
 * extraNav appends to site.config.js's nav list. headerLinks overrides the
 * header's inline links (null keeps the shell's default: every nav item except
 * GitHub). sidebarSections render under the drawer's main nav, each
 * { title, links } with the same { label, to | href } shape as nav items;
 * links already in the main nav are filtered out so each route shows once.
 *
 * Site-owned: `update` never overwrites this file.
 */
import site from '../site.js'

export const extraNav = []
// The header keeps the docs link and the GitHub icon; the npm and GitHub text
// links stay in the drawer so the inline row does not duplicate the GitHub
// icon or carry two outbound labels. The footer renders npm and Docs.
export const headerLinks = site.nav.filter(item => !['npm', 'GitHub'].includes(item.label))
const sections = [
  {
    title: 'Product',
    links: [
      { label: 'Hobbyist', to: '/hobbyist' },
      { label: 'Benchmarks', to: '/bench' },
      { label: 'Official pools', to: '/pools' },
      { label: 'Colony view', to: '/colony' },
      { label: 'Scale', to: '/scale' },
    ],
  },
  {
    title: 'Research',
    links: [
      { label: 'Research', to: '/research' },
      { label: 'Findings', to: '/findings' },
      { label: 'D4 store proof', to: '/d4-store' },
      { label: 'Storage succession', to: '/succession' },
      { label: 'Penrose tiling', to: '/penrose' },
      { label: 'Duoprism', to: '/duoprism' },
      { label: '{5}x{12}: half-step (p-plane)', to: '/duoprism-halfstep-p' },
      { label: '{5}x{12}: half-step (both planes)', to: '/duoprism-halfstep-both' },
      { label: '{5}x{12}: generic 6 degrees', to: '/duoprism-generic-6deg' },
      { label: '600-cell', to: '/600cell' },
      { label: '24-cell', to: '/24cell' },
      { label: 'D4 quantizer', to: '/d4' },
      { label: '120 vertices', to: '/compare120' },
    ],
  },
  {
    title: 'Site',
    links: [
      { label: 'Style guide', to: '/kit' },
    ],
  },
]

// The drawer main list already renders every site.nav route; skip repeats here
// so the menu shows each page once.
const mainLinks = new Set(site.nav.map(item => item.to || item.href))
export const sidebarSections = sections.map(section => ({
  ...section,
  links: section.links.filter(item => !mainLinks.has(item.to || item.href)),
}))
