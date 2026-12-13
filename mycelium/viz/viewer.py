"""Generate a self-contained interactive viewer for 4D polytopes.

The output is a single HTML file with no external dependencies: a canvas
renderer that applies a 4D rotation, projects to 3D, then to the screen. Drag
to orbit the 3D view, scroll to zoom, and use the sliders to turn the two 4D
rotation planes independently.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<meta name="description" content="__DESC__">
<link rel="canonical" href="__CANONICAL__">
<script type="application/ld+json">__JSONLD__</script>
<meta property="og:type" content="website">
<meta property="og:site_name" content="mycelium">
<meta property="og:locale" content="en_US">
<meta property="og:title" content="__TITLE__">
<meta property="og:description" content="__DESC__">
<meta property="og:url" content="__CANONICAL__">
<meta property="og:image" content="https://mycelium.creadev.org/og.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="A Penrose tiling drawn in amber and blue on a dark panel.">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="__TITLE__">
<meta name="twitter:description" content="__DESC__">
<meta name="twitter:image" content="https://mycelium.creadev.org/og.png">
<style>
  html,body{margin:0;height:100%;background:#0b0d12;color:#cfd6e4;
    font:13px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace;overflow:hidden}
  #c{display:block;width:100vw;height:100vh;cursor:grab;touch-action:none}
  #c:active{cursor:grabbing}
  #hud{position:fixed;top:12px;left:12px;background:rgba(15,18,26,.86);
    border:1px solid #232a3a;border-radius:8px;padding:10px 12px;
    max-width:min(360px,calc(100vw - 24px))}
  #hud h1{font-size:13px;margin:0 0 6px;color:#e8edf7;font-weight:600;
    display:flex;justify-content:space-between;gap:10px;align-items:center}
  #hudToggle{background:none;border:1px solid #232a3a;color:#cfd6e4;border-radius:6px;
    font:inherit;line-height:1;padding:2px 7px;cursor:pointer}
  #homeLink{color:#cfd6e4;text-decoration:none;border:1px solid #232a3a;border-radius:6px;
    padding:2px 7px;line-height:1;font-size:13px}
  #homeLink:hover{color:#fff;border-color:#3a4a6a;text-decoration:none}
  #hud.collapsed #hudBody{display:none}
  #hud .row{display:flex;gap:8px;align-items:center;margin:4px 0}
  #hud input[type=range]{width:150px;max-width:46vw}
  .k{color:#7f8ba3}
  .dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}
  #err{position:fixed;bottom:10px;left:12px;color:#ff6b6b}
  @media (max-width:520px){ #hud{font-size:12px} #hud input[type=range]{width:120px} }
  .skip{position:fixed;left:-9999px;top:8px;z-index:20;background:#11151f;color:#e8edf7;
    border:1px solid #232a3a;border-radius:8px;padding:8px 12px;font:inherit}
  .skip:focus{left:8px}
</style>
</head>
<body>
<a class="skip" href="#main">skip to content</a>
<div id="main" tabindex="-1">
<canvas id="c"></canvas>
<div id="hud">
  <h1><span>__TITLE__</span><span style="display:flex;gap:6px;align-items:center">
    <a id="homeLink" href="/" aria-label="Home" title="Home">&#8962;</a>
    <button id="hudToggle" aria-label="Toggle panel">&#9776;</button></span></h1>
  <div id="hudBody">
    <div id="legend"></div>
    <div class="row"><label class="k" for="s1">xy</label><input id="s1" type="range" min="0" max="6.2832" step="0.0005" value="0" aria-label="xy rotation plane"><span id="v1"></span></div>
    <div class="row"><label class="k" for="s2">zw</label><input id="s2" type="range" min="0" max="6.2832" step="0.0005" value="0" aria-label="zw rotation plane"><span id="v2"></span></div>
    <div class="row"><label><input id="auto" type="checkbox" checked> auto-spin</label></div>
    <div class="row k">drag = orbit &middot; pinch/scroll = zoom</div>
  </div>
</div>
<div id="err"></div>
<script>
const DATA = __DATA__;
const canvas = document.getElementById('c');
const ctx = canvas.getContext('2d');
let W = 0, H = 0, DPR = window.devicePixelRatio || 1;

function resize(){
  W = canvas.width = Math.floor(canvas.clientWidth * DPR);
  H = canvas.height = Math.floor(canvas.clientHeight * DPR);
}
window.addEventListener('resize', resize);

const s1 = document.getElementById('s1');
const s2 = document.getElementById('s2');
const autoBox = document.getElementById('auto');
const v1 = document.getElementById('v1');
const v2 = document.getElementById('v2');

let a1 = 0, a2 = 0;
let yaw = 0.6, pitch = -0.35, zoom = 1;

// legend
(function(){
  const el = document.getElementById('legend');
  for(const g of DATA.groups){
    const d = document.createElement('div');
    d.innerHTML = '<span class="dot" style="background:'+g.color+'"></span>'+
      g.name + ' <span class="k">(' + g.vertices.length + ' v, ' + g.edges.length + ' e)</span>';
    el.appendChild(d);
  }
  if(DATA.points && DATA.points.length){
    for(const p of DATA.points){
      const d = document.createElement('div');
      d.innerHTML = '<span class="dot" style="background:'+p.color+'"></span>'+
        p.name + ' <span class="k">(' + p.vertices.length + ')</span>';
      el.appendChild(d);
    }
  }
})();

let dragging = false, lx = 0, ly = 0;
canvas.addEventListener('mousedown', e => { dragging = true; lx = e.clientX; ly = e.clientY; });
window.addEventListener('mouseup', () => { dragging = false; });
window.addEventListener('mousemove', e => {
  if(!dragging) return;
  yaw += (e.clientX - lx) * 0.01;
  pitch += (e.clientY - ly) * 0.01;
  lx = e.clientX; ly = e.clientY;
});
canvas.addEventListener('wheel', e => {
  e.preventDefault();
  zoom *= Math.exp(-e.deltaY * 0.001);
  zoom = Math.max(0.2, Math.min(6, zoom));
}, { passive: false });

// touch: one finger orbits, two fingers pinch-zoom
let pinchDist = 0;
function touchDist(t){ return Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY); }
canvas.addEventListener('touchstart', e => {
  if(e.touches.length === 1){
    dragging = true; lx = e.touches[0].clientX; ly = e.touches[0].clientY; pinchDist = 0;
  } else if(e.touches.length === 2){
    dragging = false; pinchDist = touchDist(e.touches);
  }
  e.preventDefault();
}, { passive: false });
canvas.addEventListener('touchmove', e => {
  if(e.touches.length === 1 && dragging){
    const t = e.touches[0];
    yaw += (t.clientX - lx) * 0.01;
    pitch += (t.clientY - ly) * 0.01;
    lx = t.clientX; ly = t.clientY;
  } else if(e.touches.length === 2){
    const d = touchDist(e.touches);
    if(pinchDist > 0){ zoom *= d / pinchDist; zoom = Math.max(0.2, Math.min(6, zoom)); }
    pinchDist = d;
  }
  e.preventDefault();
}, { passive: false });
canvas.addEventListener('touchend', e => { if(e.touches.length === 0){ dragging = false; pinchDist = 0; } });

// collapsible HUD (default collapsed on narrow screens)
const hud = document.getElementById('hud');
document.getElementById('hudToggle').addEventListener('click', () => hud.classList.toggle('collapsed'));
if(window.innerWidth < 560) hud.classList.add('collapsed');

function project(v, c1, s1v, c2, s2v){
  // 4D rotation: xy-plane and zw-plane
  const x = c1 * v[0] - s1v * v[1];
  const y = s1v * v[0] + c1 * v[1];
  const z = c2 * v[2] - s2v * v[3];
  const w = s2v * v[2] + c2 * v[3];
  // perspective 4D -> 3D
  const d4 = 3.2;
  const f = d4 / Math.max(d4 - w, 0.05);
  let px = x * f, py = y * f, pz = z * f;
  // orbit in 3D
  const cy = Math.cos(yaw), sy = Math.sin(yaw);
  const x2 = px * cy - pz * sy;
  const z2 = px * sy + pz * cy;
  const y2 = py;
  const cp = Math.cos(pitch), sp = Math.sin(pitch);
  const y3 = y2 * cp - z2 * sp;
  const z3 = y2 * sp + z2 * cp;
  // to screen with mild perspective
  const persp = 1 / (1 + 0.12 * z3);
  const scale = Math.min(W, H) * 0.30 * zoom;
  return [W / 2 + x2 * scale * persp, H / 2 - y3 * scale * persp, z3];
}

function drawGroup(g, c1, s1v, c2, s2v){
  const pts = g.vertices.map(v => project(v, c1, s1v, c2, s2v));
  ctx.strokeStyle = g.color;
  ctx.globalAlpha = (g.alpha === undefined ? 0.55 : g.alpha);
  ctx.lineWidth = (g.width || 1.15) * DPR;
  ctx.beginPath();
  for(let k = 0; k < g.edges.length; k++){
    const i = g.edges[k][0], j = g.edges[k][1];
    ctx.moveTo(pts[i][0], pts[i][1]);
    ctx.lineTo(pts[j][0], pts[j][1]);
  }
  ctx.stroke();
  ctx.globalAlpha = 0.95;
  ctx.fillStyle = g.color;
  for(let i = 0; i < pts.length; i++){
    ctx.beginPath();
    ctx.arc(pts[i][0], pts[i][1], 1.7 * DPR, 0, 6.2832);
    ctx.fill();
  }
}

function drawPoints(p, c1, s1v, c2, s2v){
  ctx.fillStyle = p.color;
  ctx.globalAlpha = 0.95;
  for(const v of p.vertices){
    const q = project(v, c1, s1v, c2, s2v);
    ctx.beginPath();
    ctx.arc(q[0], q[1], 2.6 * DPR, 0, 6.2832);
    ctx.fill();
  }
}

function frame(){
  if(autoBox.checked){ a1 += 0.0055; a2 += 0.0035; }
  s1.value = (a1 % 6.2832).toFixed(4);
  s2.value = (a2 % 6.2832).toFixed(4);
  v1.textContent = (a1 % 6.2832).toFixed(2);
  v2.textContent = (a2 % 6.2832).toFixed(2);

  const c1 = Math.cos(a1), s1v = Math.sin(a1);
  const c2 = Math.cos(a2), s2v = Math.sin(a2);

  ctx.clearRect(0, 0, W, H);
  for(const g of DATA.groups) drawGroup(g, c1, s1v, c2, s2v);
  if(DATA.points) for(const p of DATA.points) drawPoints(p, c1, s1v, c2, s2v);
  ctx.globalAlpha = 1;
  requestAnimationFrame(frame);
}

function start(){
  resize();
  requestAnimationFrame(frame);
}
window.addEventListener('load', start);
window.addEventListener('error', e => { document.getElementById('err').textContent = e.message; });
</script>
</div>
</body>
</html>
"""


