"""Self-contained interactive viewer for a 2D Penrose tiling."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ..geometry.penrose import PenroseTiling, pentagrid_vectors, default_gamma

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
    font:13px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;overflow:hidden}
  #c{display:block;width:100vw;height:100vh;cursor:grab;touch-action:none}
  #c:active{cursor:grabbing}
  #hud{position:fixed;top:12px;left:12px;background:rgba(15,18,26,.88);
    border:1px solid #232a3a;border-radius:8px;padding:10px 12px;
    max-width:min(340px,calc(100vw - 24px))}
  #hud h1{font-size:13px;margin:0 0 6px;color:#e8edf7;font-weight:600;
    display:flex;justify-content:space-between;gap:10px;align-items:center}
  #hudToggle{background:none;border:1px solid #232a3a;color:#cfd6e4;border-radius:6px;
    font:inherit;line-height:1;padding:2px 7px;cursor:pointer}
  #homeLink{color:#cfd6e4;text-decoration:none;border:1px solid #232a3a;border-radius:6px;
    padding:2px 7px;line-height:1;font-size:13px}
  #homeLink:hover{color:#fff;border-color:#3a4a6a;text-decoration:none}
  #hud.collapsed #hudBody{display:none}
  .k{color:#7f8ba3}
  .dot{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:6px}
  label{display:block;margin-top:6px}
  @media (max-width:520px){ #hud{font-size:12px} }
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
    <div><span class="dot" style="background:#ffb347"></span>thick (72&deg;)</div>
    <div><span class="dot" style="background:#4aa3ff"></span>thin (36&deg;)</div>
    <div class="k" id="stats"></div>
    <label><input id="grid" type="checkbox"> show pentagrid</label>
    <div class="k" style="margin-top:6px">drag = pan &middot; pinch/scroll = zoom</div>
  </div>
</div>
<script>
const DATA = __DATA__;
const canvas = document.getElementById('c');
const ctx = canvas.getContext('2d');
let W=0,H=0,DPR=window.devicePixelRatio||1;
function resize(){ W=canvas.width=Math.floor(canvas.clientWidth*DPR); H=canvas.height=Math.floor(canvas.clientHeight*DPR); }
window.addEventListener('resize', ()=>{ resize(); draw(); });

// fit tiling to the screen
let scale=1, ox=0, oy=0;
(function fit(){
  let minx=1e9,miny=1e9,maxx=-1e9,maxy=-1e9;
  for(const v of DATA.vertices){
    if(v[0]<minx)minx=v[0]; if(v[0]>maxx)maxx=v[0];
    if(v[1]<miny)miny=v[1]; if(v[1]>maxy)maxy=v[1];
  }
  const cx=(minx+maxx)/2, cy=(miny+maxy)/2;
  DATA._cx=cx; DATA._cy=cy;
  DATA._extent=Math.max(maxx-minx, maxy-miny, 1e-9);
})();

function resetView(){
  resize();
  scale = Math.min(W,H)*0.92 / DATA._extent;
  ox = W/2 - DATA._cx*scale;
  oy = H/2 + DATA._cy*scale;
}
window.addEventListener('load', ()=>{ resetView(); draw(); });

function toScreen(x,y){ return [x*scale+ox, -y*scale+oy]; }

let drag=false, lx=0, ly=0;
canvas.addEventListener('mousedown', e=>{ drag=true; lx=e.clientX; ly=e.clientY; });
window.addEventListener('mouseup', ()=> drag=false);
window.addEventListener('mousemove', e=>{
  if(!drag) return;
  ox += (e.clientX-lx)*DPR; oy += (e.clientY-ly)*DPR;
  lx=e.clientX; ly=e.clientY; draw();
});
canvas.addEventListener('wheel', e=>{
  e.preventDefault();
  const mx=e.clientX*DPR, my=e.clientY*DPR;
  const f=Math.exp(-e.deltaY*0.0015);
  ox = mx + (ox-mx)*f; oy = my + (oy-my)*f; scale*=f;
  draw();
}, {passive:false});

// touch: one finger pans, two fingers pinch-zoom
let pinchDist=0;
function tdist(t){ return Math.hypot(t[0].clientX-t[1].clientX, t[0].clientY-t[1].clientY); }
canvas.addEventListener('touchstart', e=>{
  if(e.touches.length===1){
    drag=true; lx=e.touches[0].clientX; ly=e.touches[0].clientY; pinchDist=0;
  } else if(e.touches.length===2){
    drag=false; pinchDist=tdist(e.touches);
  }
  e.preventDefault();
}, {passive:false});
canvas.addEventListener('touchmove', e=>{
  if(e.touches.length===1 && drag){
    const t=e.touches[0];
    ox += (t.clientX-lx)*DPR; oy += (t.clientY-ly)*DPR;
    lx=t.clientX; ly=t.clientY; draw();
  } else if(e.touches.length===2){
    const d=tdist(e.touches);
    const mx=(e.touches[0].clientX+e.touches[1].clientX)/2*DPR;
    const my=(e.touches[0].clientY+e.touches[1].clientY)/2*DPR;
    if(pinchDist>0){
      const f=d/pinchDist;
      ox = mx + (ox-mx)*f; oy = my + (oy-my)*f; scale*=f;
      draw();
    }
    pinchDist=d;
  }
  e.preventDefault();
}, {passive:false});
canvas.addEventListener('touchend', e=>{ if(e.touches.length===0){ drag=false; pinchDist=0; } });

// collapsible HUD (default collapsed on narrow screens)
const hud=document.getElementById('hud');
document.getElementById('hudToggle').addEventListener('click', ()=>hud.classList.toggle('collapsed'));
if(window.innerWidth<560) hud.classList.add('collapsed');

function drawGrid(){
  const n=DATA.grid.normals, off=DATA.grid.offsets;
  const R=DATA._extent*1.2+2;
  ctx.lineWidth=1*DPR;
  for(let j=0;j<n.length;j++){
    ctx.strokeStyle=DATA.grid.colors[j];
    ctx.globalAlpha=0.35;
    const nx=n[j][0], ny=n[j][1];
    const px=-ny, py=nx; // direction along the line
    for(let k=-60;k<=60;k++){
      const c=(k+off[j]);
      // point on line closest to origin, then extend
      const bx=nx*c, by=ny*c;
      const A=toScreen(bx-px*R, by-py*R);
      const B=toScreen(bx+px*R, by+py*R);
      ctx.beginPath(); ctx.moveTo(A[0],A[1]); ctx.lineTo(B[0],B[1]); ctx.stroke();
    }
  }
  ctx.globalAlpha=1;
}

function draw(){
  ctx.clearRect(0,0,W,H);
  if(document.getElementById('grid').checked) drawGrid();
  const V=DATA.vertices;
  ctx.lineWidth=0.6*DPR;
  ctx.strokeStyle='#0b0d12';
  for(const r of DATA.rhombi){
    const [a,b,c,d,t]=r;
    const A=toScreen(V[a][0],V[a][1]);
    const B=toScreen(V[b][0],V[b][1]);
    const C=toScreen(V[c][0],V[c][1]);
    const D=toScreen(V[d][0],V[d][1]);
    ctx.beginPath();
    ctx.moveTo(A[0],A[1]); ctx.lineTo(B[0],B[1]); ctx.lineTo(C[0],C[1]); ctx.lineTo(D[0],D[1]);
    ctx.closePath();
    ctx.fillStyle = t ? 'rgba(255,179,71,0.78)' : 'rgba(74,163,255,0.72)';
    ctx.fill();
    ctx.stroke();
  }
  document.getElementById('stats').textContent =
    DATA.rhombi.length+' rhombi, '+DATA.vertices.length+' vertices, thick/thin '+
    DATA.ratio.toFixed(4)+' (phi '+(1.618034).toFixed(4)+')';
}
document.getElementById('grid').addEventListener('change', draw);
window.addEventListener('resize', draw);
</script>
</div>
</body>
</html>
"""


