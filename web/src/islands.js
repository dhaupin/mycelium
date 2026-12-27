/**
 * src/islands.js
 * ==============
 * Engine file -- copy once, never edit.
 *
 * Mounts dynamic React components into <pre-island> placeholders after the
 * main app hydrates. Each island is a hole punched through the prerendered
 * HTML: invisible to crawlers, filled for human visitors.
 *
 * Usage -- call mountIslands() in AppLayout's route-change effect after each
 * navigation. This ensures islands mount on both hard loads and SPA transitions.
 * The WeakSet prevents double-mounting if the same element is scanned twice.
 *
 *   import { mountIslands } from './islands.js'
 *   import { islands } from './AppIslands.jsx'
 *
 *   // Inside ScrollToTop's useEffect([pathname]):
 *   const t = setTimeout(() => mountIslands(islands), 0)
 *   return () => clearTimeout(t)
 *
 * Islands are declared in src/AppIslands.jsx as a name -> component map, or a
 * name -> { load } lazy map. Each island in the HTML is a <pre-island> custom
 * element:
 *
 *   <pre-island data-pre-island="recently-viewed"></pre-island>
 *   <pre-island data-pre-island="cart-widget" data-pre-load="visible"></pre-island>
 *   <pre-island data-pre-island="promo-banner" data-pre-load="idle"></pre-island>
 *
 * Lazy registration keeps an island out of the page bundle:
 *
 *   export const islands = {
 *     booking: { load: () => import('./islands/Booking.jsx') },
 *   }
 *
 * Props travel as a JSON object in data-pre-props:
 *
 *   <pre-island data-pre-island="booking"
 *               data-pre-props='{"service":"cut"}'>...</pre-island>
 *
 * Load strategies (data-pre-load):
 *   eager   -- mount immediately. Default if omitted.
 *   visible -- mount when the element enters the viewport (IntersectionObserver).
 *   idle    -- mount during browser idle time (requestIdleCallback).
 *
 * Fallback content:
 *   Any children inside <pre-island> are shown before the island mounts.
 *   They are replaced when the React component renders.
 *
 *   <pre-island data-pre-island="cart-widget">
 *     <span class="island-loading">Loading cart...</span>
 *   </pre-island>
 *
 * SSR behavior:
 *   <pre-island> is a custom element. React's renderToString passes it
 *   through as plain HTML -- no guard needed. Fallback content renders
 *   in the static HTML and is visible to crawlers. The React component
 *   never runs at build time.
 */

import ReactDOM from 'react-dom/client'
import React from 'react'

const LOADS = new Set(['eager', 'visible', 'idle'])

// Tracks elements that have already been mounted to prevent double createRoot
// calls when mountIslands is called again on SPA route change.
const mounted = new WeakSet()
// Tracks elements that already have a live IntersectionObserver. mountIslands
// is contractually called after EVERY navigation, and a never-intersected
// 'visible' island survives each scan as the same element: without this set,
// a duplicate scan stacks another observer on it (each with its own callback
// and its own disconnect lifecycle).
const observing = new WeakSet()
// The live observer per watched element, so mount() can disconnect exactly
// the observer that got it here instead of leaving the one-shot entry firing.
const observers = new WeakMap()

function resolveEntry(entry) {
  if (typeof entry === 'function') return Promise.resolve(entry)
  if (entry && typeof entry.component === 'function') return Promise.resolve(entry.component)
  if (entry && typeof entry.load === 'function') {
    return Promise.resolve()
      .then(() => entry.load())
      .then((mod) => (mod && (mod.default || mod)) || null)
  }
  return Promise.reject(new Error('registry entry is not a component or { load }'))
}

function readProps(el, name) {
  const raw = el.dataset.preProps
  if (raw === undefined || raw === '') return {}
  try {
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('not an object')
    return parsed
  } catch {
    console.error(`[islands] "${name}" data-pre-props is not a JSON object -- skipping`)
    return null
  }
}

function mount(el, entry, props) {
  if (mounted.has(el)) return
  mounted.add(el)
  // Disconnect the 'visible' island's observer exactly once, at the moment
  // of the mount it was waiting for (instead of inside its own callback,
  // which a duplicate observer would race with).
  const io = observers.get(el)
  if (io) {
    observers.delete(el)
    observing.delete(el)
    io.disconnect()
  }
  resolveEntry(entry)
    .then((Component) => {
      if (typeof Component !== 'function') throw new Error('the registry entry did not resolve to a component')
      el.innerHTML = ''
      ReactDOM.createRoot(el).render(React.createElement(Component, props))
    })
    .catch((error) => {
      // Keep the fallback children visible and allow a later scan to retry.
      mounted.delete(el)
      console.error(`[islands] could not mount "${el.dataset.preIsland}": ${error.message}`)
    })
}

function observe(el, entry, props) {
  if (mounted.has(el)) return
  if (observing.has(el)) return // already waiting on one observer
  observing.add(el)
  const io = new IntersectionObserver((records) => {
    for (const record of records) {
      if (record.isIntersecting) {
        mount(el, entry, props) // mount() does the disconnect now
      }
    }
  }, { rootMargin: '0px', threshold: 0.1 })
  observers.set(el, io)
  io.observe(el)
}

function whenIdle(el, entry, props) {
  if (mounted.has(el)) return
  if ('requestIdleCallback' in window) {
    requestIdleCallback(() => {
      // Guard against the element being removed from the DOM before the
      // callback fires (e.g. user navigated away within the idle window).
      if (el.isConnected) mount(el, entry, props)
    }, { timeout: 2000 })
  } else {
    // requestIdleCallback not available -- fall back to a short timeout
    setTimeout(() => { if (el.isConnected) mount(el, entry, props) }, 200)
  }
}

/**
 * mountIslands(registry)
 *
 * Scans the DOM for <pre-island> elements and mounts the matching
 * React component from the registry into each one.
 *
 * Unregistered island names are skipped with a console warning.
 * Safe to call with an empty registry -- nothing happens.
 *
 * @param {Record<string, Function | { load: Function }>} [registry={}]
 * @returns {void}
 */
export function mountIslands(registry = {}) {
  if (typeof window === 'undefined') return

  const elements = document.querySelectorAll('pre-island[data-pre-island]')

  for (const el of elements) {
    const name = el.dataset.preIsland
    const declaredStrategy = el.dataset.preLoad || 'eager'
    const entry = registry[name]

    if (!entry) {
      console.warn(`[islands] no component registered for "${name}" -- skipping`)
      continue
    }
    const props = readProps(el, name)
    if (props === null) continue
    const strategy = LOADS.has(declaredStrategy) ? declaredStrategy : 'eager'
    if (strategy !== declaredStrategy) {
      console.warn(`[islands] unknown data-pre-load "${declaredStrategy}" on "${name}" -- using eager`)
    }

    if (strategy === 'visible') {
      observe(el, entry, props)
    } else if (strategy === 'idle') {
      whenIdle(el, entry, props)
    } else {
      mount(el, entry, props)
    }
  }
}