def _fill(template: str, title: str, data: dict, canonical: str, description: str) -> str:
    desc = description or f"{title} - an interactive geometry viewer from mycelium's 4D polytope experiments."
    ld = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "WebPage",
            "name": title,
            "url": canonical,
            "description": desc,
        }
    )
    return (
        template.replace("__TITLE__", title)
        .replace("__DESC__", html_escape(desc))
        .replace("__CANONICAL__", canonical)
        .replace("__JSONLD__", ld)
        .replace("__DATA__", json.dumps(data))
    )


def html_escape(s: str) -> str:
    return (
        s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


def _as_list(arr) -> list:
    return np.asarray(arr, dtype=float).tolist()


def viewer_data(groups: list[dict], points: list[dict] | None = None) -> dict:
    """Return the JSON payload shared by the standalone viewer and the site."""
    return {
        "groups": [
            {
                "name": g.get("name", "group"),
                "color": g.get("color", "#7cc7ff"),
                "alpha": g.get("alpha"),
                "width": g.get("width"),
                "vertices": _as_list(g["vertices"]),
                "edges": [list(map(int, e)) for e in g.get("edges", [])],
            }
            for g in groups
        ],
        "points": [
            {
                "name": p.get("name", "points"),
                "color": p.get("color", "#ffd166"),
                "vertices": _as_list(p["vertices"]),
            }
            for p in (points or [])
        ],
    }


def render_html(
    groups: list[dict],
    points: list[dict] | None = None,
    title: str = "4D viewer",
    canonical: str = "",
    description: str = "",
) -> str:
    """Render a viewer for one or more polytopes.

    Each group is a dict with ``name``, ``color``, ``vertices`` (n,4) and
    ``edges`` (list of [i, j]). Each point group is ``name``, ``color``,
    ``vertices`` (n,4) drawn as highlighted dots.
    """
    return _fill(_TEMPLATE, title, viewer_data(groups, points), canonical, description)


def save_html(path: str | Path, *args, **kwargs) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    kwargs.setdefault("canonical", f"https://mycelium.creadev.org/{path.stem}")
    path.write_text(render_html(*args, **kwargs), encoding="utf-8")
    return path
