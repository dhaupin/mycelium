/**
 * routes.jsx - the site's extra client routes, one { path, element } per page.
 *
 * AppLayout renders these routes and then the catch-all 404. Keep the paths in
 * sync with site.config.js (the sitemap/SSR list) and pages/seo.js (prerender
 * overrides).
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
import Pools from './Pools.jsx'
import Colony from './Colony.jsx'
import Findings from './Findings.jsx'
import D4Store from './D4Store.jsx'
import Community from './Community.jsx'
import Lab from './Lab.jsx'
import Ideas from './Ideas.jsx'
import Bench from './Bench.jsx'
import Research from './Research.jsx'
import Penrose from './Penrose.jsx'
import Duoprism from './Duoprism.jsx'
import Geometry4D from './Geometry4D.jsx'
import { geometryPages } from '../data/geometry_pages.js'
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
  { path: '/pools', element: <Pools /> },
  { path: '/colony', element: <Colony /> },
  { path: '/findings', element: <Findings /> },
  { path: '/d4-store', element: <D4Store /> },
  { path: '/community', element: <Community /> },
  { path: '/lab', element: <Lab /> },
  { path: '/ideas', element: <Ideas /> },
  { path: '/bench', element: <Bench /> },
  { path: '/research', element: <Research /> },
  { path: '/penrose', element: <Penrose /> },
  { path: '/duoprism', element: <Duoprism /> },
  { path: '/duoprism-halfstep-p', element: <Geometry4D name="duoprism-halfstep-p" {...geometryPages['duoprism-halfstep-p']} /> },
  { path: '/duoprism-halfstep-both', element: <Geometry4D name="duoprism-halfstep-both" {...geometryPages['duoprism-halfstep-both']} /> },
  { path: '/duoprism-generic-6deg', element: <Geometry4D name="duoprism-generic-6deg" {...geometryPages['duoprism-generic-6deg']} /> },
  { path: '/600cell', element: <Geometry4D name="600cell" {...geometryPages['600cell']} /> },
  { path: '/24cell', element: <Geometry4D name="24cell" {...geometryPages['24cell']} /> },
  { path: '/d4', element: <Geometry4D name="d4" {...geometryPages.d4} /> },
  { path: '/compare120', element: <Geometry4D name="compare120" {...geometryPages.compare120} /> },
  { path: '/terms', element: <Terms /> },
  { path: '/privacy', element: <Privacy /> },
  { path: '/kit', element: <Kit /> },
]
