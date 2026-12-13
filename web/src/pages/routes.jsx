/**
 * routes.jsx - the site's extra client routes, one { path, element } per page.
 *
 * The shell AppLayout renders the built-in routes (home, terms, privacy,
 * not-found) and then these. Keep the paths in sync with site.config.js (the
 * sitemap/SSR list) and pages/seo.js (the extra prerender routes).
 *
 * Site-owned: `update` never overwrites this file.
 */
import Home from './Home.jsx'
import Install from './Install.jsx'
import Hobbyist from './Hobbyist.jsx'
import Developer from './Developer.jsx'
import Agent from './Agent.jsx'
import Succession from './Succession.jsx'
import Scale from './Scale.jsx'
import Releases from './Releases.jsx'
import Lanes from './Lanes.jsx'
import Findings from './Findings.jsx'
import D4Store from './D4Store.jsx'
import Community from './Community.jsx'
import Lab from './Lab.jsx'
import Bench from './Bench.jsx'
import Terms from './Terms.jsx'
import Privacy from './Privacy.jsx'
import Kit from './Kit.jsx'

export const routes = [
  { path: '/', element: <Home /> },
  { path: '/install', element: <Install /> },
  { path: '/hobbyist', element: <Hobbyist /> },
  { path: '/developer', element: <Developer /> },
  { path: '/agent', element: <Agent /> },
  { path: '/succession', element: <Succession /> },
  { path: '/scale', element: <Scale /> },
  { path: '/releases', element: <Releases /> },
  { path: '/lanes', element: <Lanes /> },
  { path: '/findings', element: <Findings /> },
  { path: '/d4-store', element: <D4Store /> },
  { path: '/community', element: <Community /> },
  { path: '/lab', element: <Lab /> },
  { path: '/bench', element: <Bench /> },
  { path: '/terms', element: <Terms /> },
  { path: '/privacy', element: <Privacy /> },
  { path: '/kit', element: <Kit /> },
]
