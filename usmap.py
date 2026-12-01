"""Shared pieces for the GPS pages: lower-48 outline as SVG, projection, dark page style, tooltip."""
from pathlib import Path
import numpy as np
import shapefile

ROOT = Path(__file__).resolve().parent
W, MH = 860, 470
_cx = np.cos(np.radians(38))


def X(lon):
    return (lon + 125) * _cx * W / (59 * _cx)


def Y(lat):
    return (50 - lat) * MH / 26


def states():
    paths = []
    for sr in shapefile.Reader(str(ROOT / "ref" / "states" / "cb_2023_us_state_20m.shp")).iterShapeRecords():
        if sr.record["STUSPS"] in ("AK", "HI", "PR"):
            continue
        pts, parts = sr.shape.points, list(sr.shape.parts) + [len(sr.shape.points)]
        d = "".join("M" + "L".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in pts[a:b]) + "Z" for a, b in zip(parts[:-1], parts[1:]))
        paths.append(f'<path d="{d}"/>')
    return f'<g class="states">{"".join(paths)}</g>'


# status colors (fixed status palette, dark mode); always shown with a text label too
# purple is kept for the sky-turbulence shading only; a likely station fault is gray-blue so the two never look alike
STATUS = {"ok": ("#0aac23", "Working"), "recovering": ("#f18a59", "Coming back"), "degraded": ("#fbb315", "Spotty"),
          "failing": ("#dc3c3d", "Failing"), "station?": ("#8aa0b8", "Station fault, not the sky"),
          "nodata": ("#383838", "No data")}

def _font_css():
    """Atkinson Hyperlegible (Braille Institute, SIL Open Font License, fonts/OFL.txt), Latin letters only, built
    into each page so no outside font service sees our visitors. Chosen 2026-11-30: easiest to read on a phone in a truck."""
    import base64
    return "".join("@font-face{font-family:'Atkinson Hyperlegible';font-style:normal;font-weight:%d;font-display:swap;"
                   "src:url(data:font/woff2;base64,%s) format('woff2')}" % (w, base64.b64encode(f.read_bytes()).decode())
                   for w in (400, 700) for f in [ROOT / "fonts" / f"atkinson-{w}-latin.woff2"] if f.exists())


FONT_CSS = _font_css()