def penrose_data(tiling: PenroseTiling) -> dict:
    """Return the JSON payload shared by the standalone viewer and the site."""
    thick_thin = []
    for a, b, c, d in tiling.rhombi:
        u = tiling.vertices[b] - tiling.vertices[a]
        v = tiling.vertices[d] - tiling.vertices[a]
        cosang = u @ v / (np.linalg.norm(u) * np.linalg.norm(v))
        ang = np.degrees(np.arccos(np.clip(cosang, -1, 1)))
        thick_thin.append(1 if min(ang, 180.0 - ang) > 54.0 else 0)

    xi = pentagrid_vectors()
    gamma = default_gamma()
    return {
        "vertices": np.asarray(tiling.vertices).round(6).tolist(),
        "rhombi": [list(map(int, r)) + [int(t)] for r, t in zip(tiling.rhombi, thick_thin)],
        "ratio": float(tiling.thick_thin_ratio()),
        "grid": {
            "normals": xi.round(9).tolist(),
            "offsets": gamma.tolist(),
            "colors": ["#ff5d8f", "#ffd166", "#7cc7ff", "#8affc1", "#c792ff"],
        },
    }


def render_penrose_html(
    tiling: PenroseTiling,
    title: str = "Penrose tiling",
    canonical: str = "",
    description: str = "",
) -> str:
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
        _TEMPLATE.replace("__TITLE__", title)
        .replace("__DESC__", desc.replace('"', "&quot;"))
        .replace("__CANONICAL__", canonical)
        .replace("__JSONLD__", ld)
        .replace("__DATA__", json.dumps(penrose_data(tiling)))
    )


def save_penrose_html(path: str | Path, tiling: PenroseTiling, title: str = "Penrose tiling") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        render_penrose_html(
            tiling, title, canonical=f"https://mycelium.creadev.org/{path.stem}"
        ),
        encoding="utf-8",
    )
    return path