# Heliograph's look (2026-11-30): night sky (blue-black), sun-yellow accents, purple reserved for turbulence.
# The live map (site_page.html) uses the same colors; these are the report pages (storm reports, replays, archive).
CSS = FONT_CSS + """
:root{--ink:#eef0f6;--mute:#9da3b4;--faint:#646a7c;--line:#262b38;--bg:#090a0f;--pane:#11131a;--raise:#1b1f2b;--sun:#ffc23d;--aurora:#a77bf0}
*{box-sizing:border-box}
body{background:var(--bg);color:var(--ink);font:15px/1.5 "Atkinson Hyperlegible","Segoe UI",system-ui,-apple-system,Roboto,sans-serif;
 margin:0 auto;padding:18px 24px 56px;max-width:1080px;-webkit-font-smoothing:antialiased}
.brand{display:flex;align-items:center;gap:8px;font-size:13.5px;color:var(--mute);margin:0 0 26px;padding:0 0 14px;border-bottom:1px solid var(--line)}
.brand a{color:inherit;text-decoration:none} .brand a:hover{color:var(--sun)} .brand .home{color:var(--ink);font-weight:600}
.brand .crumbs{margin-left:auto;display:flex;gap:18px}
h1{font-size:28px;font-weight:650;letter-spacing:-.02em;line-height:1.15;margin:0 0 8px}
h2{font-size:17px;color:var(--ink);font-weight:700;margin:32px 0 10px}
.sub{color:var(--mute);margin:0 0 24px;max-width:760px}
.card{background:var(--pane);border:1px solid var(--line);border-radius:10px;padding:16px 18px;overflow-x:auto}
.nums{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin:0 0 6px}
.num{background:var(--pane);border:1px solid var(--line);border-radius:10px;padding:14px 16px 13px}
.num b{font-size:30px;font-weight:650;letter-spacing:-.02em;display:block;line-height:1.1;font-variant-numeric:tabular-nums;margin-bottom:4px}
.num span{color:var(--mute);font-size:13.5px;line-height:1.4;display:block}
.states path{fill:#171a24;stroke:#2f3546;stroke-width:.7} .borders path{fill:none;stroke:#3a4152;stroke-width:.7} circle,rect[data-tip]{cursor:default}
.lab{fill:var(--mute);font-size:9px;text-anchor:end} .tick{fill:var(--faint);font-size:10px}
.legend{color:var(--mute);font-size:12.5px;margin:12px 0 0;display:flex;flex-wrap:wrap;align-items:center;gap:6px}
.sw{display:inline-block;width:12px;height:10px;border-radius:2px;margin-right:3px;vertical-align:-1px} .key{margin-right:14px}
table{border-collapse:collapse;font-size:13.5px;width:100%} td,th{padding:8px 16px 8px 0;text-align:left} th{color:var(--faint);font-weight:500}
td{border-top:1px solid var(--line);font-variant-numeric:tabular-nums}
#tip{position:fixed;pointer-events:none;background:var(--pane);color:var(--ink);border:1px solid var(--line);padding:6px 10px;border-radius:7px;
 font-size:12.5px;display:none;box-shadow:0 6px 24px rgba(0,0,0,.5);z-index:10}
details summary{cursor:pointer;color:var(--mute)} details summary:hover{color:var(--ink)}
a{color:var(--sun);text-underline-offset:3px;text-decoration-color:rgba(255,194,61,.45)}
button{font:inherit;color:var(--ink);background:var(--raise);border:1px solid var(--line);border-radius:8px;padding:7px 15px;cursor:pointer}
button:hover{border-color:var(--sun);color:var(--sun)} input[type=range]{accent-color:var(--sun)}
@media (max-width:640px){body{padding:14px 14px 40px} h1{font-size:23px} .brand .crumbs{gap:12px}}
"""

SUN = ('<svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="3.2" fill="none" stroke="#ffc23d" '
       'stroke-width="1.6"/><path d="M8 1v2.2M8 12.8V15M1 8h2.2M12.8 8H15M3.1 3.1l1.5 1.5M11.4 11.4l1.5 1.5M3.1 12.9l1.5-1.5M11.4 '
       '4.6l1.5-1.5" stroke="#ffc23d" stroke-width="1.4" stroke-linecap="round"/></svg>')
BEACON = '<script>(function(){try{var q=location.search,s=localStorage;if(/[?&]notrack\\b/.test(q)){s.setItem(\'notrack\',\'1\');alert(\'Done: this browser will not be counted as a visit.\')}if(/[?&]track\\b/.test(q)){s.removeItem(\'notrack\');alert(\'Done: this browser counts as a visit again.\')}if(s.getItem(\'notrack\'))return}catch(e){}var b=document.createElement(\'script\');b.defer=true;b.src=\'https://static.cloudflareinsights.com/beacon.min.js\';b.setAttribute(\'data-cf-beacon\',\'{"token": "bd5a5560eb614c39a07f5998be542b20"}\');document.head.appendChild(b)})()</script>'   # skipped in browsers that opened any page with ?notrack (the owner's own visits)
BRAND = BEACON + (f'<div class="brand">{SUN}<a class="home" href="index.html">Heliograph</a>'
         '<span class="crumbs"><a href="index.html">Live map</a><a href="guide-is-it-the-sky.html">Is it the sky?</a><a href="storms.html">Past storms</a></span></div>')

TIP = """<div id="tip"></div>
<script>
const tip=document.getElementById('tip');
document.addEventListener('mousemove',e=>{const t=e.target.closest('[data-tip]');
 if(!t){tip.style.display='none';return} tip.innerHTML=t.dataset.tip;tip.style.display='block';
 const x=Math.min(e.clientX+14,innerWidth-tip.offsetWidth-8);tip.style.left=x+'px';tip.style.top=(e.clientY+14)+'px'});
</script>"""
